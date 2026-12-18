# -*- coding: utf-8 -*-
"""第 2 步：阈值采样与预览（依赖 lib/ball_vision，和 03/04 用同一套相机参数）。

用法（OpenMV IDE）：
1. 把白色小球放在画面正中心的绿色小方框内，球要完全盖住方框；
2. 运行本文件，等 3 秒倒计时结束；
3. 串口会打印一行 THRESHOLDS = [(...)]，复制到
   openmv/lib/ball_config.py 覆盖原来的 THRESHOLDS；
4. 之后画面会用这个阈值实时画出色块，可再用
   Tools -> Machine Vision -> Threshold Editor 微调：
   在脚本里选中阈值元组，右键选择阈值编辑器，调完 OK 会写回。

说明：
- 采样方框 SAMPLE_BOX 必须小于球的直径，否则统计里会混入深色背景；
- 采样取 5 帧的 L/A/B 四分位并集，再留出余量；
- 本文件只做颜色分割，不加形状筛选，方便看出阈值是否干净；
- 相机初始化统一用 ball_vision.init_camera()，这样 08 调好的曝光/增益/
  白平衡/亮度/对比度/饱和度会和 03/04 一致。
"""

import time

try:
    import csi  # type: ignore  # noqa: F401
except ImportError:
    raise SystemExit(
        "02_threshold_probe.py 是 OpenMV 摄像头脚本，必须在 OpenMV IDE 里运行；\n"
        "VS Code + jidian 环境只用于编辑和跑 PC 端 tools/ 标定工具，不能直接运行本脚本。"
    )

import ball_config as C
import ball_vision as v

# ★ 分辨率挡位：None = 用 ball_config.RESOLUTION；或 "QQVGA" / "QVGA" / "VGA"
PRESET = None
C.use_resolution(PRESET)

# 采样框/帧数/余量都取自 ball_config（会随挡位缩放：QVGA 8px -> QQVGA 4px）
SAMPLE_BOX = C.SAMPLE_BOX
SAMPLE_FRAMES = C.SAMPLE_FRAMES
MARGIN_L = C.SAMPLE_MARGIN_L
MARGIN_AB = C.SAMPLE_MARGIN_AB


def clamp(value, low, high):
    if value < low:
        return low
    if value > high:
        return high
    return value


def mean_box(cam):
    """画面中心 SAMPLE_BOX x SAMPLE_BOX 的 ROI。"""
    width = cam.width()
    height = cam.height()
    box = SAMPLE_BOX
    if box >= width or box >= height:
        box = min(width, height) // 2
    x = width // 2 - box // 2
    y = height // 2 - box // 2
    return (x, y, box, box)


def main():
    # 和 03/04/05 完全同一套相机初始化（含 08 调好的手动参数）。
    cam = v.init_camera()
    roi = mean_box(cam)
    print("[02] sample ROI:", roi, " place the ball inside the box")

    # 3 秒倒计时：保持实时画面，方便对位。
    start = time.ticks_ms()
    while True:
        img = cam.snapshot()
        left_ms = 3000 - time.ticks_diff(time.ticks_ms(), start)
        if left_ms <= 0:
            break
        img.draw_rectangle(roi, color=(0, 255, 0), thickness=2)
        img.draw_string((6, 6), "put WHITE ball in box: %d" % (left_ms // 1000 + 1),
                        color=(255, 255, 255))

    # 多帧采样，取四分位并集，避免单帧噪声。
    l_low, l_high = 100, 0
    a_low, a_high = 127, -128
    b_low, b_high = 127, -128
    for _ in range(SAMPLE_FRAMES):
        img = cam.snapshot()
        stats = img.get_statistics(roi=roi)
        l_low = min(l_low, stats.l_lq)
        l_high = max(l_high, stats.l_uq)
        a_low = min(a_low, stats.a_lq)
        a_high = max(a_high, stats.a_uq)
        b_low = min(b_low, stats.b_lq)
        b_high = max(b_high, stats.b_uq)

    threshold = (
        clamp(l_low - MARGIN_L, 0, 100),
        clamp(l_high + MARGIN_L, 0, 100),
        clamp(a_low - MARGIN_AB, -128, 127),
        clamp(a_high + MARGIN_AB, -128, 127),
        clamp(b_low - MARGIN_AB, -128, 127),
        clamp(b_high + MARGIN_AB, -128, 127),
    )

    print("[02] sampled LAB quartiles: L %d..%d  A %d..%d  B %d..%d" % (
        l_low, l_high, a_low, a_high, b_low, b_high))
    print("[02] copy this line into openmv/lib/ball_config.py:")
    print("THRESHOLDS = [%s]" % (threshold,))
    print("[02] previewing with the sampled threshold ...")

    # 用采样阈值实时预览：所有色块都画出来，方便判断阈值是否干净。
    fps = 0.0
    fps_start = time.ticks_ms()
    fps_frames = 0
    while True:
        img = cam.snapshot()
        fps_frames += 1
        now = time.ticks_ms()
        elapsed = time.ticks_diff(now, fps_start)
        if elapsed >= 1000:
            fps = fps_frames * 1000.0 / elapsed
            fps_start = now
            fps_frames = 0

        img.draw_rectangle(roi, color=(0, 255, 0), thickness=1)
        blobs = img.find_blobs([threshold], pixels_threshold=C.MIN_PIXELS,
                               merge=True, margin=C.MERGE_MARGIN,
                               x_stride=int(getattr(C, "BLOB_X_STRIDE", 2)),
                               y_stride=int(getattr(C, "BLOB_Y_STRIDE", 1)))
        for blob in blobs:
            img.draw_rectangle(blob.rect, color=(255, 0, 0), thickness=1)
            img.draw_cross((blob.cx, blob.cy), color=(255, 0, 0), size=5, thickness=1)
        img.draw_string((6, 6), "blobs=%d fps=%.1f" % (len(blobs), fps),
                        color=(255, 255, 255))


main()
