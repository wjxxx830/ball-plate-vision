# -*- coding: utf-8 -*-
"""相机初始化、候选筛选和画面绘制（OpenMV 固件 v5.x，import csi）。

上机前把本目录（lib）整体复制到 OpenMV 的 U 盘根目录：
- 没有 SD 卡：/flash/lib
- 有 SD 卡：/sdcard/lib（启动目录会切到 SD 卡）
"""

import csi

try:
    import omv
except Exception:
    omv = None

import ball_config as C
import ball_core as core
import coord_transform as ct

_FRAMESIZES = {
    "QQVGA": csi.QQVGA,
    "QVGA": csi.QVGA,
    "VGA": csi.VGA,
}

_PIXFORMATS = {
    "RGB565": csi.RGB565,
    "GRAYSCALE": csi.GRAYSCALE,
}


def init_camera():
    """初始化并锁定相机，返回 csi.CSI 对象。"""
    cam = csi.CSI()
    cam.reset()
    cam.pixformat(_PIXFORMATS[C.PIXFORMAT])
    cam.framesize(_FRAMESIZES[C.FRAMESIZE])
    try:
        cam.framebuffers(C.FRAMEBUFFERS)
    except Exception:
        # 个别固件/内存状态下不支持多缓冲，保持默认即可。
        pass

    # 亮度/对比度/饱和度：**必须在自动曝光收敛之前**设置。
    # 实测（H7 Plus 固件 5.0.1）：在 AE 已收敛、但还没锁定曝光时调用
    # `cam.saturation(0)`，画面会直接过曝——mean 47 -> 96、min 13 -> 80，
    # 整个画面几乎全白（01 不走 lib 所以看不出来，05 一进 init_camera 就白）。
    # 另外 0 本来就是这几项的默认值，所以为 0 时直接跳过，不做无效调用。
    for attr, method in (("BRIGHTNESS", "brightness"),
                         ("CONTRAST", "contrast"),
                         ("SATURATION", "saturation")):
        value = getattr(C, attr, None)
        if not value:          # None 或 0 都跳过
            continue
        try:
            getattr(cam, method)(int(value))
        except Exception as e:
            print("[CAM] %s skipped:" % attr.lower(), e)

    # 先让自动曝光/增益/白平衡收敛（此时 bcs 已经生效）；这一帧会被丢弃。
    cam.snapshot(time=C.SETTLE_MS)

    if C.LOCK_GAIN:
        gain = float(getattr(C, "GAIN_DB", 0.0) or 0.0)
        try:
            if gain > 0.0:
                # 固定增益：让每次开机的成像条件一致，阈值才有可比性
                cam.auto_gain(False, gain_db=gain)
            else:
                cam.auto_gain(False)
        except Exception as e:
            print("[CAM] gain lock skipped:", e)
    if C.LOCK_WHITEBAL:
        wb = getattr(C, "WB_GAIN_DB", None)
        try:
            if wb is None:
                cam.auto_whitebal(False)
            else:
                cam.auto_whitebal(
                    False, rgb_gain_db=tuple(float(v) for v in wb))
        except Exception as e:
            print("[CAM] whitebal lock skipped:", e)
            try:
                cam.auto_whitebal(False)
            except Exception:
                pass

    # 08_camera_tune.py 的亮度/对比度/饱和度已在上面（收敛之前）处理，
    # 这里不能再调用一次——在 AE 收敛后调用 saturation() 会导致过曝。
    if C.LOCK_EXPOSURE:
        exposure = C.EXPOSURE_US
        if exposure <= 0:
            try:
                exposure = cam.exposure_us()
            except Exception:
                exposure = 0
        if exposure > 0:
            try:
                cam.auto_exposure(False, exposure_us=exposure)
            except Exception as e:
                # 锁定失败不致命：继续用自动曝光，打印出来提示重跑。
                print("[CAM] exposure lock skipped:", e)

    if omv is not None and not is_h7_plus():
        print("[CAM] WARNING: board is not H7 Plus:", board_name(), board_id())
        print("[CAM] check firmware OPENMV4P (wrong firmware -> green/purple image)")
    return cam


def board_name():
    try:
        return str(omv.board_type())
    except Exception:
        return "unknown"


def board_id():
    try:
        return str(omv.board_id())
    except Exception:
        return "unknown"


def is_h7_plus():
    # board_type() 在 H7 Plus 上也可能返回 "H7"；
    # 部分固件的 board_id() 返回十六进制 ID（本机看到 "393439333033510700390032"），
    # 里面没有型号字符串，无法据此区分 H7 / H7 Plus。
    text = (board_name() + " " + board_id()).upper()
    if ("H7 PLUS" in text) or ("4P" in text) or ("OPENMV4P" in text):
        return True
    # 认不出型号时不误报：H7 系列都算通过，避免每次启动都刷假警告。
    # 真要确认板型，看 IDE 状态栏或 print(omv.board_id()) 的完整输出。
    return board_name().upper().startswith("H7")


