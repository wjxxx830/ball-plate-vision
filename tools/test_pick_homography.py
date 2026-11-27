#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""pick_homography.py 的离线测试：鼠标点出来的“已去畸变九点”能直接求 H。

运行：
    python tools/test_pick_homography.py

不打开窗口、不需要摄像头；只验证：
- points.csv 头里的 `# undistorted=1` 能被 calibrate_homography.py 识别；
- 已去畸变的点不会被重复去畸变；
- 3x3 网格能恢复已知 H；
- 整幅去畸变不改变图像尺寸（和运行时点去畸变坐标系一致）。
"""

import os
import shutil
import sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import calibrate_homography as ch  # noqa: E402
import pick_homography as ph  # noqa: E402

K = [[300.0, 0.0, 160.0], [0.0, 300.0, 120.0], [0.0, 0.0, 1.0]]
DIST = [-0.10, 0.03, 0.001, -0.001, 0.0]
H_TRUE = np.array([[0.5, 0.0, -80.0],
                   [0.0, 0.5, -60.0],
                   [0.0, 0.0, 1.0]])
MM = [(-50.0, -50.0), (0.0, -50.0), (50.0, -50.0),
      (-50.0, 0.0), (0.0, 0.0), (50.0, 0.0),
      (-50.0, 50.0), (0.0, 50.0), (50.0, 50.0)]


def test_undistorted_header_and_homography():
    mm = np.asarray(MM, dtype=np.float64)
    # 已知 H 的逆：mm -> 理想像素；模拟用户在去畸变图上点出来的 9 个点。
    ideal = ch.project(np.linalg.inv(H_TRUE), mm)

    work = os.path.join(HERE, "_pick_test")
    shutil.rmtree(work, ignore_errors=True)
    os.makedirs(work)
    try:
        points_path = os.path.join(work, "points.csv")
        ph.save_points(points_path, ideal, MM, (320, 240))

        with open(points_path, "r", encoding="utf-8") as handle:
            text = handle.read()
        assert "# undistorted=1" in text

        image_size, rows, already = ch.read_points(points_path)
        assert image_size == (320, 240), image_size
        assert already is True
        assert len(rows) == 9

        src = np.array([[r[0], r[1]] for r in rows], dtype=np.float64)
        dst = np.array([[r[2], r[3]] for r in rows], dtype=np.float64)
        H = ch.solve_homography(src, dst)
        err = np.sqrt(((ch.project(H, src) - dst) ** 2).sum(axis=1)).max()
        assert err < 1e-9, "max residual %.6f mm" % err

        # 恢复的 H 应该非常接近真值。
        assert np.abs(H[:2, :2] - H_TRUE[:2, :2]).max() < 1e-9
        assert np.abs(H[:2, 2] - H_TRUE[:2, 2]).max() < 1e-9
    finally:
        shutil.rmtree(work, ignore_errors=True)


def test_full_undistort_keeps_size():
    image = np.zeros((240, 320, 3), dtype=np.uint8)
    fixed = ph.undistort_full(image, np.asarray(K), np.asarray(DIST))
    assert fixed.shape == image.shape
    assert fixed.dtype == np.uint8


def test_render_canvas():
    mm = np.asarray(MM, dtype=np.float64)
    ideal = ch.project(np.linalg.inv(H_TRUE), mm)
    fixed = np.zeros((240, 320, 3), dtype=np.uint8)
    canvas = ph.render(fixed, [tuple(p) for p in ideal], MM, 1.5)
    assert canvas.shape == (416, 480, 3), canvas.shape


def main():
    tests = [
        test_undistorted_header_and_homography,
        test_full_undistort_keeps_size,
        test_render_canvas,
    ]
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
