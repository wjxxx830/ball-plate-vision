#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""棋盘格标定相机内参（PC 端，需要 OpenCV + numpy）。

流程：
1. 用 tools/host_capture.py 拍约 15 张棋盘格，存成 calib\chess\*.bmp
   （主机采集，见 README §4.1）；
2. 把 calib\chess 放到电脑工程目录下（脚本默认读这里）；
3. 运行本脚本（用装了 OpenCV 的 Python，例如 jidian 环境）：

   D:\\anaconda3\\envs\\jidian\\python.exe tools\\calibrate_intrinsics.py

输出：
- calib/intrinsics.json：相机内参、畸变系数、重投影误差；
- 自动把 CAMERA_MATRIX / DIST_COEFFS 写进 openmv/lib/ball_config.py；
- HOMOGRAPHY 会被清空，需要接着跑 calibrate_homography.py。

标定板是 Q12-240-15：12x9 个方格、15 mm -> 内角点 11x8；
参数默认从 ball_config.py 读（CALIB_PATTERN、CALIB_SQUARE_MM）。
"""

import argparse
import glob
import json
import os
import sys

import numpy as np

try:
    import cv2
except ImportError:
    print("缺少 OpenCV。请用装了 opencv 的 Python 运行，例如：")
    print(r"  D:\anaconda3\python.exe tools\calibrate_intrinsics.py")
    sys.exit(1)

from _calib_common import (  # noqa: E402
    CALIB_DIR, format_block, load_ball_config,
    parse_pattern, write_config_block,
)
from _imgio import imread_unicode, imwrite_unicode  # noqa: E402


IMAGE_EXTS = (".bmp", ".png", ".jpg", ".jpeg", ".pgm", ".ppm")


def list_images(path):
    if os.path.isfile(path):
        return [path]
    if not os.path.isdir(path):
        return []
    files = []
    for ext in IMAGE_EXTS:
        files.extend(glob.glob(os.path.join(path, "*" + ext)))
        files.extend(glob.glob(os.path.join(path, "*" + ext.upper())))
    return sorted(set(files))


def detect_corners(gray, pattern):
    """优先用 SB 检测器；失败回退到经典检测 + 亚像素。"""
    flags = 0
    for name in ("CALIB_CB_EXHAUSTIVE", "CALIB_CB_ACCURACY",
                 "CALIB_CB_NORMALIZE_IMAGE"):
        flags |= getattr(cv2, name, 0)

    try:
        ok, corners = cv2.findChessboardCornersSB(gray, pattern, flags=flags)
        if ok:
            return True, corners
    except Exception:
        pass

    ok, corners = cv2.findChessboardCorners(
        gray, pattern,
        flags=cv2.CALIB_CB_ADAPTIVE_THRESH + cv2.CALIB_CB_NORMALIZE_IMAGE)
    if not ok:
        return False, None

    criteria = (cv2.TERM_CRITERIA_EPS + cv2.TERM_CRITERIA_MAX_ITER, 40, 0.001)
    corners = cv2.cornerSubPix(gray, corners, (11, 11), (-1, -1), criteria)
    return True, corners


def main():
    cfg = load_ball_config()

    parser = argparse.ArgumentParser(description="棋盘格相机内参标定")
    parser.add_argument("--images", default=os.path.join(CALIB_DIR, "chess"),
                        help="棋盘格图片目录（默认 calib/chess）")
    parser.add_argument("--pattern", default="%dx%d" % tuple(cfg.CALIB_PATTERN),
                        help="内角点数，默认取 ball_config.CALIB_PATTERN（Q12-240-15 -> 11x8）")
    parser.add_argument("--square-mm", type=float, default=float(cfg.CALIB_SQUARE_MM),
                        help="方格边长 mm，默认取 ball_config.CALIB_SQUARE_MM（Q12-240-15 -> 15）")
    parser.add_argument("--out", default=os.path.join(CALIB_DIR, "intrinsics.json"),
                        help="输出 JSON")
    parser.add_argument("--annotate", default=None,
                        help="可选：把检测到角点的图片另存到该目录")
    parser.add_argument("--no-write", action="store_true",
                        help="只输出结果，不修改 ball_config.py")
    parser.add_argument("--free-k3", action="store_true",
                        help="同时估计 k3（默认固定 k3=0，12 张图更稳）")
    args = parser.parse_args()

    pattern = parse_pattern(args.pattern)
    cols, rows = pattern
    square = float(args.square_mm)

    images = list_images(args.images)
    if not images:
        print("找不到图片：%s" % args.images)
        print("先从摄像头把 calib\\chess 复制到工程目录，或用 --images 指定路径。")
        return 1
    print("images: %d  pattern: %dx%d  square: %.2f mm" % (
        len(images), cols, rows, square))

    objp = np.zeros((cols * rows, 3), np.float32)
    objp[:, :2] = np.mgrid[0:cols, 0:rows].T.reshape(-1, 2) * square

    objpoints = []
    imgpoints = []
    used = []
    size = None
    annotate_dir = args.annotate
    if annotate_dir:
        os.makedirs(annotate_dir, exist_ok=True)

    for path in images:
        image = imread_unicode(path)
        if image is None:
            print("[skip] 读不了:", path)
            continue
        gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
        h, w = gray.shape[:2]
        if size is None:
            size = (w, h)
        elif size != (w, h):
            print("[skip] 尺寸不一致:", path, (w, h), "!=", size)
            continue

        ok, corners = detect_corners(gray, pattern)
        if not ok:
            print("[fail] 没检测到角点:", os.path.basename(path))
            continue

        objpoints.append(objp.copy())
        imgpoints.append(corners.reshape(-1, 1, 2))
        used.append(os.path.basename(path))
        print("[ok]  %s" % os.path.basename(path))

        if annotate_dir:
            vis = image.copy()
            cv2.drawChessboardCorners(vis, pattern, corners, ok)
            imwrite_unicode(os.path.join(annotate_dir, os.path.basename(path)), vis)

    if not used:
        print("所有图片都没有检测到角点。")
        print("Q12-240-15 默认按 12x9 个方格 -> 内角点 11x8；")
        print("如果厂家把 12x9 标成内角点，请加 --pattern 12x9 再试。")

    if len(used) < 3:
        print("有效图片只有 %d 张，至少需要 3 张（建议 8~15 张）。" % len(used))
        return 1
    if len(used) < 6:
        print("警告：只有 %d 张有效图，内参可能不稳定，建议补到 8 张以上。" % len(used))

    print("calibrating on %d images, %dx%d ..." % (len(used), size[0], size[1]))
    flags = 0 if args.free_k3 else getattr(cv2, "CALIB_FIX_K3", 0)
    if not args.free_k3:
        print("k3 fixed to 0（需要更强广角畸变时加 --free-k3）")
    rms, camera_matrix, dist, rvecs, tvecs = cv2.calibrateCamera(
        objpoints, imgpoints, size, None, None, flags=flags)

    dist = np.asarray(dist).reshape(-1)
    print("RMS reprojection error: %.4f px" % rms)
    print("camera matrix:\n", camera_matrix)
    print("dist coeffs [k1 k2 p1 p2 k3]:", dist[:5])

    per_image = []
    for i, path in enumerate(used):
        projected, _ = cv2.projectPoints(
            objpoints[i], rvecs[i], tvecs[i], camera_matrix, dist)
        error = cv2.norm(imgpoints[i], projected, cv2.NORM_L2) / len(projected)
        per_image.append({"image": path, "reprojection_px": float(error)})

    # K/H 固定以 CALIB_BASE_SIZE 为基准（默认 320x240）；运行时切挡位由
    # ball_config.use_resolution 按比例换算，所以这里要和基准比，而不是当前挡位。
    base_size = getattr(cfg, "CALIB_BASE_SIZE", (320, 240))
    if tuple(base_size) != size:
        print("警告：标定图尺寸 %dx%d 和 CALIB_BASE_SIZE=%s 不一致！"
              "标定值会被当作基准分辨率使用，运行时换挡位会按错的基准缩放。"
              % (size[0], size[1], tuple(base_size)))
    if rms > 1.0:
        print("警告：RMS 偏大，检查棋盘格平整度、对焦、角点是否完整。")

    result = {
        "image_size": [int(size[0]), int(size[1])],
        "pattern": [int(cols), int(rows)],
        "square_mm": square,
        "rms_px": float(rms),
        "camera_matrix": camera_matrix.tolist(),
        "dist_coeffs": [float(v) for v in dist[:5]],
        "per_image_error": per_image,
        "used_images": used,
    }
    os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
    with open(args.out, "w", encoding="utf-8") as handle:
        json.dump(result, handle, ensure_ascii=False, indent=2)
    print("saved", args.out)

    print("\n下一步：把它写进 ball_config.py 的 CALIB 段（HOMOGRAPHY 先清空）：")
    print(format_block(camera_matrix.tolist(),
                       [float(v) for v in dist[:5]], None))

    if not args.no_write:
        ok, message = write_config_block(
            camera_matrix.tolist(), [float(v) for v in dist[:5]], None)
        print(message)
        if not ok:
            print("请手动把上面的 CAMERA_MATRIX / DIST_COEFFS 粘贴进 ball_config.py。")
    else:
        print("--no-write：未修改 ball_config.py。")

    print("\n接着运行：")
    print("  python tools/calibrate_homography.py")
    return 0


if __name__ == "__main__":
    sys.exit(main())