def camera_info(cam):
    """返回一行相机信息，便于串口日志。"""
    try:
        cid = cam.cid()
    except Exception:
        cid = 0
    try:
        exposure = cam.exposure_us()
    except Exception:
        exposure = -1
    try:
        gain = cam.gain_db()
    except Exception:
        gain = -1.0
    try:
        wb = cam.rgb_gain_db()
    except Exception:
        wb = None
    try:
        bcs = (cam.brightness(), cam.contrast(), cam.saturation())
    except Exception:
        bcs = None
    return "board=%s cid=0x%X %dx%d %s exposure=%sus gain=%.1fdB wb=%s bcs=%s" % (
        board_name(), cid, cam.width(), cam.height(), C.FRAMESIZE,
        exposure, gain, wb, bcs)


_plate_rect_cache = None


def plate_rect(iw, ih):
    """返回台面掩膜/候选过滤用的像素矩形 (x, y, w, h)。

    两种来源：
    - `PLATE_MM > 0` 且已标定：按平台 ±PLATE_MM 的四角**自动算出**包围矩形，
      跟着标定走，重标九点或挪相机后不需要手工改像素值；
    - 否则用固定的 `PLATE_PIXELS`（老办法，机位变了要重量）。

    结果缓存（一次运行内标定不会变），避免每帧都做 4 次 H 反算。
    """
    global _plate_rect_cache

    mm = float(getattr(C, "PLATE_MM", 0.0) or 0.0)
    if mm <= 0.0 or not ct.is_ready():
        return getattr(C, "PLATE_PIXELS", None)
    if _plate_rect_cache is not None:
        return _plate_rect_cache

    pts = []
    for (x, y) in ((-mm, -mm), (mm, -mm), (mm, mm), (-mm, mm)):
        p = ct.platform_to_pixel(x, y)
        if p is None:
            return getattr(C, "PLATE_PIXELS", None)
        pts.append(p)
    us = [p[0] for p in pts]
    vs = [p[1] for p in pts]
    x0 = int(max(0.0, min(us)))
    y0 = int(max(0.0, min(vs)))
    x1 = int(min(float(iw - 1), max(us)))
    y1 = int(min(float(ih - 1), max(vs)))
    if x1 <= x0 or y1 <= y0:
        return getattr(C, "PLATE_PIXELS", None)

    _plate_rect_cache = (x0, y0, x1 - x0 + 1, y1 - y0 + 1)
    print("[VIS] plate rect from PLATE_MM=%.0f: %s" % (mm, _plate_rect_cache))
    return _plate_rect_cache


def mask_plate(img):
    """把台面矩形以外的像素涂黑：等效于"裁剪画面"，但不动传感器窗口。

    为什么不直接用 csi.window() 真裁剪：那会改变视场和主点，
    等于把已经标好的内参 K 和单应 H 全部作废。涂黑则一个坐标都不动。

    涂黑之后：桌面、手、白纸、画面四角的亮斑在**分割阶段**就不存在了，
    不再是"先检出再过滤"，也不会出现亮块和球 merge 到一起的情况。
    开销是 4 次矩形填充，可以忽略。

    矩形来源见 plate_rect()：PLATE_MM>0 时按 ±PLATE_MM 自动算。
    """
    if not bool(getattr(C, "PLATE_MASK", True)):
        return
    iw = img.width()
    ih = img.height()
    rect = plate_rect(iw, ih)
    if not rect:
        return

    x0, y0, w, h = rect
    x1 = x0 + w
    y1 = y0 + h
    if x1 > iw:
        x1 = iw
        w = x1 - x0
    if y1 > ih:
        y1 = ih
        h = y1 - y0
    if w <= 0 or h <= 0:
        return

    black = (0, 0, 0)
    if x0 > 0:
        _fill_rect(img, (0, 0, x0, ih), black)
    if x1 < iw:
        _fill_rect(img, (x1, 0, iw - x1, ih), black)
    if y0 > 0:
        _fill_rect(img, (x0, 0, w, y0), black)
    if y1 < ih:
        _fill_rect(img, (x0, y1, w, ih - y1), black)


_mask_style = None


