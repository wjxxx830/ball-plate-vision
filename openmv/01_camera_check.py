# -*- coding: utf-8 -*-
"""第 1 步：相机自检（不依赖 lib，可直接运行）。

用法（OpenMV IDE）：
1. 插上 OpenMV H7 Plus，点左下角“连接”；
2. File -> Open 本文件；
3. 点绿色三角运行，观察右侧 Frame Buffer 和下方串口终端。

预期：
- 串口打印 uname、cid=0x5640（OV5640）、320x240；
- 画面实时刷新，中心有红色十字，左上角显示 fps 和分辨率；
- QVGA 下目标 >= 25 fps（最低要求 15 fps）。

注意：
- 本文件面向 OpenMV 固件 v5.x（import csi）。若报
  “no module named 'csi'”，请先在 IDE 里升级固件到 5.0.1。
- 自动曝光/增益/白平衡会先收敛 2 s，再锁定；锁定后画面亮度不再自动变化。
"""

import os
import time

import csi

# ★ 分辨率挡位：None = 用 ball_config.RESOLUTION；或 "QQVGA" / "QVGA" / "VGA"
PRESET = None

_FRAMESIZES = {"QQVGA": csi.QQVGA, "QVGA": csi.QVGA, "VGA": csi.VGA}

try:
    import ball_config as _cfg
    _cfg.use_resolution(PRESET)
    FRAMESIZE = _FRAMESIZES.get(str(_cfg.FRAMESIZE).upper(), csi.QVGA)
    PIXFORMAT = (csi.GRAYSCALE
                 if str(getattr(_cfg, "PIXFORMAT", "RGB565")).upper() == "GRAYSCALE"
                 else csi.RGB565)
except ImportError:
    FRAMESIZE = csi.QVGA
    PIXFORMAT = csi.RGB565
SETTLE_MS = 2000


def main():
    print("=" * 52)
    print("[01] OpenMV camera check")
    try:
        print("[01] uname:", os.uname())
    except Exception:
        pass
    try:
        import omv
        board = str(omv.board_type())
        board_id = str(omv.board_id())
        print("[01] board:", board, board_id)
        print("[01] firmware:", omv.version_string())
        upper = (board + " " + board_id).upper()
        if not ("H7 PLUS" in upper or "4P" in upper or "OPENMV4P" in upper):
            print("[01] WARNING: board is not H7 Plus; check the OPENMV4P firmware")
    except Exception as err:
        print("[01] omv info unavailable:", err)

    cam = csi.CSI()
    cam.reset()
    cam.pixformat(PIXFORMAT)
    cam.framesize(FRAMESIZE)
    cam.snapshot(time=SETTLE_MS)

    # 锁定画面参数，避免后续阈值随自动曝光漂移。
    cam.auto_gain(False)
    cam.auto_whitebal(False)
    try:
        exposure = cam.exposure_us()
        cam.auto_exposure(False, exposure_us=exposure)
    except Exception as e:
        print("[01] exposure lock skipped:", e)

    print("[01] cid=0x%X  width=%d  height=%d" % (
        cam.cid(), cam.width(), cam.height()))
    try:
        print("[01] exposure=%sus  gain=%.1fdB  whitebal=%s" % (
            cam.exposure_us(), cam.gain_db(), str(cam.rgb_gain_db())))
    except Exception:
        pass
    print("[01] running...")

    fps = 0.0
    fps_start = time.ticks_ms()
    fps_frames = 0

    while True:
        img = cam.snapshot()

        # 每秒统计一次帧率。
        fps_frames += 1
        now = time.ticks_ms()
        elapsed = time.ticks_diff(now, fps_start)
        if elapsed >= 1000:
            fps = fps_frames * 1000.0 / elapsed
            print("[01] fps=%.1f" % fps)
            fps_start = now
            fps_frames = 0

        # 中心十字用来检查平台中心是否对准画面中心。
        width = cam.width()
        height = cam.height()
        img.draw_cross((width // 2, height // 2), color=(255, 0, 0), size=8, thickness=2)
        img.draw_rectangle((0, 0, width - 1, height - 1), color=(255, 255, 255), thickness=1)
        img.draw_string((6, 6), "fps %.1f  %dx%d" % (fps, width, height),
                        color=(255, 255, 255))


main()
