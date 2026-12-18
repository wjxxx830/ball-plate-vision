# -*- coding: utf-8 -*-
"""第 10 步（诊断）：帧率瓶颈探测——传感器读出 vs 曝光 vs 主循环开销。

用法：OpenMV IDE 里直接运行（不需要 lib，也不影响标定）。

它会依次测：
  1. QQVGA / QVGA / VGA 三种分辨率下，**只做 cam.snapshot()** 的裸采集 fps
     （不含识别、绘制、串口发送）；
  2. QQVGA 下，曝光从 21.45ms 逐步降到 1ms 的裸采集 fps。

怎么读结果：
  - 如果三种分辨率裸采集 fps 差不多 → 瓶颈是 OV5640 的读出（全幅缩放），
    QQVGA 不会更快；
  - 如果 QQVGA 的 fps 明显随曝光缩短而上升 → 瓶颈是曝光时间，
    把 ball_config.EXPOSURE_US 固定成小值（并补光/提增益）就能提帧率；
  - 裸采集 fps 明显高于 05 的 23 fps → 差额来自主循环（识别 + 串口）。
"""

import time

import csi

# 分辨率挡位（与 ball_config.RESOLUTION 对应）
PRESET_ORDER = ("QQVGA", "QVGA", "VGA")
FRAMESIZES = {"QQVGA": csi.QQVGA, "QVGA": csi.QVGA, "VGA": csi.VGA}
N_FRAMES = 60          # 每个配置测多少帧
SETTLE_MS = 2000       # 自动曝光收敛等待


def measure(cam, n=N_FRAMES):
    t0 = time.ticks_ms()
    for _ in range(n):
        cam.snapshot()
    dt = time.ticks_diff(time.ticks_ms(), t0)
    if dt <= 0:
        return 0.0
    return n * 1000.0 / dt


def setup(cam, framesize, settle_ms):
    cam.reset()
    cam.pixformat(csi.RGB565)
    cam.framesize(framesize)
    cam.snapshot(time=settle_ms)
    cam.auto_gain(False)
    cam.auto_whitebal(False)
    cam.auto_exposure(False, exposure_us=cam.exposure_us())


def main():
    cam = csi.CSI()

    print("=== 1) 分辨率 vs 裸采集 fps（AE 自动收敛后锁定） ===")
    for name in PRESET_ORDER:
        setup(cam, FRAMESIZES[name], SETTLE_MS)
        for _ in range(5):
            cam.snapshot()
        fps = measure(cam)
        print("  %-6s %3dx%-3d  exposure=%5dus  gain=%5.1fdB  -> %6.1f fps"
              % (name, cam.width(), cam.height(), cam.exposure_us(),
                 cam.gain_db(), fps))

    print("=== 2) QQVGA 下 曝光 vs 裸采集 fps ===")
    setup(cam, csi.QQVGA, SETTLE_MS)
    for exp in (21450, 15000, 10000, 5000, 2500, 1000):
        try:
            cam.auto_exposure(False, exposure_us=exp)
            for _ in range(5):
                cam.snapshot()
            fps = measure(cam)
            print("  exposure=%5dus -> %6.1f fps" % (exp, fps))
        except Exception as err:
            print("  exposure=%5dus 失败: %s" % (exp, err))

    print("=== 3) 当前配置下 加上识别（不串口）的 fps ===")
    try:
        import ball_config as C
        import ball_vision as v
        cam2 = v.init_camera()
        t0 = time.ticks_ms()
        for _ in range(30):
            img = cam2.snapshot()
            v.find_candidates(img)
        dt = time.ticks_diff(time.ticks_ms(), t0)
        print("  识别（find_candidates）整循环: %.1f fps" % (30 * 1000.0 / dt))
    except Exception as err:
        print("  跳过（缺少 lib）:", err)

    print("[10] done")


main()
