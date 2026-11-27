# -*- coding: utf-8 -*-
"""小球筛选与跟踪的纯 Python 逻辑。

本文件不 import csi/image，PC 上也能直接跑（见 tools/test_ball_core.py）。
blob 只需具备 x, y, w, h, cx, cy, pixels, area, roundness, density 属性。

约定：
- 输入是 OpenMV v5 `img.find_blobs()` 返回的候选列表（已按颜色阈值分割）。
- 输出坐标是像素 (x, y)，向右 x 增大、向下 y 增大。
- valid=True 表示本帧可用（含 <= LOST_FRAMES_MAX 帧外推）。
"""

import math


def _num(value, default=0.0):
    """把可能取不到的属性安全转成 float。"""
    try:
        return float(value)
    except Exception:
        return default


def _gates(blob, cfg, loose=False):
    """按色块大小返回形状门槛 (roundness, density, aspect_tol)。

    两种放宽：
    1. 小球（QVGA 下球只有 12~13 px）被光切掉一角时，圆度和密度天然偏低；
    2. loose=True（跟踪已经锁定）：高速运动时球被**运动模糊拉长**，
       实测 13 px 的球 + 11 px 模糊 -> 长宽比 1.46，会被 ASPECT_TOL=0.35 拒掉。
       锁定时位置有 MAX_JUMP_PX 门限保护，可以放宽形状，把可跟踪速度提上去。
    """
    pixels = _num(blob.pixels)
    round_ = cfg.MIN_ROUNDNESS
    den = cfg.MIN_DENSITY
    aspect = cfg.ASPECT_TOL

    small = getattr(cfg, "SMALL_BLOB_PIXELS", 0)
    if small > 0 and pixels <= small:
        round_ = getattr(cfg, "SMALL_ROUNDNESS", 0.35)
        den = getattr(cfg, "SMALL_DENSITY", 0.35)
        aspect = getattr(cfg, "SMALL_ASPECT_TOL", 0.5)

    if loose and getattr(cfg, "TRACK_RELAX", False):
        round_ = min(round_, getattr(cfg, "RELAX_ROUNDNESS", 0.35))
        den = min(den, getattr(cfg, "RELAX_DENSITY", 0.35))
        aspect = max(aspect, getattr(cfg, "RELAX_ASPECT", 0.70))
    return round_, den, aspect


def is_ball_like(blob, cfg, loose=False):
    """按面积、圆度、密度、宽高比判断一个色块是否像球。"""
    if blob is None:
        return False

    w = _num(blob.w)
    h = _num(blob.h)
    if w <= 0 or h <= 0:
        return False

    pixels = _num(blob.pixels)
    if pixels < cfg.MIN_PIXELS or pixels > cfg.MAX_PIXELS:
        return False

    min_round, min_den, aspect_tol = _gates(blob, cfg, loose)
    if _num(blob.roundness) < min_round:
        return False
    if _num(blob.density) < min_den:
        return False

    ratio = w / h
    if abs(ratio - 1.0) > aspect_tol:
        return False
    return True


def ball_score(blob):
    """给候选打分：圆度 × 密度为主，面积只做小幅加权。

    为什么不用面积最大：台面反光块常有 1000+ px、圆度 0.7 左右，
    面积排序会让它稳赢 95 px 的球。这里让"圆得像球"压过"面积大"，
    而且只用形状比值，不含亮度 —— 不随光照变化。
    """
    r = _num(blob.roundness)
    d = _num(blob.density)
    a = _num(blob.pixels)
    if a <= 0:
        return 0.0
    size = a
    if size > 300.0:
        size = 300.0
    return r * d * (1.0 + 0.3 * size / 300.0)


def pick_best(blobs):
    """返回得分最高的候选（圆度×密度为主）；空列表返回 None。"""
    best = None
    best_score = -1.0
    for b in blobs:
        score = ball_score(b)
        if best is None or score > best_score:
            best = b
            best_score = score
    return best


