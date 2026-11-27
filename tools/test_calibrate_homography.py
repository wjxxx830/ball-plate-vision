# -*- coding: utf-8 -*-
"""单应矩阵求解器的离线单测（synthetic，不需要摄像头/标定图）。

运行：
    python tools/test_calibrate_homography.py

验证：
- 已知 H 生成“像素->mm”点对，求解后残差 < 0.5 mm；
- 先加畸变再去畸变，仍能恢复 H；
- 共线点会报错。
"""

import os
import sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
LIB = os.path.join(HERE, "..", "openmv", "lib")
sys.path.insert(0, LIB)

import calibrate_homography as ch  # noqa: E402


K = [[300.0, 0.0, 160.0], [0.0, 300.0, 120.0], [0.0, 0.0, 1.0]]
DIST = [-0.10, 0.03, 0.001, -0.001, 0.0]

# 一个可逆的“像素 -> mm”真值矩阵
H_TRUE = np.array([[0.5, 0.0, -80.0],
                   [0.0, 0.5, -60.0],
                   [0.0, 0.0, 1.0]])


def distort_points(points, camera_matrix, dist_coeffs):
    K_ = np.asarray(camera_matrix, dtype=np.float64)
    k1, k2, p1, p2, k3 = [float(v) for v in dist_coeffs]
    fx, fy, cx, cy = K_[0, 0], K_[1, 1], K_[0, 2], K_[1, 2]
    x = (points[:, 0] - cx) / fx
    y = (points[:, 1] - cy) / fy
    r2 = x * x + y * y
    radial = 1.0 + k1 * r2 + k2 * r2 * r2 + k3 * r2 * r2 * r2
    xd = x * radial + 2.0 * p1 * x * y + p2 * (r2 + 2.0 * x * x)
    yd = y * radial + p1 * (r2 + 2.0 * y * y) + 2.0 * p2 * x * y
    return np.stack([fx * xd + cx, fy * yd + cy], axis=1)


TESTS = []


def test(fn):
    TESTS.append(fn)
    return fn


@test
def test_solve_known_homography():
    mm = np.array([[-50.0, -50.0], [0.0, -50.0], [50.0, -50.0],
                   [-50.0, 0.0], [0.0, 0.0], [50.0, 0.0],
                   [-50.0, 50.0], [0.0, 50.0], [50.0, 50.0]])
    pixels = ch.project(np.linalg.inv(H_TRUE), mm)
    H = ch.solve_homography(pixels, mm)
    projected = ch.project(H, pixels)
    err = np.sqrt(((projected - mm) ** 2).sum(axis=1)).max()
    assert err < 0.02, "max residual %.4f mm" % err


@test
def test_noise_and_distortion():
    mm = np.array([[-50.0, -50.0], [0.0, -50.0], [50.0, -50.0],
                   [-50.0, 0.0], [0.0, 0.0], [50.0, 0.0],
                   [-50.0, 50.0], [0.0, 50.0], [50.0, 50.0]])
    ideal = ch.project(np.linalg.inv(H_TRUE), mm)
    raw = distort_points(ideal, K, DIST)

    rng = np.random.default_rng(0)
    raw = raw + rng.normal(0.0, 0.3, raw.shape)
    undistorted = ch.undistort_points(raw, K, DIST)
    H = ch.solve_homography(undistorted, mm)
    err = np.sqrt(((ch.project(H, undistorted) - mm) ** 2).sum(axis=1)).max()
    assert err < 0.6, "max residual %.4f mm" % err


@test
def test_collinear_points_rejected():
    mm = np.array([[0.0, 0.0], [10.0, 10.0], [20.0, 20.0], [30.0, 30.0],
                   [40.0, 40.0], [50.0, 50.0]])
    pixels = np.array([[0.0, 0.0], [10.0, 10.0], [20.0, 20.0],
                       [30.0, 30.0], [40.0, 40.0], [50.0, 50.0]])
    try:
        ch.solve_homography(pixels, mm)
    except ValueError:
        return
    raise AssertionError("共线点应该报错")


@test
def test_undistort_zero_dist():
    points = np.array([[10.0, 20.0], [160.0, 120.0], [300.0, 220.0]])
    out = ch.undistort_points(points, K, [0.0, 0.0, 0.0, 0.0, 0.0])
    assert np.abs(out - points).max() < 1e-9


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
