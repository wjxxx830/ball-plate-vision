#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""第 8 步：相机参数调整（曝光 / 增益 / 白平衡 / 亮度 / 对比度 / 饱和度）。

用法（OpenMV IDE）：
1. 把 openmv/camera_settings.json 放到摄像头根目录（E:\\camera_settings.json）；
2. 打开 OpenMV IDE 的 Tools -> OpenMV Cam Settings Editor ->
   Open OpenMV Cam Settings Config File，调滑块，点 Save；
3. 运行本脚本看实时画面；
4. 调好后在 PC 上运行：
       D:\\anaconda3\\envs\\jidian\\python.exe tools\\apply_camera_settings.py
   把 JSON 里的值写回 openmv/lib/ball_config.py；
5. 再运行 tools\\upload_lib.py 同步到摄像头。

没有 Settings Editor 时：
- 可以直接改 camera_settings.json 里的 value，复制到 E:\\camera_settings.json，
  再运行本脚本；改完 Stop 再 Run 看效果。
- 也可以只改 ball_config.py 里的 EXPOSURE_US / GAIN_DB / WB_GAIN_DB /
  BRIGHTNESS / CONTRAST / SATURATION，03/04 会自动用。

注意：
- 本脚本只负责“看效果”，不会改 ball_config.py；写回由 PC 工具完成。
- 曝光太长会拖影/降帧，增益太高会噪声；白球不要大面积过曝（L=100）。
- 调完参数后要重新跑 02_threshold_probe.py 更新 THRESHOLDS。
"""

import json
import time

import csi

try:
    import ball_config as C
except Exception:
    C = None

# ★ 分辨率挡位：None = 用 ball_config.RESOLUTION；或 "QQVGA" / "QVGA" / "VGA"
PRESET = None
if C is not None:
    C.use_resolution(PRESET)

SETTINGS_PATHS = ("/flash/camera_settings.json", "camera_settings.json")

FRAMESIZES = {
    "QQVGA": csi.QQVGA,
    "QVGA": csi.QVGA,
    "VGA": csi.VGA,
}
PIXFORMATS = {
    "RGB565": csi.RGB565,
    "GRAYSCALE": csi.GRAYSCALE,
}


def cfg(name, default):
    if C is None:
        return default
    return getattr(C, name, default)


def defaults():
    exposure = cfg("EXPOSURE_US", 0)
    if not exposure or exposure <= 0:
        exposure = 10000
    gain = cfg("GAIN_DB", 0.0)
    if not gain or gain <= 0:
        gain = 6.0

    wb = cfg("WB_GAIN_DB", None)
    if wb is None:
        wb_mode = "lock"
        wb_r = wb_g = wb_b = 0.0
    else:
        wb_mode = "manual"
        wb_r, wb_g, wb_b = [float(v) for v in wb]

    return {
        "exposure_mode": "manual",
        "exposure_us": int(exposure),
        "gain_mode": "manual",
        "gain_db": float(gain),
        "wb_mode": wb_mode,
        "wb_r_db": wb_r,
        "wb_g_db": wb_g,
        "wb_b_db": wb_b,
        "brightness": int(cfg("BRIGHTNESS", 0)),
        "contrast": int(cfg("CONTRAST", 0)),
        "saturation": int(cfg("SATURATION", 0)),
        "_source": "defaults",
    }


def _walk(node, out):
    """把 Settings Editor JSON 里所有带 name/value 的控件摊平。"""
    if isinstance(node, dict):
        name = node.get("name")
        if name is not None and "value" in node:
            out[name] = node["value"]
        for key in ("controls", "tabs"):
            children = node.get(key)
            if children:
                for child in children:
                    _walk(child, out)
    elif isinstance(node, list):
        for child in node:
            _walk(child, out)


def load_settings(previous=None):
    """读 JSON；读不到/正在写入时保留上一次的值，避免画面突然跳回默认。"""
    data = None
    source = None
    for path in SETTINGS_PATHS:
        try:
            with open(path) as handle:
                data = json.load(handle)
            source = path
            break
        except Exception:
            data = None

    if data is None:
        if previous is not None:
            return previous
        values = defaults()
        return values

    flat = {}
    _walk(data, flat)
    values = defaults()
    for key in values:
        if key.startswith("_"):
            continue
        if key in flat:
            values[key] = flat[key]
    values["_source"] = source
    return values


def settings_key(values):
    return repr(sorted((k, values[k]) for k in values
                       if not str(k).startswith("_")))


def as_float(value, default=0.0):
    try:
        return float(value)
    except Exception:
        return default


def as_int(value, default=0):
    try:
        return int(float(value))
    except Exception:
        return default


def apply_settings(cam, values):
    """把一组参数应用到 csi.CSI；单项失败不影响其他项。"""
    exposure_mode = str(values.get("exposure_mode", "manual"))
    try:
        if exposure_mode == "manual":
            exposure = as_int(values.get("exposure_us"), 10000)
            if exposure < 100:
                exposure = 100
            cam.auto_exposure(False, exposure_us=exposure)
        else:
            exposure = as_int(cam.exposure_us(), 0)
            if exposure > 0:
                cam.auto_exposure(False, exposure_us=exposure)
    except Exception as e:
        print("[TUNE] exposure skipped:", e)

    gain_mode = str(values.get("gain_mode", "manual"))
    try:
        if gain_mode == "manual":
            gain = as_float(values.get("gain_db"), 6.0)
            if gain < 0.0:
                gain = 0.0
            cam.auto_gain(False, gain_db=gain)
        else:
            cam.auto_gain(False)
    except Exception as e:
        print("[TUNE] gain skipped:", e)

    wb_mode = str(values.get("wb_mode", "lock"))
    try:
        if wb_mode == "manual":
            cam.auto_whitebal(
                False,
                rgb_gain_db=(as_float(values.get("wb_r_db")),
                             as_float(values.get("wb_g_db")),
                             as_float(values.get("wb_b_db"))))
        else:
            cam.auto_whitebal(False)
    except Exception as e:
        print("[TUNE] white balance skipped:", e)
        try:
            cam.auto_whitebal(False)
        except Exception:
            pass

    # 亮度/对比度/饱和度：值为 0 时**不调用**。
    # 实测（H7 Plus 固件 5.0.1）这三个 setter 行为不可预测：同样的
    # cam.brightness(0)/contrast(0)/saturation(0)，在不同曝光/增益状态下
    # 可能毫无影响、也可能把画面变成全黑（mean 0）或全白（mean 96，min 80）。
    # 0 本来就是这几项的默认值，跳过最安全。
    for attr, method in (("brightness", "brightness"),
                         ("contrast", "contrast"),
                         ("saturation", "saturation")):
        value = as_int(values.get(attr), 0)
        if not value:
            continue
        try:
            getattr(cam, method)(value)
        except Exception as e:
            print("[TUNE] %s skipped:" % attr, e)

    try:
        exposure_now = cam.exposure_us()
    except Exception:
        exposure_now = -1
    try:
        gain_now = cam.gain_db()
    except Exception:
        gain_now = -1.0
    try:
        wb_now = cam.rgb_gain_db()
    except Exception:
        wb_now = None
    try:
        bcs_now = (cam.brightness(), cam.contrast(), cam.saturation())
    except Exception:
        bcs_now = None
    print("[TUNE] applied exposure=%sus gain=%.1fdB wb=%s bcs=%s" % (
        exposure_now, gain_now, wb_now, bcs_now))
    return exposure_now, gain_now, wb_now, bcs_now


def _triple(values):
    if isinstance(values, (tuple, list)) and len(values) >= 3:
        return "%.1f/%.1f/%.1f" % (
            as_float(values[0]), as_float(values[1]), as_float(values[2]))
    return "-"


def draw_status(img, values, actual, fps, source):
    exposure_now, gain_now, wb_now, bcs_now = actual
    exposure_mode = "M" if str(values.get("exposure_mode")) == "manual" else "L"
    gain_mode = "M" if str(values.get("gain_mode")) == "manual" else "L"
    wb_mode = "M" if str(values.get("wb_mode")) == "manual" else "L"

    img.draw_string(
        (6, 6),
        "e%dus(%s) g%.1fdB(%s) wb(%s)" % (
            as_int(exposure_now, -1), exposure_mode,
            as_float(gain_now, -1.0), gain_mode, wb_mode),
        color=(255, 255, 255))
    img.draw_string(
        (6, 20),
        "wb %s  BCS %s" % (_triple(wb_now), _triple(bcs_now)),
        color=(0, 255, 255))
    img.draw_string(
        (6, 34),
        "fps %.1f  %s" % (fps, str(source).split("/")[-1]),
        color=(0, 255, 0))


def report_exposure(cam):
    """应用参数后立刻测一次画面亮度，过曝/全黑当场提示（省得对着白屏猜）。"""
    try:
        img = cam.snapshot()
        s = img.get_statistics()
        mean, lmin, lmax = s.l_mean, s.l_min, s.l_max
    except Exception as e:
        print("[TUNE] brightness check failed:", e)
        return
    print("[TUNE] image l_mean=%d l_min=%d l_max=%d" % (mean, lmin, lmax))
    if lmin > 70:
        print("[TUNE] !! 几乎全白（l_min>70）：曝光/增益太大，或 bcs 被误用")
        print("[TUNE]    先调小 exposure_us 或 gain_db，再 Stop/Run")
    elif lmax < 20:
        print("[TUNE] !! 几乎全黑（l_max<20）：曝光/增益太小")
    else:
        print("[TUNE] 曝光看起来正常（台面暗、球亮）")


def main():
    cam = csi.CSI()
    cam.reset()
    pixformat = str(cfg("PIXFORMAT", "RGB565")).upper()
    framesize = str(cfg("FRAMESIZE", "QVGA")).upper()
    cam.pixformat(PIXFORMATS.get(pixformat, csi.RGB565))
    cam.framesize(FRAMESIZES.get(framesize, csi.QVGA))
    cam.snapshot(time=int(cfg("SETTLE_MS", 2000)))

    values = load_settings()
    print("[TUNE] settings source:", values.get("_source"))
    if values.get("_source") == "defaults":
        print("[TUNE] camera_settings.json not found; using defaults")
    print("[TUNE] starting values:", values)
    actual = apply_settings(cam, values)
    report_exposure(cam)
    last_key = settings_key(values)

    fps = 0.0
    fps_start = time.ticks_ms()
    fps_frames = 0
    frame = 0

    try:
        while True:
            img = cam.snapshot()
            frame += 1

            # 每 15 帧左右看一次 JSON；Settings Editor 保存后无需重启脚本。
            if frame % 15 == 0:
                new_values = load_settings(previous=values)
                new_key = settings_key(new_values)
                if new_key != last_key:
                    values = new_values
                    last_key = new_key
                    print("[TUNE] reloaded:", values.get("_source"))
                    actual = apply_settings(cam, values)

            fps_frames += 1
            now = time.ticks_ms()
            elapsed = time.ticks_diff(now, fps_start)
            if elapsed >= 1000:
                fps = fps_frames * 1000.0 / elapsed
                fps_start = now
                fps_frames = 0

            draw_status(img, values, actual, fps, values.get("_source"))
    except KeyboardInterrupt:
        print("[TUNE] stopped")
        print("[TUNE] current settings:", values)


if __name__ == "__main__":
    main()