def pick_largest(blobs):
    """返回像素数最多的色块；空列表返回 None。"""
    best = None
    for b in blobs:
        if best is None or b.pixels > best.pixels:
            best = b
    return best


def pick_near(blobs, x, y, max_dist):
    """返回距 (x, y) 最近且在 max_dist 内的色块；没有则返回 None。"""
    best = None
    best_dist = max_dist
    for b in blobs:
        dx = b.cx - x
        dy = b.cy - y
        dist = math.sqrt(dx * dx + dy * dy)
        if dist <= best_dist:
            best = b
            best_dist = dist
    return best


def speed_of(vx, vy):
    """速度大小（mm/s）。"""
    return math.sqrt(vx * vx + vy * vy)


def direction_deg(vx, vy):
    """速度方向（度），以平台 +x 为 0°，+y（向前）为 +90°，范围 (-180, 180]。

    速度接近 0 时方向没有意义，返回 0.0。
    """
    if abs(vx) < 1e-9 and abs(vy) < 1e-9:
        return 0.0
    return math.degrees(math.atan2(vy, vx))


class SpeedEstimator:
    """在**平台 mm 空间**里估速度（mm/s），带 EMA 平滑和丢帧衰减。

    为什么不在像素空间算：镜头有桶形畸变，同一段物理位移在画面中心和边缘
    对应的像素数不一样（实测约 0.64 mm/px 在中心，边缘更粗），
    直接拿像素速度换算会随球的位置变化，不可用。
    所以先用单应把球心变成 mm，再在 mm 上做差分。

    输出单位：mm/s。方向约定与平台坐标一致（+x 向右，+y 向前）。
    """

    def __init__(self, cfg):
        self.cfg = cfg
        self.reset()

    def reset(self):
        self.vx = 0.0
        self.vy = 0.0
        self.last_x = None
        self.last_y = None

    def update(self, x_mm, y_mm, dt_ms, measured=True):
        """喂一帧坐标，返回 (vx, vy) mm/s。

        measured=False（这一帧没有真实测量，例如外推/丢帧/出界）时不做差分，
        只按 SPEED_DECAY_LOST 衰减，避免把停顿当成反向速度。
        """
        cfg = self.cfg

        if not measured:
            self.vx *= cfg.SPEED_DECAY_LOST
            self.vy *= cfg.SPEED_DECAY_LOST
            # 清掉上一个点：重新测到时不要把"遮挡期间的平均速度"算进来
            self.last_x = None
            self.last_y = None
            return self.vx, self.vy

        if self.last_x is None:
            self.last_x = x_mm
            self.last_y = y_mm
            return self.vx, self.vy

        dt_ms = _num(dt_ms, 0.0)
        if dt_ms <= 0.0 or dt_ms > cfg.SPEED_MAX_DT_MS:
            # 间隔异常（卡帧/重连）：按重新初始化处理，速度减半保留一点惯性
            self.last_x = x_mm
            self.last_y = y_mm
            self.vx *= 0.5
            self.vy *= 0.5
            return self.vx, self.vy

        dt_s = dt_ms / 1000.0
        raw_vx = (x_mm - self.last_x) / dt_s
        raw_vy = (y_mm - self.last_y) / dt_s

        cap = cfg.SPEED_MAX_MM_S
        if raw_vx > cap:
            raw_vx = cap
        elif raw_vx < -cap:
            raw_vx = -cap
        if raw_vy > cap:
            raw_vy = cap
        elif raw_vy < -cap:
            raw_vy = -cap

        alpha = cfg.SPEED_EMA_ALPHA
        self.vx += alpha * (raw_vx - self.vx)
        self.vy += alpha * (raw_vy - self.vy)

        self.last_x = x_mm
        self.last_y = y_mm
        return self.vx, self.vy

    def speed(self):
        return speed_of(self.vx, self.vy)

    def direction(self):
        return direction_deg(self.vx, self.vy)


