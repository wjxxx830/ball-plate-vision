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


@test
def test_resolution_presets_preserve_mm():
    """切分辨率挡位后：同一物理点仍映射到同一 mm，且像素按比例缩放。"""
    C.use_resolution("QVGA")
    base_k = C.CAMERA_MATRIX[0][0]
    base_px = ct.platform_to_pixel(50.0, -30.0)
    try:
        for name, (w, h) in (("QQVGA", (160, 120)), ("QVGA", (320, 240)),
                             ("VGA", (640, 480))):
            C.use_resolution(name)
            assert C.FRAMESIZE == name
            sx, sy = w / 320.0, h / 240.0
            assert abs(C.CAMERA_MATRIX[0][0] - base_k * sx) < 1e-6
            assert abs(C.CAMERA_MATRIX[0][2] - 162.61825659 * sx) < 1e-6
            assert abs(C.CAMERA_MATRIX[1][2] - 125.71699116 * sy) < 1e-6
            px = ct.platform_to_pixel(50.0, -30.0)
            assert abs(px[0] - base_px[0] * sx) < 1e-4, (name, px, base_px)
            assert abs(px[1] - base_px[1] * sy) < 1e-4, (name, px, base_px)
            x, y, ok = ct.pixel_to_platform(px[0], px[1])
            assert ok and abs(x - 50.0) < 1e-3 and abs(y + 30.0) < 1e-3, (name, x, y)
    finally:
        C.use_resolution("QVGA")


@test
def test_resolution_preset_gates_and_idempotent():
    """像素门槛按面积/长度缩放；反复调用不漂移；未知挡位报错。"""
    try:
        C.use_resolution("QQVGA")
        q_min, q_max, q_small = C.MIN_PIXELS, C.MAX_PIXELS, C.SMALL_BLOB_PIXELS
        q_jump, q_merge, q_box = C.MAX_JUMP_PX, C.MERGE_MARGIN, C.SAMPLE_BOX
        assert q_min == 15 and q_max == 500 and q_small == 38, (q_min, q_max, q_small)
        assert q_jump == 30 and q_merge == 4 and q_box == 4, (q_jump, q_merge, q_box)
        assert C.PLATE_PIXELS == (20, 4, 123, 116), C.PLATE_PIXELS

        # 再切一次同一挡位不能越缩越小（始终从 QVGA 基准换算）
        C.use_resolution("QQVGA")
        assert C.MIN_PIXELS == q_min and C.MAX_JUMP_PX == q_jump

        C.use_resolution("VGA")
        assert C.MIN_PIXELS == 240 and C.MAX_PIXELS == 8000 and C.SAMPLE_BOX == 16
        assert C.MAX_JUMP_PX == 120 and C.MERGE_MARGIN == 16
        assert C.PLATE_PIXELS == (80, 16, 492, 464), C.PLATE_PIXELS

        C.use_resolution("QVGA")
        assert C.MIN_PIXELS == 60 and C.MAX_PIXELS == 2000 and C.SAMPLE_BOX == 8
        assert C.PLATE_PIXELS == (40, 8, 246, 232), C.PLATE_PIXELS

        try:
            C.use_resolution("SVGA")
            raise AssertionError("未知挡位应报 ValueError")
        except ValueError:
            pass
    finally:
        C.use_resolution("QVGA")


@test
def test_resolution_base_calib_not_scaled():
    """BASE_* 始终是 QVGA 标定值，切挡位不影响它。"""
    C.use_resolution("QQVGA")
    try:
        assert abs(C.BASE_CAMERA_MATRIX[0][0] - 292.83399477) < 1e-6
        assert abs(C.BASE_HOMOGRAPHY[0][0] - 0.62589851) < 1e-6
    finally:
        C.use_resolution("QVGA")


def _in_spans(spans, x, y):
    for (yy, xl, xr) in spans:
        if yy == y and xl <= x <= xr:
            return True
    return False


@test
def test_polygon_spans_match_quad():
    """掩膜用的扫描线：面积≈四边形面积，中心在内，外接矩形角在外。"""
    C.use_resolution("QVGA")
    try:
        # (1) 面积校验：用小一点的 ±60mm，四边形完全落在画面内
        m = 60.0
        pts = [ct.platform_to_pixel(x, y) for (x, y) in
               ((-m, -m), (m, -m), (m, m), (-m, m))]
        spans = ct.polygon_spans(pts, 240)
        assert len(spans) > 50, len(spans)
        area = sum(xr - xl + 1 for (_, xl, xr) in spans)
        n = len(pts)
        shoelace = abs(sum(pts[i][0] * pts[(i + 1) % n][1]
                           - pts[(i + 1) % n][0] * pts[i][1]
                           for i in range(n))) / 2.0
        assert abs(area - shoelace) < shoelace * 0.02, (area, shoelace)

        # (2) ±85mm（实际掩膜）：中心在内，外接矩形角在外
        m = 85.0
        pts = [ct.platform_to_pixel(x, y) for (x, y) in
               ((-m, -m), (m, -m), (m, m), (-m, m))]
        spans = ct.polygon_spans(pts, 240)

        # 平台中心在内
        cx, cy = ct.platform_to_pixel(0.0, 0.0)
        assert _in_spans(spans, int(round(cx)), int(round(cy)))

        # 外接矩形左上角（板子之外）不在内
        xs = [p[0] for p in pts]
        ys = [p[1] for p in pts]
        corner = (int(min(xs)) + 2, int(min(ys)) + 2)
        assert not _in_spans(spans, corner[0], corner[1]), corner

        # 平台左上角 (-85,-85) 在其内
        c0 = ct.platform_to_pixel(-m, -m)
        assert _in_spans(spans, int(round(c0[0])) + 1, int(round(c0[1])) + 1)
    finally:
        C.use_resolution("QVGA")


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
