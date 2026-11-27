#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""把 08_camera_tune.py 调好的相机参数写回 openmv/lib/ball_config.py。

数据来源（二选一）：
- 默认从摄像头读 /flash/camera_settings.json（IDE Settings Editor 保存到摄像头）；
- 或 --source file 读电脑上的 openmv/camera_settings.json。

写回的字段：
    EXPOSURE_US, GAIN_DB, WB_GAIN_DB, BRIGHTNESS, CONTRAST, SATURATION

用法（工程根目录）：
    D:\\anaconda3\\envs\\jidian\\python.exe tools\\apply_camera_settings.py
    ... --source file
    ... --no-write

写完后再运行：
    D:\\anaconda3\\envs\\jidian\\python.exe tools\\upload_lib.py
"""

import argparse
import json
import os
import re
import shutil
import sys
import time

from _calib_common import CONFIG_PATH, PROJECT_ROOT
from host_capture import find_port

DEFAULT_FILE = os.path.join(PROJECT_ROOT, "openmv", "camera_settings.json")
CAMERA_PATH = "/flash/camera_settings.json"

DEFAULTS = {
    "exposure_mode": "manual",
    "exposure_us": 10000,
    "gain_mode": "manual",
    "gain_db": 6.0,
    "wb_mode": "lock",
    "wb_r_db": 0.0,
    "wb_g_db": 0.0,
    "wb_b_db": 0.0,
    "brightness": 0,
    "contrast": 0,
    "saturation": 0,
}


def walk(node, out):
    if isinstance(node, dict):
        name = node.get("name")
        if name is not None and "value" in node:
            out[name] = node["value"]
        for key in ("controls", "tabs"):
            children = node.get(key)
            if children:
                for child in children:
                    walk(child, out)
    elif isinstance(node, list):
        for child in node:
            walk(child, out)


def parse_settings(data):
    flat = {}
    walk(data, flat)
    values = dict(DEFAULTS)
    for key in values:
        if key in flat:
            values[key] = flat[key]
    return values


def load_file(path):
    with open(path, "r", encoding="utf-8") as handle:
        return parse_settings(json.load(handle))


def load_from_camera(port=None):
    from openmv import Camera

    port = port or find_port()
    if not port:
        raise RuntimeError("没有找到 OpenMV 串口；IDE 是否还连着？")

    script = (
        "print('TUNE_JSON_BEGIN')\n"
        "try:\n"
        "    f = open('%s')\n"
        "    print(f.read())\n"
        "    f.close()\n"
        "except Exception as e:\n"
        "    print('TUNE_JSON_ERROR:', e)\n"
        "print('TUNE_JSON_END')\n"
    ) % CAMERA_PATH

    with Camera(port) as cam:
        cam.stop()
        cam.exec(script)
        text = ""
        deadline = time.time() + 6.0
        while time.time() < deadline:
            chunk = cam.read_stdout()
            if chunk:
                text += chunk
                if "TUNE_JSON_END" in text:
                    break
            time.sleep(0.05)

    if "TUNE_JSON_ERROR:" in text:
        line = text.split("TUNE_JSON_ERROR:", 1)[1].splitlines()[0].strip()
        raise RuntimeError("摄像头读 %s 失败：%s" % (CAMERA_PATH, line))
    start = text.find("TUNE_JSON_BEGIN")
    end = text.find("TUNE_JSON_END", start + 1)
    if start < 0 or end < 0:
        raise RuntimeError("摄像头没有返回 JSON；检查文件是否存在。输出：\n" + text)
    body = text[start + len("TUNE_JSON_BEGIN"):end].strip()
    return parse_settings(json.loads(body))


def as_float(value, default=0.0):
    try:
        return float(value)
    except Exception:
        return default


def as_int(value, default=0):
    try:
        return int(round(float(value)))
    except Exception:
        return default


def py_literal(value):
    if value is None:
        return "None"
    if isinstance(value, (list, tuple)):
        return "(" + ", ".join("%.4f" % float(v) for v in value) + ")"
    if isinstance(value, bool):
        return "True" if value else "False"
    if isinstance(value, float):
        return "%.4f" % value
    return repr(value)


def build_fields(values):
    exposure_mode = str(values.get("exposure_mode", "manual"))
    exposure = as_int(values.get("exposure_us"), 10000) if exposure_mode == "manual" else 0
    if exposure < 0:
        exposure = 0

    gain_mode = str(values.get("gain_mode", "manual"))
    gain = as_float(values.get("gain_db"), 6.0) if gain_mode == "manual" else 0.0
    if gain < 0.0:
        gain = 0.0

    wb_mode = str(values.get("wb_mode", "lock"))
    if wb_mode == "manual":
        wb = (as_float(values.get("wb_r_db")),
              as_float(values.get("wb_g_db")),
              as_float(values.get("wb_b_db")))
    else:
        wb = None

    return [
        ("EXPOSURE_US", str(exposure)),
        ("GAIN_DB", "%.4f" % gain),
        ("WB_GAIN_DB", py_literal(wb)),
        ("BRIGHTNESS", str(as_int(values.get("brightness"), 0))),
        ("CONTRAST", str(as_int(values.get("contrast"), 0))),
        ("SATURATION", str(as_int(values.get("saturation"), 0))),
    ]


def update_text(text, fields):
    missing = []
    for name, value in fields:
        pattern = re.compile(r"(?m)^%s\s*=.*$" % re.escape(name))
        line = "%s = %s  # tuned by 08_camera_tune.py" % (name, value)
        if pattern.search(text):
            text = pattern.sub(line, text, count=1)
        else:
            missing.append((name, value))

    if missing:
        anchor = re.search(r"(?m)^GAIN_DB\s*=.*$", text)
        if not anchor:
            anchor = re.search(r"(?m)^LOCK_EXPOSURE\s*=.*$", text)
        if not anchor:
            anchor = re.search(r"(?m)^#\s*-+\s*识别", text)
        if not anchor:
            raise RuntimeError("ball_config.py 里找不到插入位置（GAIN_DB / LOCK_EXPOSURE）")
        insertion = "\n" + "\n".join("%s = %s" % item for item in missing)
        text = text[:anchor.end()] + insertion + text[anchor.end():]
    return text


def main():
    parser = argparse.ArgumentParser(description="把相机调参 JSON 写回 ball_config.py")
    parser.add_argument("--source", choices=("camera", "file"), default="camera",
                        help="camera=从摄像头 /flash 读（默认）；file=读电脑 JSON")
    parser.add_argument("--file", default=DEFAULT_FILE,
                        help="--source file 时的 JSON 路径")
    parser.add_argument("--port", default=None, help="OpenMV 串口，默认自动查找")
    parser.add_argument("--config", default=CONFIG_PATH,
                        help="要改写的 ball_config.py（默认 openmv/lib）")
    parser.add_argument("--no-write", action="store_true",
                        help="只打印，不修改 ball_config.py")
    args = parser.parse_args()

    try:
        if args.source == "camera":
            values = load_from_camera(args.port)
            source = "camera " + CAMERA_PATH
        else:
            values = load_file(args.file)
            source = args.file
    except Exception as err:
        print("读取调参结果失败：", err)
        print("如果 Settings Editor 保存在电脑上，改用：")
        print("  ... tools\\apply_camera_settings.py --source file")
        print("或把 openmv/camera_settings.json 复制到 E:\\camera_settings.json。")
        return 1

    fields = build_fields(values)
    print("source :", source)
    for name, value in fields:
        print("  %-12s = %s" % (name, value))

    if args.no_write:
        print("--no-write：未修改", args.config)
        return 0

    try:
        with open(args.config, "r", encoding="utf-8") as handle:
            old_text = handle.read()
    except OSError as err:
        print("读不了", args.config, err)
        return 1

    try:
        new_text = update_text(old_text, fields)
        compile(new_text, args.config, "exec")
    except Exception as err:
        print("生成新配置失败：", err)
        return 1

    if new_text == old_text:
        print("配置没有变化，不需要写入。")
        return 0

    try:
        shutil.copyfile(args.config, args.config + ".bak")
        with open(args.config, "w", encoding="utf-8") as handle:
            handle.write(new_text)
    except OSError as err:
        print("写入失败：", err)
        return 1

    print("已写入", args.config, "（备份", args.config + ".bak）")
    print("\n下一步：")
    print("  D:\\anaconda3\\envs\\jidian\\python.exe tools\\upload_lib.py")
    print("  然后重新跑 02_threshold_probe.py 更新 THRESHOLDS。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
