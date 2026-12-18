# -*- coding: utf-8 -*-
"""09 俯视预览：实时做「整幅去畸变 + 四点单应」，只显示平台上的矩形区域。

独立的调试/验收工具，不影响 03/04/05/main。

两步流程
--------
1. `img.lens_corr(LENS_STRENGTH)` —— **整幅图**做径向去畸变。
   官方说明：strength 没有解析公式，1.0 属温和、2.0 属强鱼眼，默认 1.8；
   具体值要边看边调，标准是"台面上原本画直的线在预览里也是直的"。
2. `img.rotation_corr(corners=...)` —— 四点单应，把这块矩形还原成正矩形。
   开了第 1 步后，四角必须用 `platform_to_pixel(..., distort=False)` 的理想坐标。

裁剪范围
--------
默认想要 ±87 mm，但**能取多少取决于画面覆盖**：
- x 方向：±87 mm 落在 u 42~283，画面内 → 保 87；
- y 方向：±87 mm 的 y=+87 落在 v≈244，而画面只到 239 → 会被自动缩到约 **±81**。
所以脚本按轴分别取最大：能到 87 的轴保 87，够不到的轴收到最大值。
结果会在启动时打印，例如：`x=±87 y=±81 mm`。

注意
----
- `transform=`（3×3 矩阵）只在 N6 上生效，H7 Plus 会被静默忽略，只能用 rotation_corr；
- 官方对 corners 的描述是"把给的四点当作已知矩形还原成矩形"，**不保证铺满输出画面**。
  所以四个角画了彩色十字（红=左上 绿=右上 蓝=右下 黄=左下）做自检：
  变换后它们应该落在预览画面的四个角上。如果没落在角上，说明还需要调 zoom/裁剪；
- 输出固定 320x240，矩形是 180x152 mm，比例接近但不完全一致。

运行：OpenMV IDE 里直接跑（lib 已上传）。
"""

import math
import time

import ball_config as C
import ball_core as core
import ball_vision as v
import coord_transform as ct

# ★ 分辨率挡位：None = 用 ball_config.RESOLUTION；或 "QQVGA" / "QVGA" / "VGA"
PRESET = None
C.use_resolution(PRESET)

# ---------------- 参数 ----------------
WANT_MM_X = 87.0        # 期望的 x 半宽（能覆盖就保这个值）
WANT_MM_Y = 87.0        # 期望的 y 半高
GRID_MM = 30.0          # 网格间距
LENS_STRENGTH = 1.8     # 整幅去畸变强度；1.0~2.0 之间试，0 = 关掉
DETECT = True           # False：只预览不识别（帧率更高）
SHOW_CORNER_MARKS = True

# ZOOM：显示范围缩放。rotation_corr(corners=) 只保证"矩形还原成矩形"，
# 不保证铺满画面，所以实际显示多少要靠它调：
#   ZOOM = 1.0  -> 按内部投影（默认）
#   ZOOM < 1.0  -> 看到更多（裁切变少）
#   ZOOM > 1.0  -> 看到更少（放大）
ZOOM = 1.0

# FLIP_Y：显示方向。False -> y+ 朝画面下方（与当前 CALIB_GRID_MM 一致：
#   第 1 点 (-85,-65) 在画面上方）；True -> y+ 朝画面上方（对应"y 向前"的说法）。
# 注意：这只影响预览的显示方向，不改变 03/04 输出的 mm 数值。
FLIP_Y = False

# FOV_DEG：垂直视场角，rotation_corr 用它算投影。**默认 60 度是错的**：
# 按内参 fy 算出来，本机是 2*atan(120/292.87) = 44.56 度。
# 填 0 表示自动按内参算（推荐）。这个值差多少，预览就会被放大/缩小多少。
FOV_DEG = 0.0


