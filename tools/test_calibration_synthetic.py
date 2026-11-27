# -*- coding: utf-8 -*-
"""合成棋盘格图片 -> 跑 calibrate_intrinsics.py -> 检查内参恢复（PC 端）。

需要 OpenCV + numpy（例如 D:\\anaconda3\\python.exe）：

    D:\\anaconda3\\python.exe tools\\test_calibration_synthetic.py

它不会碰 ball_config.py（子进程用 --no-write）。
"""

import json
import math
import os
import shutil
import subprocess
import sys
import tempfile

import numpy as np

try:
    import cv2
except ImportError:
    print("SKIP：没有 OpenCV，无法跑合成标定测试。")
    sys.exit(0)

from _imgio import imwrite_unicode

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
SCRIPT = os.path.join(HERE, "calibrate_intrinsics.py")

COLS, ROWS = 9, 6          # 内角点
SQUARE_MM = 30.0
SQUARE_PX = 60             # 纹理里每个方格的像素
BOARD_W = (COLS + 1) * SQUARE_PX
BOARD_H = (ROWS + 1) * SQUARE_PX
IMAGE_W, IMAGE_H = 320, 240
TRUE_K = np.array([[400.0, 0.0, 160.0],
                   [0.0, 400.0, 120.0],
                   [0.0, 0.0, 1.0]], dtype=np.float64)
TRUE_DIST = np.zeros(5, dtype=np.float64)


def board_point(px, py):
    """纹理像素坐标 -> 棋盘平面 mm 坐标。"""
    return [px / SQUARE_PX * SQUARE_MM, py / SQUARE_PX * SQUARE_MM, 0.0]


def render_board(rvec, tvec, path):
    image = np.full((IMAGE_H, IMAGE_W, 3), 255, dtype=np.uint8)

    # 10x7 个方格；内角点在 (i+1, j+1) 的格点处。
    for j in range(ROWS + 1):
        for i in range(COLS + 1):
            if (i + j) % 2 != 0:
                continue
            corners_px = [
                (i * SQUARE_PX, j * SQUARE_PX),
                ((i + 1) * SQUARE_PX, j * SQUARE_PX),
                ((i + 1) * SQUARE_PX, (j + 1) * SQUARE_PX),
                (i * SQUARE_PX, (j + 1) * SQUARE_PX),
            ]
            obj = np.array([board_point(px, py) for px, py in corners_px],
                           dtype=np.float32)
            projected, _ = cv2.projectPoints(obj, rvec, tvec, TRUE_K, TRUE_DIST)
            polygon = projected.reshape(-1, 2).round().astype(np.int32)
            cv2.fillConvexPoly(image, polygon, (0, 0, 0), lineType=cv2.LINE_AA)

    if not imwrite_unicode(path, image):
        raise RuntimeError("写不了合成图片：%s" % path)


def make_dataset(folder):
    os.makedirs(folder, exist_ok=True)
    center = np.array([BOARD_W / 2 / SQUARE_PX * SQUARE_MM,
                       BOARD_H / 2 / SQUARE_PX * SQUARE_MM, 0.0])

    poses = [
        (0.0, 0.0, 0.0, 0.0, 0.0, 450.0),
        (15.0, 0.0, 0.0, 0.0, 0.0, 500.0),
        (-15.0, 0.0, 0.0, 0.0, 0.0, 500.0),
        (0.0, 20.0, 0.0, 0.0, 0.0, 520.0),
        (0.0, -20.0, 0.0, 0.0, 0.0, 520.0),
        (25.0, 15.0, 10.0, 0.0, 0.0, 480.0),
        (-25.0, -15.0, -10.0, 0.0, 0.0, 480.0),
        (20.0, -20.0, 15.0, 0.0, 0.0, 550.0),
        (-20.0, 20.0, -15.0, 0.0, 0.0, 550.0),
        (10.0, 25.0, -10.0, 0.0, 0.0, 600.0),
        (-10.0, -25.0, 10.0, 0.0, 0.0, 600.0),
        (0.0, 0.0, 0.0, 0.0, 0.0, 700.0),
    ]

    for index, (rx, ry, rz, tx, ty, tz) in enumerate(poses, start=1):
        rvec = np.radians(np.array([rx, ry, rz], dtype=np.float64))
        rotation, _ = cv2.Rodrigues(rvec)
        tvec = np.array([tx, ty, tz], dtype=np.float64) - rotation @ center
        render_board(rvec, tvec, os.path.join(folder, "chess_%02d.png" % index))


def main():
    temp = os.path.join(ROOT, "_calib_test")
    shutil.rmtree(temp, ignore_errors=True)
    os.makedirs(temp)
    images = os.path.join(temp, "chess")
    out = os.path.join(temp, "intrinsics.json")
    try:
        make_dataset(images)

        command = [
            sys.executable, SCRIPT,
            "--images", images,
            "--pattern", "%dx%d" % (COLS, ROWS),
            "--square-mm", str(SQUARE_MM),
            "--out", out,
            "--no-write",
        ]
        print("$", " ".join(command))
        result = subprocess.run(command, capture_output=True, text=True)
        print(result.stdout)
        if result.returncode != 0:
            print(result.stderr)
            raise AssertionError("calibrate_intrinsics.py 退出码 %d" % result.returncode)

        with open(out, "r", encoding="utf-8") as handle:
            data = json.load(handle)

        K = np.array(data["camera_matrix"], dtype=np.float64)
        print("true K:\n", TRUE_K)
        print("estimated K:\n", K)
        print("rms:", data["rms_px"], "used:", len(data["used_images"]))

        assert len(data["used_images"]) >= 8, "有效图片太少"
        assert data["rms_px"] < 1.0, "RMS 太大"
        assert abs(K[0, 0] - TRUE_K[0, 0]) / TRUE_K[0, 0] < 0.05, "fx 偏差过大"
        assert abs(K[1, 1] - TRUE_K[1, 1]) / TRUE_K[1, 1] < 0.05, "fy 偏差过大"
        assert abs(K[0, 2] - TRUE_K[0, 2]) < 6.0, "cx 偏差过大"
        assert abs(K[1, 2] - TRUE_K[1, 2]) < 6.0, "cy 偏差过大"
        print("PASS  synthetic chessboard calibration")
        return 0
    finally:
        shutil.rmtree(temp, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
