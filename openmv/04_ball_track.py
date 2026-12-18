# -*- coding: utf-8 -*-
"""第 4 步：单球跟踪（门限 + 外推 + valid），依赖 lib。

运行前同第 3 步：lib 已复制到摄像头、THRESHOLDS 已填好。
想看 mm：先完成 06/07 + tools 的两个标定并把矩阵写进 ball_config.py。

画面颜色：
- 蓝框：本帧候选（已通过形状筛选）；
- 绿十字：正常测量；
- 黄十字：<=3 帧外推；
- 红十字：连续丢帧超过 3 帧，valid=0（像素 valid）。

串口每 PRINT_EVERY 帧打印：
t_ms,fps,u,v,x_mm,y_mm,vx,vy,spd,dir,valid,lost,mm_ok,meas,proc_ms
- valid 是像素跟踪的 valid（含 <=3 帧外推）；
- mm_ok 表示该点落在平台范围内且有单应矩阵；
- vx/vy 是平台速度分量（mm/s），spd 是速度大小（mm/s），
  dir 是方向（度，+x 为 0°，+y 向前为 +90°）；
- 只有"真实测量且 mm_ok"的帧才更新速度，外推/丢帧/出界帧 vx/vy/spd 输出 0；
- 最终发给 ESP32 的 valid 是像素 valid 与 mm_ok 相与，见 05/main。

验收：
- 正常滚动 valid=1；
- 手遮挡 0.2 s：前 3 帧 valid 仍为 1（坐标外推），之后变 0；
- 手移开后 1~2 帧内恢复 valid=1；
- 快速推球不跳到远处白色干扰物（MAX_JUMP_PX 挡住）。
"""

import time

import ball_config as C
import ball_core as core
import ball_vision as v
import coord_transform as ct

# ★ 分辨率挡位：None = 用 ball_config.RESOLUTION；或 "QQVGA" / "QVGA" / "VGA"
PRESET = None
C.use_resolution(PRESET)


def main():
    cam = v.init_camera()
    tracker = core.Tracker(C)
    speed_est = core.SpeedEstimator(C)
    calib_ready = ct.is_ready()
    print("[04] ball track: %s" % v.camera_info(cam))
    print("[04] calibration:", "READY" if calib_ready else "NOT READY (mm=0)")
    print("t_ms,fps,u,v,x_mm,y_mm,vx,vy,spd,dir,valid,lost,mm_ok,meas,proc_ms")

    fps = 0.0
    fps_start = time.ticks_ms()
    fps_frames = 0
    frame_index = 0
    last_time = time.ticks_ms()
    last_valid = None

    while True:
        now = time.ticks_ms()
        dt_ms = time.ticks_diff(now, last_time)
        last_time = now

        img = cam.snapshot()
        t0 = time.ticks_ms()

        # 已经锁定（上一帧有目标）时用放宽的形状门槛：
        # 高速运动被运动模糊拉长的球也能继续跟住，位置仍受 MAX_JUMP_PX 门限约束。
        cands = v.find_candidates(img, loose=(tracker.last_x is not None))
        for blob in cands:
            v.draw_candidate(img, blob)

        x_px, y_px, valid, lost = tracker.update(cands, dt_ms)

        x_mm = 0.0
        y_mm = 0.0
        mm_ok = False
        if calib_ready:
            x_mm, y_mm, mm_ok = ct.pixel_to_platform(x_px, y_px)

        # 速度：只在真实测量且在平台内时更新；外推/丢帧/出界只衰减。
        measured = bool(valid and mm_ok and lost == 0)
        vx_mm, vy_mm = speed_est.update(x_mm, y_mm, dt_ms, measured)
        spd = core.speed_of(vx_mm, vy_mm)
        if not (valid and mm_ok):
            vx_mm, vy_mm, spd = 0.0, 0.0, 0.0

        if tracker.last_x is not None:
            v.draw_target(img, x_px, y_px, valid, lost)

        v.draw_status(img, "valid=%d lost=%d n=%d fps=%.1f" % (
            1 if valid else 0, lost, len(cands), fps))
        if calib_ready:
            img.draw_string((6, 18), "x=%.1f y=%.1f v=%.0fmm/s ok=%d" % (
                x_mm, y_mm, spd, 1 if mm_ok else 0), color=(255, 255, 0))
        else:
            img.draw_string((6, 18), "NO CALIB", color=(255, 0, 0))

        proc_ms = time.ticks_diff(time.ticks_ms(), t0)

        # 状态变化单独打印，方便遮挡/重捕测试时对照。
        if valid != last_valid:
            print("[04] valid -> %d  lost=%d  n=%d" % (
                1 if valid else 0, lost, len(cands)))
            last_valid = valid

        fps_frames += 1
        now = time.ticks_ms()
        elapsed = time.ticks_diff(now, fps_start)
        if elapsed >= 1000:
            fps = fps_frames * 1000.0 / elapsed
            fps_start = now
            fps_frames = 0

        frame_index += 1
        if frame_index % C.PRINT_EVERY == 0:
            print("%d,%.1f,%d,%d,%.1f,%.1f,%.1f,%.1f,%.1f,%.0f,%d,%d,%d,%d,%d" % (
                now, fps, int(x_px), int(y_px), x_mm, y_mm,
                vx_mm, vy_mm, spd, core.direction_deg(vx_mm, vy_mm),
                1 if valid else 0, lost, 1 if mm_ok else 0,
                len(cands), proc_ms))


main()