def _fill_rect(img, rect, color):
    """用黑色矩形覆盖。不同固件对 draw_rectangle 的 fill 支持不一样，
    这里按顺序试几种写法，第一次成功后记住（_mask_style），避免每帧都试错。
    """
    global _mask_style
    if _mask_style == "none":
        return False
    styles = ("fill", "mask_rect", "thickness0") if _mask_style is None else (_mask_style,)
    for style in styles:
        try:
            if style == "fill":
                img.draw_rectangle(rect, color=color, fill=True)
            elif style == "mask_rect":
                img.mask_rectangle(rect[0], rect[1], rect[2], rect[3], color=color)
            else:
                img.draw_rectangle(rect, color=color, thickness=0)
            if _mask_style is None:
                _mask_style = style
                print("[VIS] plate mask style:", style)
            return True
        except Exception:
            continue
    if _mask_style is None:
        print("[VIS] WARNING: cannot fill rectangles, plate mask disabled")
        _mask_style = "none"
    return False


def find_candidates(img, loose=False):
    """颜色分割后用形状条件筛出像球的候选列表。

    标定完成后还会用平台边界做一次"优先排序"（不是硬丢弃）：
    - 只要界内（球心落在 PLATFORM_* 之内）有候选，就只返回界内的，
      这样画面四角的亮斑/白纸/手就不会靠面积把球挤掉
      （实测见过 1309 px 的假目标 vs 95 px 的球）；
    - 界内一个候选都没有时，退回返回全部候选——球滚到台面边上、暂时越界时
      仍然能看见框（此时 mm_ok=0），不会因为这道过滤把球整个丢掉。
    """
    kwargs = {
        "pixels_threshold": C.MIN_PIXELS,
        "area_threshold": C.MIN_PIXELS,
        "merge": True,
        "margin": C.MERGE_MARGIN,
    }
    if C.ROI:
        kwargs["roi"] = C.ROI

    # 把台面以外涂黑（等效于"裁剪画面"，但不动传感器窗口：
    # 内参 K、单应 H、所有像素坐标都不变，标定完全不用重做）。
    mask_plate(img)

    use_platform = bool(getattr(C, "REQUIRE_PLATFORM", True)) and ct.is_ready()

    blobs = img.find_blobs(C.THRESHOLDS, **kwargs)

    good = []
    for blob in blobs:
        if core.is_ball_like(blob, C, loose):
            good.append(blob)

    if not good:
        return good

    prect = plate_rect(img.width(), img.height())

    def _in_plate(blob):
        """候选中心是否在台面上（像素矩形 + mm 边界，两个都过才算）。"""
        rect = prect
        if rect:
            x0, y0, w, h = rect
            if not (x0 <= blob.cx <= x0 + w and y0 <= blob.cy <= y0 + h):
                return False
        if use_platform:
            return ct.pixel_to_platform(blob.cx, blob.cy)[2]
        return True

    inside = []
    outside = []
    for blob in good:
        (inside if _in_plate(blob) else outside).append(blob)

    if bool(getattr(C, "DEBUG_CANDIDATES", False)):
        _debug_dump(good, inside)

    if inside or not use_platform:
        return inside if inside else good

    # 界内没有候选：退回旧行为，别把球也一起丢掉
    return outside


_dbg_counter = 0


def _debug_dump(good, inside):
    """DEBUG_CANDIDATES=True 时，每 10 帧打印一次候选清单，用来查"哪个候选被谁吃掉"。

    输出形如：
        [VIS] n=2 kept=1 | (96,41) a=95 round=0.91 den=0.78 IN
                          | (19,220) a=1309 round=0.73 den=0.61 OUT
    """
    global _dbg_counter
    _dbg_counter += 1
    if _dbg_counter % 10:
        return
    parts = []
    for b in good:
        on = b in inside
        try:
            rnd = float(b.roundness)
            den = float(b.density)
        except Exception:
            rnd = den = -1.0
        parts.append("(%d,%d) a=%d round=%.2f den=%.2f %s"
                     % (b.cx, b.cy, b.pixels, rnd, den, "IN" if on else "OUT"))
    print("[VIS] n=%d kept=%d | %s" % (len(good), len(inside), " | ".join(parts)))


def draw_candidate(img, blob, color=(0, 128, 255)):
    """画候选框（蓝色细框），用于调试。"""
    img.draw_rectangle(blob.rect, color=color, thickness=1)


def draw_target(img, x, y, valid, lost):
    """画跟踪点：绿=测量/有效，黄=外推，红=失效。"""
    if not valid:
        color = (255, 0, 0)
    elif lost > 0:
        color = (255, 255, 0)
    else:
        color = (0, 255, 0)
    img.draw_cross((int(x), int(y)), color=color, size=8, thickness=2)


def draw_status(img, text):
    """左上角状态文字。"""
    img.draw_string((6, 6), text, color=(255, 255, 255))
