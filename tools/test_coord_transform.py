# -*- coding: utf-8 -*-
"""coord_transform / protocol 的离线单测（PC，不需要摄像头）。

运行：
    python tools/test_coord_transform.py

有 OpenCV 时（例如 D:\\anaconda3\\python.exe）会额外和
cv2.undistortPoints 对比去畸变结果。
"""

import math
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
LIB = os.path.join(HERE, "..", "openmv", "lib")
sys.path.insert(0, LIB)

import ball_config as C  # noqa: E402
import coord_transform as ct  # noqa: E402
import protocol  # noqa: E402


TESTS = []


def test(fn):
    TESTS.append(fn)
    return fn


@test
def test_protocol_roundtrip():
    line = protocol.format_frame(42, 12.3, -45.6, 25.5, -13.2, True, 30.2, 12, 123456)
    assert line.startswith("$BPV,3,M,42,"), line
    parsed = protocol.parse_frame(line)
    assert parsed is not None
    assert parsed["seq"] == 42
    assert abs(parsed["x_mm"] - 12.3) < 1e-6
    assert abs(parsed["y_mm"] + 45.6) < 1e-6
    assert abs(parsed["vx_mm_s"] - 25.5) < 1e-6
    assert abs(parsed["vy_mm_s"] + 13.2) < 1e-6
    assert parsed["valid"] is True
    assert parsed["age_ms"] == 12
    assert parsed["ts_ms"] == 123456
    # 帧字段数固定 12 个，ESP32 端按逗号 split 后应正好 12 段
    body = line[1:line.rfind("*")]
    assert len(body.split(",")) == 12, body


@test
def test_protocol_rejects_bad_checksum():
    line = protocol.format_frame(1, 0.0, 0.0, 0.0, 0.0, False, 20.0, 1, 2)
    bad = line[:-3] + "00\n"
    assert protocol.parse_frame(bad) is None


@test
def test_protocol_rejects_old_v2_frame():
    # v2（只有坐标）应当被拒，避免 ESP32 端把旧格式当成新格式解析
    body = "BPV,2,M,42,12.3,-45.6,1,30.0,12,123456"
    line = "$" + body + "*%02X\n" % protocol.checksum(body)
    assert protocol.parse_frame(line) is None


@test
def test_zero_distortion_identity():
    C.CAMERA_MATRIX = [[300.0, 0.0, 160.0], [0.0, 300.0, 120.0], [0.0, 0.0, 1.0]]
    C.DIST_COEFFS = [0.0, 0.0, 0.0, 0.0, 0.0]
    u, v = ct.undistort_point(80.0, 60.0)
    assert abs(u - 80.0) < 1e-9 and abs(v - 60.0) < 1e-9


@test
def test_homography_maps_center():
    C.CAMERA_MATRIX = [[300.0, 0.0, 160.0], [0.0, 300.0, 120.0], [0.0, 0.0, 1.0]]
    C.DIST_COEFFS = [0.0, 0.0, 0.0, 0.0, 0.0]
    C.HOMOGRAPHY = [[0.5, 0.0, -80.0],
                    [0.0, 0.5, -60.0],
                    [0.0, 0.0, 1.0]]
    C.PLATFORM_X_MIN, C.PLATFORM_X_MAX = -100.0, 100.0
    C.PLATFORM_Y_MIN, C.PLATFORM_Y_MAX = -100.0, 100.0
    x, y, ok = ct.pixel_to_platform(160.0, 120.0)
    assert ok and abs(x) < 1e-9 and abs(y) < 1e-9
    x, y, ok = ct.pixel_to_platform(320.0, 240.0)
    assert ok and abs(x - 80.0) < 1e-9 and abs(y - 60.0) < 1e-9


@test
def test_out_of_platform_invalid():
    C.HOMOGRAPHY = [[0.5, 0.0, -80.0],
                    [0.0, 0.5, -60.0],
                    [0.0, 0.0, 1.0]]
    C.PLATFORM_X_MIN, C.PLATFORM_X_MAX = -50.0, 50.0
    C.PLATFORM_Y_MIN, C.PLATFORM_Y_MAX = -50.0, 50.0
    x, y, ok = ct.pixel_to_platform(319.0, 239.0)
    assert not ok


@test
def test_not_calibrated_invalid():
    C.HOMOGRAPHY = None
    x, y, ok = ct.pixel_to_platform(100.0, 100.0)
    assert (x, y, ok) == (0.0, 0.0, False)


@test
def test_distortion_matches_opencv():
    try:
        import cv2
        import numpy as np
    except ImportError:
        print("SKIP  test_distortion_matches_opencv（没有 OpenCV）")
        return

    K = np.array([[300.0, 0.0, 160.0],
                  [0.0, 300.0, 120.0],
                  [0.0, 0.0, 1.0]])
    dist = np.array([-0.12, 0.05, 0.001, -0.002, 0.0])
    C.CAMERA_MATRIX = K.tolist()
    C.DIST_COEFFS = dist.tolist()

    points = np.array([[10.0, 10.0], [160.0, 120.0], [300.0, 220.0],
                       [310.0, 30.0], [40.0, 210.0]], dtype=np.float64)
    ref = cv2.undistortPoints(points.reshape(-1, 1, 2), K, dist,
                              P=K).reshape(-1, 2)
    ours = np.array([ct.undistort_point(u, v) for u, v in points])
    err = np.abs(ours - ref).max()
    assert err < 0.05, "undistort diff %.6f px" % err


def main():
    failed = 0
    for fn in TESTS:
        try:
            fn()
            print("PASS  %s" % fn.__name__)
        except AssertionError as err:
            failed += 1
            print("FAIL  %s  %s" % (fn.__name__, err))
        except Exception as err:  # noqa: BLE001
            failed += 1
            print("ERROR %s  %r" % (fn.__name__, err))
    print("-" * 48)
    print("%d/%d passed" % (len(TESTS) - failed, len(TESTS)))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