def _auto_fov(h):
    """按内参 fy 和画面高度算垂直视场角（度）。"""
    try:
        fy = float(C.CAMERA_MATRIX[1][1])
    except Exception:
        return 60.0
    if fy <= 0.0:
        return 60.0
    return 2.0 * math.degrees(math.atan((h / 2.0) / fy))

CORNER_COLORS = ((255, 0, 0), (0, 255, 0), (0, 0, 255), (255, 255, 0))


def _y_top_bot(my):
    """输出画面上边缘/下边缘对应的 y（mm）。FLIP_Y 决定 y+ 朝上还是朝下。"""
    return (my, -my) if FLIP_Y else (-my, my)


def _corners(mx, my, distort):
    y_top, y_bot = _y_top_bot(my)
    pts = []
    for (x, y) in ((-mx, y_top), (mx, y_top), (mx, y_bot), (-mx, y_bot)):
        p = ct.platform_to_pixel(x, y, distort=distort)
        if p is None:
            return None
        pts.append(p)
    return pts


def _fits(pts, w, h):
    for p in pts:
        if p[0] < 0.0 or p[0] > w - 1.0 or p[1] < 0.0 or p[1] > h - 1.0:
            return False
    return True


def _fit_axes(want_x, want_y, distort, w, h):
    """按轴分别取最大：哪个方向出画就只缩那个方向。"""
    mx, my = want_x, want_y
    for _ in range(60):
        pts = _corners(mx, my, distort)
        if pts is None:
            return None, None
        bad_x = any(p[0] < 0.0 or p[0] > w - 1.0 for p in pts)
        bad_y = any(p[1] < 0.0 or p[1] > h - 1.0 for p in pts)
        if not bad_x and not bad_y:
            return mx, my
        if bad_y:
            my -= 2.0
        if bad_x:
            mx -= 2.0
        if mx < 20.0 or my < 20.0:
            return None, None
    return None, None


def _to_out(x_mm, y_mm, mx, my, w, h):
    y_top, y_bot = _y_top_bot(my)
    px = int((x_mm + mx) / (2.0 * mx) * (w - 1))
    py = int((y_mm - y_top) / (y_bot - y_top) * (h - 1))
    return px, py


_line_style = None


def _line(img, x1, y1, x2, y2, color):
    global _line_style
    styles = ("tuple", "ints") if _line_style is None else (_line_style,)
    for style in styles:
        try:
            if style == "tuple":
                img.draw_line((x1, y1, x2, y2), color=color)
            else:
                img.draw_line(x1, y1, x2, y2, color=color)
            if _line_style is None:
                _line_style = style
                print("[09] draw_line style:", style)
            return True
        except Exception:
            continue
    if _line_style is None:
        print("[09] WARNING: 画不了线，网格会缺失")
        _line_style = "none"
    return False


