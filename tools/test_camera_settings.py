#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""apply_camera_settings.py 的离线测试（不需要摄像头）。

运行：
    python tools/test_camera_settings.py
"""

import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import apply_camera_settings as a  # noqa: E402

BASE_CONFIG = """# test config
LOCK_GAIN = True
LOCK_WHITEBAL = True
LOCK_EXPOSURE = True
EXPOSURE_US = 0
GAIN_DB = 0.0

# ---------------- 识别 ----------------
THRESHOLDS = [(50, 100, -19, 4, -20, 10)]
"""


def test_parse_nested_settings():
    data = {
        "controls": [
            {"type": "tabs", "tabs": [
                {"title": "Exposure", "controls": [
                    {"type": "slider", "name": "exposure_us", "value": 12345},
                    {"type": "slider", "name": "gain_db", "value": 7.5},
                ]},
                {"title": "WB", "controls": [
                    {"type": "combobox", "name": "wb_mode", "value": "manual"},
                    {"type": "slider", "name": "wb_r_db", "value": 1.25},
                ]},
            ]}
        ]
    }
    values = a.parse_settings(data)
    assert values["exposure_us"] == 12345
    assert values["gain_db"] == 7.5
    assert values["wb_mode"] == "manual"
    assert values["wb_r_db"] == 1.25


def test_build_fields_manual_and_lock():
    values = dict(a.DEFAULTS)
    values.update({
        "exposure_mode": "manual", "exposure_us": 8333,
        "gain_mode": "manual", "gain_db": 8.25,
        "wb_mode": "manual", "wb_r_db": 1.5, "wb_g_db": 0.0, "wb_b_db": -0.75,
        "brightness": -1, "contrast": 2, "saturation": 1,
    })
    fields = dict(a.build_fields(values))
    assert fields["EXPOSURE_US"] == "8333"
    assert fields["GAIN_DB"] == "8.2500"
    assert fields["WB_GAIN_DB"] == "(1.5000, 0.0000, -0.7500)"
    assert fields["BRIGHTNESS"] == "-1"

    values.update({"exposure_mode": "lock", "gain_mode": "lock", "wb_mode": "lock"})
    fields = dict(a.build_fields(values))
    assert fields["EXPOSURE_US"] == "0"
    assert fields["GAIN_DB"] == "0.0000"
    assert fields["WB_GAIN_DB"] == "None"


def test_update_text_inserts_and_replaces():
    values = dict(a.DEFAULTS)
    values.update({"exposure_us": 9000, "gain_db": 4.0})
    text = a.update_text(BASE_CONFIG, a.build_fields(values))
    assert "EXPOSURE_US = 9000" in text
    assert "GAIN_DB = 4.0000" in text
    assert "WB_GAIN_DB = None" in text
    assert "BRIGHTNESS = 0" in text
    assert text.count("WB_GAIN_DB") == 1
    compile(text, "ball_config.py", "exec")

    text2 = a.update_text(text, a.build_fields(values))
    assert text2.count("WB_GAIN_DB") == 1
    assert text2.count("EXPOSURE_US") == 1


def main():
    tests = [test_parse_nested_settings, test_build_fields_manual_and_lock,
             test_update_text_inserts_and_replaces]
    failed = 0
    for test in tests:
        try:
            test()
            print("PASS  %s" % test.__name__)
        except AssertionError as err:
            failed += 1
            print("FAIL  %s  %s" % (test.__name__, err))
        except Exception as err:  # noqa: BLE001
            failed += 1
            print("ERROR %s  %r" % (test.__name__, err))
    print("-" * 48)
    print("%d/%d passed" % (len(tests) - failed, len(tests)))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
