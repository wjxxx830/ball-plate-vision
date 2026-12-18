#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""去畸变后的像素 -> 平台 mm：九点单应矩阵标定（PC 端，numpy 即可）。

输入：
- calib/points.csv：u,v,x_mm,y_mm；
  - pick_homography.py 生成：文件头带 `# undistorted=1`，u,v 已整幅去畸变（**当前唯一来源**）；
  - 手工/其他工具生成：u,v 视为**畸变像素**（默认）；
- calib/intrinsics.json / intrinsics_320x240.json：calibrate_intrinsics.py 生成（K、畸变系数）。

流程：
1. 默认用和 OpenMV 运行时完全相同的迭代公式，把每一点的 (u,v) 去畸变成 (u',v')；
   如果 points.csv 头里有 `# undistorted=1`，说明 u,v 已经是去畸变坐标，跳过这一步；
2. 用归一化 DLT 求 3x3 单应 H： [x_mm, y_mm, 1]^T ~ H [u', v', 1]^T；
3. 打印每个点的残差、RMS；
4. 把 CAMERA_MATRIX / DIST_COEFFS / HOMOGRAPHY 写回 ball_config.py。

运行（numpy 即可，不强制 OpenCV）：
    python tools/calibrate_homography.py
默认读 calib/points.csv 和 calib/intrinsics.json。
"""

import argparse
import json
import math
import os
import sys

import numpy as np

from _calib_common import (  # noqa: E402
    CALIB_DIR, format_block, load_ball_config, write_config_block,
)


def normalize_points(points):
    """Hartley 归一化，返回 3x3 变换 T（点 p -> T p）。"""
    points = np.asarray(points, dtype=np.float64)
    centroid = points.mean(axis=0)
    shifted = points - centroid
    mean_dist = np.mean(np.sqrt((shifted ** 2).sum(axis=1)))
    if mean_dist < 1e-9:
        raise ValueError("标定点重合，无法归一化")
    scale = math.sqrt(2.0) / mean_dist
    T = np.array([
        [scale, 0.0, -scale * centroid[0]],
        [0.0, scale, -scale * centroid[1]],
        [0.0, 0.0, 1.0],
    ], dtype=np.float64)
    return T


def apply_transform(T, points):
    points = np.asarray(points, dtype=np.float64)
    hom = np.hstack([points, np.ones((len(points), 1))])
    mapped = hom @ T.T
    return mapped[:, :2] / mapped[:, 2:3]


def undistort_points(points, camera_matrix, dist_coeffs):
    """与 coord_transform.py 相同的 6 次迭代去畸变（向量化）。"""
    points = np.asarray(points, dtype=np.float64)
    K = np.asarray(camera_matrix, dtype=np.float64)
    dist = list(dist_coeffs) + [0.0] * (5 - len(dist_coeffs))
    k1, k2, p1, p2, k3 = [float(v) for v in dist[:5]]

    fx, fy = K[0, 0], K[1, 1]
    cx, cy = K[0, 2], K[1, 2]
    x = (points[:, 0] - cx) / fx
    y = (points[:, 1] - cy) / fy
    x0, y0 = x.copy(), y.copy()

    for _ in range(6):
        r2 = x * x + y * y
        radial = 1.0 + k1 * r2 + k2 * r2 * r2 + k3 * r2 * r2 * r2
        dx = 2.0 * p1 * x * y + p2 * (r2 + 2.0 * x * x)
        dy = p1 * (r2 + 2.0 * y * y) + 2.0 * p2 * x * y
        x = (x0 - dx) / radial
        y = (y0 - dy) / radial

    return np.stack([fx * x + cx, fy * y + cy], axis=1)


def solve_homography(src, dst):
    """最小二乘 DLT：src(去畸变像素) -> dst(mm)。"""
    src = np.asarray(src, dtype=np.float64)
    dst = np.asarray(dst, dtype=np.float64)
    if len(src) < 4:
        raise ValueError("至少需要 4 个点")

    T_src = normalize_points(src)
    T_dst = normalize_points(dst)
    s = apply_transform(T_src, src)
    d = apply_transform(T_dst, dst)

    A = []
    for (u, v), (x, y) in zip(s, d):
        A.append([u, v, 1.0, 0.0, 0.0, 0.0, -x * u, -x * v, -x])
        A.append([0.0, 0.0, 0.0, u, v, 1.0, -y * u, -y * v, -y])
    A = np.asarray(A)

    if np.linalg.matrix_rank(A) < 8:
        raise ValueError("标定点退化（可能共线/重复），检查九点位置")

    _, _, vt = np.linalg.svd(A)
    Hn = vt[-1].reshape(3, 3)
    H = np.linalg.inv(T_dst) @ Hn @ T_src

    if abs(H[2, 2]) > 1e-12:
        H = H / H[2, 2]
    else:
        H = H / np.linalg.norm(H)
    return H


def project(H, points):
    points = np.asarray(points, dtype=np.float64)
    hom = np.hstack([points, np.ones((len(points), 1))])
    mapped = hom @ H.T
    return mapped[:, :2] / mapped[:, 2:3]


def read_points(path):
    """返回 (image_size, rows, already_undistorted)。"""
    image_size = None
    already_undistorted = False
    points = []
    with open(path, "r", encoding="utf-8") as handle:
        for line in handle:
            text = line.strip()
            if not text:
                continue
            if text.startswith("#"):
                compact = text.replace(" ", "")
                if "image_size=" in compact:
                    raw = compact.split("image_size=", 1)[1].split()[0]
                    parts = raw.lower().split("x")
                    if len(parts) == 2:
                        image_size = (int(parts[0]), int(parts[1]))
                if "undistorted=1" in compact:
                    already_undistorted = True
                continue
            parts = text.split(",")
            if len(parts) != 4:
                continue
            try:
                u, v, x_mm, y_mm = [float(p) for p in parts]
            except ValueError:
                continue
            if any(math.isnan(value) for value in (u, v, x_mm, y_mm)):
                continue
            if u <= -99990.0 or v <= -99990.0:
                continue
            points.append((u, v, x_mm, y_mm))
    return image_size, points, already_undistorted


def load_intrinsics(path, cfg):
    if os.path.exists(path):
        with open(path, "r", encoding="utf-8") as handle:
            data = json.load(handle)
        K = data["camera_matrix"]
        dist = data["dist_coeffs"]
        image_size = data.get("image_size")
        return K, dist, image_size, path

    # 标定基准不随分辨率挡位变，优先用 BASE_*（use_resolution 不会缩放它们）
    base_k = getattr(cfg, "BASE_CAMERA_MATRIX", None)
    base_dist = getattr(cfg, "BASE_DIST_COEFFS", None)
    if base_k is None:
        base_k = cfg.CAMERA_MATRIX
        base_dist = cfg.DIST_COEFFS
    if base_k is None:
        raise ValueError("没有 %s，且 ball_config.py 里 CAMERA_MATRIX 也是 None"
                         % path)
    return (base_k, list(base_dist),
            None, "ball_config.py")


def main():
    cfg = load_ball_config()

    parser = argparse.ArgumentParser(description="九点单应矩阵标定（去畸变后）")
    parser.add_argument("--points", default=os.path.join(CALIB_DIR, "points.csv"),
                        help="九点 CSV（07 生成畸变像素，或 pick_homography.py 生成 undistorted=1）")
    parser.add_argument("--intrinsics", default=os.path.join(CALIB_DIR, "intrinsics.json"),
                        help="calibrate_intrinsics.py 生成的 JSON")
    parser.add_argument("--out", default=os.path.join(CALIB_DIR, "homography.json"),
                        help="输出 JSON")
    parser.add_argument("--no-write", action="store_true",
                        help="只输出结果，不修改 ball_config.py")
    args = parser.parse_args()

    image_size, rows, already_undistorted = read_points(args.points)
    if len(rows) < 4:
        print("有效点只有 %d 个（至少 4 个）；检查 points.csv 里的 -99999 无效点。" % len(rows))
        return 1

    K, dist, intr_size, intr_source = load_intrinsics(args.intrinsics, cfg)
    if image_size and intr_size and tuple(image_size) != tuple(intr_size):
        print("图像尺寸不一致：points=%s intrinsics=%s" % (image_size, intr_size))
        print("标定图和运行图必须同分辨率；重采九点或重新标定内参。")
        return 1

    raw = np.array([[r[0], r[1]] for r in rows], dtype=np.float64)
    dst = np.array([[r[2], r[3]] for r in rows], dtype=np.float64)

    if already_undistorted:
        # pick_homography.py 点的是整幅去畸变图，坐标不能再去畸变一次。
        undistorted = raw
        print("points already undistorted (header undistorted=1); skip undistort")
    else:
        undistorted = undistort_points(raw, K, dist)
    try:
        H = solve_homography(undistorted, dst)
    except ValueError as err:
        print("求解失败：", err)
        return 1

    projected = project(H, undistorted)
    residuals = np.sqrt(((projected - dst) ** 2).sum(axis=1))
    rms = float(np.sqrt((residuals ** 2).mean()))
    max_err = float(residuals.max())

    print("intrinsics:", intr_source, " points:", len(rows),
          " undistorted:", already_undistorted)
    print("HOMOGRAPHY =")
    print(np.array2string(H, precision=8, suppress_small=False))
    print("residual per point (mm):")
    for i, (residual, row) in enumerate(zip(residuals, rows)):
        print("  %d: (%.1f, %.1f) mm  err=%.3f mm"
              % (i + 1, row[2], row[3], residual))
    print("RMS = %.3f mm  max = %.3f mm" % (rms, max_err))
    if max_err > 3.0:
        print("警告：最大残差超过 3 mm，检查九点实际位置、球的落点、平台是否水平。")

    result = {
        "image_size": list(image_size) if image_size else None,
        "camera_matrix": K,
        "dist_coeffs": list(dist),
        "homography": H.tolist(),
        "rms_mm": rms,
        "max_mm": max_err,
        "points_undistorted": bool(already_undistorted),
        "points": [
            {"u": float(r[0]), "v": float(r[1]),
             "x_mm": float(r[2]), "y_mm": float(r[3]),
             "residual_mm": float(e)}
            for r, e in zip(rows, residuals)
        ],
    }
    os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
    with open(args.out, "w", encoding="utf-8") as handle:
        json.dump(result, handle, ensure_ascii=False, indent=2)
    print("saved", args.out)

    print("\n写进 ball_config.py 的 CALIB 段：")
    print(format_block(K, dist, H.tolist()))

    if not args.no_write:
        ok, message = write_config_block(K, dist, H.tolist())
        print(message)
        if not ok:
            print("请手动把上面的矩阵粘贴进 ball_config.py。")
    else:
        print("--no-write：未修改 ball_config.py。")

    print("\n然后把 openmv/lib 重新复制到摄像头并复位，运行 05/main。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