def main():
    use_distort = LENS_STRENGTH > 0.0

    # 相机先起来才知道分辨率
    C.PLATE_MASK = False           # 预览要看真实画面
    cam = v.init_camera()
    w, h = cam.width(), cam.height()

    fov = FOV_DEG if FOV_DEG > 0.0 else _auto_fov(h)

    mx, my = _fit_axes(WANT_MM_X, WANT_MM_Y, not use_distort, w, h)
    if mx is None:
        print("[09] 算不出可用区域（标定缺失或画面异常）")
        return
    if mx != WANT_MM_X or my != WANT_MM_Y:
        print("[09] 画面覆盖不够，已按轴取最大：x=±%.0f y=±%.0f mm（期望 ±%.0f/±%.0f）"
              % (mx, my, WANT_MM_X, WANT_MM_Y))

    corners = _corners(mx, my, not use_distort)
    print("[09] corners(%s): %s"
          % ("理想坐标" if use_distort else "原始坐标",
             tuple((int(round(p[0])), int(round(p[1]))) for p in corners)))
    print("[09] %s" % v.camera_info(cam))
    print("[09] area x=±%.0f y=±%.0f mm  grid=%.0f  lens_corr=%.2f  fov=%.2f (自动)  zoom=%.2f  flip_y=%s"
          % (mx, my, GRID_MM, LENS_STRENGTH, fov, ZOOM, FLIP_Y))
    print("[09] detect=%s  corner_marks=%s" % (DETECT, SHOW_CORNER_MARKS))
    print("t_ms,fps,x_mm,y_mm,mm_ok,proc_ms")

    fps = 0.0
    fps_start = time.ticks_ms()
    fps_frames = 0
    frame_index = 0

    while True:
        img = cam.snapshot()
        t0 = time.ticks_ms()

        x_mm = y_mm = 0.0
        found = False
        if DETECT:
            best = core.pick_best(v.find_candidates(img))
            if best is not None:
                x_mm, y_mm, ok = ct.pixel_to_platform(best.cx, best.cy)
                found = bool(ok)

        # 第 1 步：整幅去畸变
        if use_distort:
            try:
                img.lens_corr(LENS_STRENGTH)
            except Exception as err:
                print("[09] lens_corr 失败:", err)

        if SHOW_CORNER_MARKS:
            for i, p in enumerate(corners):
                img.draw_cross((int(round(p[0])), int(round(p[1]))),
                               color=CORNER_COLORS[i], size=6, thickness=2)

        # 第 2 步：四点单应。fov 必须和真实镜头一致（默认 60 度会把画面放大错），
        # 依次降级：corners+fov+zoom -> corners+fov -> corners
        cpts = tuple((int(round(p[0])), int(round(p[1]))) for p in corners)
        attempts = ({"corners": cpts, "fov": fov, "zoom": ZOOM},
                    {"corners": cpts, "fov": fov},
                    {"corners": cpts})
        done = False
        last_err = None
        for kw in attempts:
            try:
                img.rotation_corr(**kw)
                done = True
                break
            except Exception as err:
                last_err = err
        if not done:
            print("[09] rotation_corr 不可用:", last_err)
            return

        w, h = img.width(), img.height()
        n = int(min(mx, my) / GRID_MM)
        for k in range(-n, n + 1):
            gx, _ = _to_out(k * GRID_MM, 0.0, mx, my, w, h)
            _, gy = _to_out(0.0, k * GRID_MM, mx, my, w, h)
            color = (0, 255, 0) if k == 0 else (0, 96, 0)
            _line(img, gx, 0, gx, h - 1, color)
            _line(img, 0, gy, w - 1, gy, color)

        if found:
            px, py = _to_out(x_mm, y_mm, mx, my, w, h)
            img.draw_cross((px, py), color=(255, 255, 0), size=8, thickness=2)

        # 轴标注：让"画面哪个方向是 +x / +y"一眼可见，方便核对与实物是否一致
        for k in (-1, 0, 1):
            gx, _ = _to_out(k * mx, 0.0, mx, my, w, h)
            img.draw_string((min(max(gx - 8, 0), w - 26), h - 12),
                            "%+d" % int(k * mx), color=(0, 255, 0))
            _, gy = _to_out(0.0, k * my, mx, my, w, h)
            img.draw_string((2, min(max(gy - 6, 12), h - 14)),
                            "%+d" % int(k * my), color=(0, 255, 0))

        img.draw_string((4, 4), "x=%.0f y=%.0f %s fps=%.0f"
                        % (x_mm, y_mm, "OK" if found else "--", fps),
                        color=(255, 255, 255))

        proc_ms = time.ticks_diff(time.ticks_ms(), t0)

        fps_frames += 1
        now = time.ticks_ms()
        elapsed = time.ticks_diff(now, fps_start)
        if elapsed >= 1000:
            fps = fps_frames * 1000.0 / elapsed
            fps_start = now
            fps_frames = 0

        frame_index += 1
        if frame_index % C.PRINT_EVERY == 0:
            print("%d,%.1f,%.1f,%.1f,%d,%d"
                  % (now, fps, x_mm, y_mm, 1 if found else 0, proc_ms))


main()