class Tracker:
    """单球跟踪：门限 + 位置平滑 + 常速度外推 + 丢帧计数。"""

    def __init__(self, cfg):
        self.cfg = cfg
        self.last_x = None
        self.last_y = None
        self.vx = 0.0
        self.vy = 0.0
        self.lost = 0
        self.valid = False

    def _predict(self, dt_ms):
        return (self.last_x + self.vx * dt_ms / 1000.0,
                self.last_y + self.vy * dt_ms / 1000.0)

    def update(self, blobs, dt_ms):
        """输入本帧候选和帧间隔，返回 (x, y, valid, lost)。

        - 正常跟踪：取距预测点最近、且在 MAX_JUMP_PX 内的候选。
        - 没有候选/候选太远：丢帧计数 +1；<=3 帧用预测值且 valid=1。
        - 连续丢帧 >3：valid=0；下一帧解除门限，用最大候选重新捕获。
        """
        cfg = self.cfg

        dt = dt_ms
        if dt < 1:
            dt = 1
        elif dt > cfg.MAX_DT_MS:
            dt = cfg.MAX_DT_MS

        # 第一次有目标：取最像球的候选，初始化位置。
        if self.last_x is None:
            b = pick_best(blobs)
            if b is None:
                self.valid = False
                return (0.0, 0.0, False, 0)
            self._accept(b, dt, first=True)
            return (self.last_x, self.last_y, True, 0)

        # 已经丢够帧数：重新捕获，接受最像球的候选并重置速度。
        if self.lost > cfg.LOST_FRAMES_MAX:
            b = pick_best(blobs)
            if b is not None:
                self._accept(b, dt, first=True)
                return (self.last_x, self.last_y, True, 0)
            self.valid = False
            return (self.last_x, self.last_y, False, self.lost)

        # 正常锁定：只要预测点附近的候选。
        pred_x, pred_y = self._predict(dt)
        b = pick_near(blobs, pred_x, pred_y, cfg.MAX_JUMP_PX)
        if b is not None:
            self._accept(b, dt)
            return (self.last_x, self.last_y, True, 0)

        # 丢帧：外推；速度逐步衰减，避免越推越远。
        self.lost += 1
        self.vx *= 0.8
        self.vy *= 0.8
        if self.lost <= cfg.LOST_FRAMES_MAX:
            self.last_x = pred_x
            self.last_y = pred_y
            self.valid = True
        else:
            self.valid = False
        return (self.last_x, self.last_y, self.valid, self.lost)

    def _accept(self, blob, dt_ms, first=False):
        cfg = self.cfg
        measure_x = float(blob.cx)
        measure_y = float(blob.cy)

        if first or self.last_x is None:
            self.last_x = measure_x
            self.last_y = measure_y
            self.vx = 0.0
            self.vy = 0.0
        else:
            dt_s = dt_ms / 1000.0

            if getattr(cfg, "PREDICT_BEFORE_FILTER", False):
                # α-β 形式：先按速度预测到本帧，再用残差修正。
                # 匀速运动时残差接近 0，几乎没有滞后；
                # 原来的 "last + α*(meas-last)" 对匀速运动稳态滞后 (1-α)/α*Δt。
                px = self.last_x + self.vx * dt_s
                py = self.last_y + self.vy * dt_s
                rx = measure_x - px
                ry = measure_y - py
                self.last_x = px + cfg.EMA_ALPHA * rx
                self.last_y = py + cfg.EMA_ALPHA * ry
                self.vx += cfg.VEL_ALPHA * (rx / dt_s)
                self.vy += cfg.VEL_ALPHA * (ry / dt_s)
            else:
                new_vx = (measure_x - self.last_x) / dt_s
                new_vy = (measure_y - self.last_y) / dt_s
                self.vx = self.vx + cfg.VEL_ALPHA * (new_vx - self.vx)
                self.vy = self.vy + cfg.VEL_ALPHA * (new_vy - self.vy)
                self.last_x = self.last_x + cfg.EMA_ALPHA * (measure_x - self.last_x)
                self.last_y = self.last_y + cfg.EMA_ALPHA * (measure_y - self.last_y)

        self.lost = 0
        self.valid = True
