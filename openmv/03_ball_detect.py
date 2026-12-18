# -*- coding: utf-8 -*-
"""第 3 步：单球检测与质心（依赖 lib）。

上机前：
1. 把 openmv/lib 整个文件夹复制到 OpenMV 的 U 盘根目录
   （无 SD 卡 -> /flash/lib；有 SD 卡 -> /sdcard/lib），
   弹出 U 盘后再复位/运行；
2. 把 02 采样得到的 THRESHOLDS 填进 openmv/lib/ball_config.py；
3. 想看到 mm 坐标，先完成 06/07 + tools 的两个标定，把矩阵写进
   ball_config.py 的 CALIB 段；没标定时 mm 列输出 0、mm_ok=0。

运行后：
- 画面中检测到的球用绿色框和绿色十字标出；
- 串口每 PRINT_EVERY 帧打印一行 CSV：
  t_ms,fps,u,v,x_mm,y_mm,vx,vy,spd,dir,mm_ok,w,h,pixels,round,density,proc_ms

- vx/vy 是平台速度分量（mm/s），spd 是速度大小（mm/s），dir 是方向（度，
  +x 方向为 0°，+y 向前为 +90°）；
- 03 没有跟踪器，速度是"检测到就更新、没检到就衰减"，用于核对速度量级；
  需要门限跟踪的稳定速度请用 04/05。

验收：
- 球动框动，球离开画面时不乱框；
- 有效帧率 >= 15 fps；
- 同一位置重复 10 次，u/v 极差 <= 3 px；
- 标定后九点位置 mm 误差记录在 docs/test_record.md。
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
    speed_est = core.SpeedEstimator(C)
    calib_ready = ct.is_ready()
    print("[03] ball detect: %s" % v.camera_info(cam))
    print("[03] calibration:", "READY" if calib_ready else "NOT READY (mm=0)")
    print("t_ms,fps,u,v,x_mm,y_mm,vx,vy,spd,dir,mm_ok,w,h,pixels,round,density,proc_ms")

    fps = 0.0
    fps_start = time.ticks_ms()
    fps_frames = 0
    frame_index = 0
    last_time = time.ticks_ms()

    while True:
        now = time.ticks_ms()
        dt_ms = time.ticks_diff(now, last_time)
        last_time = now

        img = cam.snapshot()
        t0 = time.ticks_ms()

        cands = v.find_candidates(img)
        best = core.pick_largest(cands)

        x_mm = 0.0
        y_mm = 0.0
        mm_ok = False

        if best is not None:
            img.draw_rectangle(best.rect, color=(0, 255, 0), thickness=2)
            img.draw_cross((best.cx, best.cy), color=(0, 255, 0), size=8, thickness=2)
            if calib_ready:
                x_mm, y_mm, mm_ok = ct.pixel_to_platform(best.cx, best.cy)
            status1 = "u=%d v=%d px=%d" % (best.cx, best.cy, best.pixels)
        else:
            status1 = "NO BALL"

        # 速度：只有"这一帧真的检测到球且落在平台内"才更新
        measured = bool(best is not None and mm_ok)
        vx_mm, vy_mm = speed_est.update(x_mm, y_mm, dt_ms, measured)
        spd = core.speed_of(vx_mm, vy_mm)
        if not measured:
            vx_mm, vy_mm, spd = 0.0, 0.0, 0.0

        if best is not None and calib_ready:
            status2 = "x=%.1f y=%.1f v=%.0f dir=%.0f" % (
                x_mm, y_mm, spd, core.direction_deg(vx_mm, vy_mm))
        elif best is not None:
            status2 = "NO CALIB"
        else:
            status2 = ""

        # 画面中心参考十字：用来检查平台中心是否在画面中心。
        img.draw_cross((cam.width() // 2, cam.height() // 2),
                       color=(255, 0, 0), size=5, thickness=1)
        img.draw_string((6, 6), "%s fps=%.1f" % (status1, fps),
                        color=(255, 255, 255))
        img.draw_string((6, 18), status2, color=(255, 255, 0))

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
            if best is not None:
                print("%d,%.1f,%d,%d,%.1f,%.1f,%.1f,%.1f,%.1f,%.0f,%d,%d,%d,%d,%.2f,%.2f,%d" % (
                    now, fps, best.cx, best.cy, x_mm, y_mm,
                    vx_mm, vy_mm, spd, core.direction_deg(vx_mm, vy_mm),
                    1 if mm_ok else 0,
                    best.w, best.h, best.pixels, best.roundness,
                    best.density, proc_ms))
            else:
                print("%d,%.1f,-1,-1,0,0,0,0,0,0,0,0,0,0,0,0,%d" % (now, fps, proc_ms))


main()
