# -*- coding: utf-8 -*-
"""最终集成循环：识别 -> 跟踪 -> 去畸变+单应 -> mm -> UART。

`05_uart_output.py` 和部署到摄像头根目录的 `main.py` 都只是调用
`run(send_uart=True)`，避免两套逻辑。

未标定（HOMOGRAPHY=None）时仍然可以跑，用于联调链路：帧照发，
但 valid 恒为 0，ESP32 应保持/回中；标定后自动输出 mm。
"""

import time

import ball_config as C
import ball_core as core
import ball_vision as v
import coord_transform as ct
import uart_link


_led = None
_led_ready = False
_hb_on = False


def _heartbeat(frame_index):
    """每 20 帧翻转一次板载蓝灯：脱机运行时不接 IDE 也能看出脚本还活着。"""
    global _led, _led_ready, _hb_on
    if not bool(getattr(C, "HEARTBEAT_LED", True)):
        return
    if frame_index % 20:
        return
    if not _led_ready:
        _led_ready = True
        try:
            from machine import LED
            _led = LED("LED_BLUE")
        except Exception:
            _led = None
    if _led is None:
        return
    try:
        _hb_on = not _hb_on
        if _hb_on:
            _led.on()
        else:
            _led.off()
    except Exception:
        pass


def run(send_uart=True):
    cam = v.init_camera()
    tracker = core.Tracker(C)
    speed_est = core.SpeedEstimator(C)
    calib_ready = ct.is_ready()

    print("[APP] %s" % v.camera_info(cam))
    if calib_ready:
        print("[APP] calibration: READY")
    else:
        print("[APP] calibration: NOT READY (HOMOGRAPHY is None)")
        print("[APP] run tools/calibrate_* to fill ball_config.py first")

    link = None
    if send_uart:
        try:
            link = uart_link.Link()
            print("[APP] UART%d @ %d 8N1  P4=TX P5=RX" % (C.UART_ID, C.UART_BAUD))
        except Exception as err:
            print("[APP] UART init failed:", err)

    print("t_ms,fps,u,v,x_mm,y_mm,vx,vy,spd,dir,valid,lost,meas,proc_ms")

    fps = 0.0
    fps_start = time.ticks_ms()
    fps_frames = 0
    frame_index = 0
    last_loop = time.ticks_ms()
    last_valid = None

    while True:
        now = time.ticks_ms()
        dt_ms = time.ticks_diff(now, last_loop)
        last_loop = now

        img = cam.snapshot()
        ts_capture = time.ticks_ms()
        t0 = time.ticks_ms()

        # 已锁定后放宽形状门槛（治高速运动模糊导致的形状误拒）
        cands = v.find_candidates(img, loose=(tracker.last_x is not None))
        for blob in cands:
            v.draw_candidate(img, blob)

        x_px, y_px, track_valid, lost = tracker.update(cands, dt_ms)

        x_mm = 0.0
        y_mm = 0.0
        mm_valid = False
        if calib_ready:
            x_mm, y_mm, mm_valid = ct.pixel_to_platform(x_px, y_px)

        valid = bool(track_valid and mm_valid)

        # 速度只在"本帧是真实测量且在平台范围内"时更新；外推/丢帧/出界只做衰减。
        measured = bool(track_valid and mm_valid and lost == 0)
        vx_mm, vy_mm = speed_est.update(x_mm, y_mm, dt_ms, measured)
        if valid:
            vx_out, vy_out = vx_mm, vy_mm
        else:
            # 数据不可用时不要把残留速度当成有效值发出去
            vx_out, vy_out = 0.0, 0.0
        spd = core.speed_of(vx_out, vy_out)

        if tracker.last_x is not None:
            v.draw_target(img, x_px, y_px, track_valid, lost)

        if calib_ready:
            v.draw_status(img, "x=%.1f y=%.1f v=%.0f  ok=%d l=%d" % (
                x_mm, y_mm, spd, 1 if valid else 0, lost))
        else:
            v.draw_status(img, "NO CALIB  ok=0 l=%d" % lost)

        proc_ms = time.ticks_diff(time.ticks_ms(), t0)
        now = time.ticks_ms()

        if link is not None:
            age_ms = time.ticks_diff(now, ts_capture)
            try:
                link.send(x_mm, y_mm, vx_out, vy_out, valid, fps, age_ms, ts_capture)
            except Exception as err:
                print("[APP] UART send failed:", err)
                link = None

        if valid != last_valid:
            print("[APP] valid -> %d  lost=%d  n=%d" % (
                1 if valid else 0, lost, len(cands)))
            last_valid = valid

        fps_frames += 1
        elapsed = time.ticks_diff(time.ticks_ms(), fps_start)
        if elapsed >= 1000:
            fps = fps_frames * 1000.0 / elapsed
            fps_start = time.ticks_ms()
            fps_frames = 0

        frame_index += 1
        _heartbeat(frame_index)
        if frame_index % C.PRINT_EVERY == 0:
            print("%d,%.1f,%d,%d,%.1f,%.1f,%.1f,%.1f,%.1f,%.0f,%d,%d,%d,%d" % (
                now, fps, int(x_px), int(y_px), x_mm, y_mm,
                vx_out, vy_out, spd, core.direction_deg(vx_out, vy_out),
                1 if valid else 0, lost, len(cands), proc_ms))
