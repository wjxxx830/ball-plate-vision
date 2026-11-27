# -*- coding: utf-8 -*-
"""端到端测试 calibrate_homography.py（合成 points.csv + intrinsics.json）。

运行：
    python tools/test_homography_cli.py
"""

import json
import os
import shutil
import subprocess
import sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
SCRIPT = os.path.join(HERE, "calibrate_homography.py")

K = [[300.0, 0.0, 160.0], [0.0, 300.0, 120.0], [0.0, 0.0, 1.0]]
DIST = [-0.08, 0.02, 0.001, -0.001, 0.0]
H_TRUE = np.array([[0.5, 0.0, -80.0],
                   [0.0, 0.5, -60.0],
                   [0.0, 0.0, 1.0]])


def project(H, points):
    hom = np.hstack([points, np.ones((len(points), 1))])
    mapped = hom @ H.T
    return mapped[:, :2] / mapped[:, 2:3]


def distort(points):
    fx, fy, cx, cy = K[0][0], K[1][1], K[0][2], K[1][2]
    k1, k2, p1, p2, k3 = DIST
    x = (points[:, 0] - cx) / fx
    y = (points[:, 1] - cy) / fy
    r2 = x * x + y * y
    radial = 1.0 + k1 * r2 + k2 * r2 * r2 + k3 * r2 * r2 * r2
    xd = x * radial + 2.0 * p1 * x * y + p2 * (r2 + 2.0 * x * x)
    yd = y * radial + p1 * (r2 + 2.0 * y * y) + 2.0 * p2 * x * y
    return np.stack([fx * xd + cx, fy * yd + cy], axis=1)


def main():
    work = os.path.join(ROOT, "_h_test")
    shutil.rmtree(work, ignore_errors=True)
    os.makedirs(work)
    try:
        mm = np.array([[-50.0, -50.0], [0.0, -50.0], [50.0, -50.0],
                       [-50.0, 0.0], [0.0, 0.0], [50.0, 0.0],
                       [-50.0, 50.0], [0.0, 50.0], [50.0, 50.0]])
        ideal = project(np.linalg.inv(H_TRUE), mm)
        raw = distort(ideal)
        rng = np.random.default_rng(1)
        raw = raw + rng.normal(0.0, 0.2, raw.shape)

        points_path = os.path.join(work, "points.csv")
        with open(points_path, "w", encoding="utf-8") as handle:
            handle.write("# image_size=320x240\n")
            handle.write("# u,v,x_mm,y_mm\n")
            for (u, v), (x, y) in zip(raw, mm):
                handle.write("%.4f,%.4f,%.3f,%.3f\n" % (u, v, x, y))

        intrinsics_path = os.path.join(work, "intrinsics.json")
        with open(intrinsics_path, "w", encoding="utf-8") as handle:
            json.dump({
                "image_size": [320, 240],
                "camera_matrix": K,
                "dist_coeffs": DIST,
            }, handle)

        out_path = os.path.join(work, "homography.json")
        command = [
            sys.executable, SCRIPT,
            "--points", points_path,
            "--intrinsics", intrinsics_path,
            "--out", out_path,
            "--no-write",
        ]
        result = subprocess.run(command, capture_output=True, text=True)
        print(result.stdout)
        if result.returncode != 0:
            print(result.stderr)
            raise AssertionError("calibrate_homography.py 退出码 %d"
                                 % result.returncode)

        with open(out_path, "r", encoding="utf-8") as handle:
            data = json.load(handle)
        print("rms=%.4f mm  max=%.4f mm" % (data["rms_mm"], data["max_mm"]))
        assert data["rms_mm"] < 0.5
        assert data["max_mm"] < 1.0
        print("PASS  homography CLI end-to-end")
        return 0
    finally:
        shutil.rmtree(work, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
