# -*- coding: utf-8 -*-
"""像素坐标 -> 平台毫米坐标：点去畸变 + 单应变换。

流程（和标定工具一致）：
    raw (u, v)
      -> undistort_point()   用 CAMERA_MATRIX + DIST_COEFFS 做径向/切向去畸变
      -> HOMOGRAPHY          去畸变像素 -> 平台 mm
      -> 平台边界检查
      -> (x_mm, y_mm, valid)

本文件只依赖 math 和 ball_config，PC 上也能 import/单测。
"""

import math

import ball_config as C


def _is_mat3(m):
    if m is None:
        return False
    try:
        if len(m) != 3:
            return False
        for row in m:
            if len(row) != 3:
                return False
        return True
    except Exception:
        return False


def _dist_coeffs():
    try:
        d = list(C.DIST_COEFFS)
    except Exception:
        d = []
    while len(d) < 5:
        d.append(0.0)
    return d[:5]


def is_undistort_ready():
    return bool(C.UNDISTORT_ENABLE) and _is_mat3(C.CAMERA_MATRIX)


def is_ready():
    """单应矩阵是否已经标定。"""
    return _is_mat3(C.HOMOGRAPHY)


def undistort_point(u, v):
    """把畸变像素坐标换成理想（去畸变）像素坐标。

    采用 OpenCV 的 k1,k2,p1,p2,k3 模型；对点做 6 次迭代反解，
    开销很小（每帧只处理球心一个点，不做整幅图像去畸变）。
    """
    if not is_undistort_ready():
        return float(u), float(v)

    K = C.CAMERA_MATRIX
    fx = float(K[0][0])
    fy = float(K[1][1])
    cx = float(K[0][2])
    cy = float(K[1][2])
    if abs(fx) < 1e-9 or abs(fy) < 1e-9:
        return float(u), float(v)

    k1, k2, p1, p2, k3 = _dist_coeffs()

    x = (float(u) - cx) / fx
    y = (float(v) - cy) / fy
    x0, y0 = x, y

    for _ in range(6):
        r2 = x * x + y * y
        radial = 1.0 + k1 * r2 + k2 * r2 * r2 + k3 * r2 * r2 * r2
        dx = 2.0 * p1 * x * y + p2 * (r2 + 2.0 * x * x)
        dy = p1 * (r2 + 2.0 * y * y) + 2.0 * p2 * x * y
        x = (x0 - dx) / radial
        y = (y0 - dy) / radial

    return fx * x + cx, fy * y + cy


def _mat3_inv(m):
    """3x3 矩阵求逆（纯 Python，摄像头端没有 numpy）。奇异矩阵返回 None。"""
    a, b, c = m[0]
    d, e, f = m[1]
    g, h, i = m[2]
    det = a * (e * i - f * h) - b * (d * i - f * g) + c * (d * h - e * g)
    if abs(det) < 1e-12:
        return None
    inv = [
        [(e * i - f * h) / det, (c * h - b * i) / det, (b * f - c * e) / det],
        [(f * g - d * i) / det, (a * i - c * g) / det, (c * d - a * f) / det],
        [(d * h - e * g) / det, (b * g - a * h) / det, (a * e - b * d) / det],
    ]
    return inv


def _distort_normalized(x, y):
    """归一化理想坐标 -> 归一化畸变坐标（OpenCV k1,k2,p1,p2,k3 正向模型）。"""
    k1, k2, p1, p2, k3 = _dist_coeffs()
    r2 = x * x + y * y
    radial = 1.0 + k1 * r2 + k2 * r2 * r2 + k3 * r2 * r2 * r2
    dx = 2.0 * p1 * x * y + p2 * (r2 + 2.0 * x * x)
    dy = p1 * (r2 + 2.0 * y * y) + 2.0 * p2 * x * y
    return x * radial + dx, y * radial + dy


def platform_to_pixel(x_mm, y_mm, distort=True):
    """平台 mm -> 像素坐标。是 pixel_to_platform 的逆。

    distort=True （默认）返回**原始带畸变**像素，用于在原图上画点；
    distort=False 返回**去畸变后的理想**像素，用于先做整幅去畸变
    （img.lens_corr）再做单应的场景——那时图像已经去畸变，
    角点也必须用理想坐标。
    没标定时返回 None。
    """
    if not is_ready():
        return None

    H = C.HOMOGRAPHY
    Hi = _mat3_inv([list(row) for row in H])
    if Hi is None:
        return None

    v = (Hi[0][0] * x_mm + Hi[0][1] * y_mm + Hi[0][2],
         Hi[1][0] * x_mm + Hi[1][1] * y_mm + Hi[1][2],
         Hi[2][0] * x_mm + Hi[2][1] * y_mm + Hi[2][2])
    if abs(v[2]) < 1e-12:
        return None
    uu = v[0] / v[2]
    vv = v[1] / v[2]

    if not distort:
        return uu, vv

    # 去畸变像素 -> 归一化 -> 正向加畸变 -> 原始像素
    if not is_undistort_ready():
        return uu, vv
    K = C.CAMERA_MATRIX
    fx, fy = float(K[0][0]), float(K[1][1])
    cx, cy = float(K[0][2]), float(K[1][2])
    if abs(fx) < 1e-9 or abs(fy) < 1e-9:
        return uu, vv
    xd, yd = _distort_normalized((uu - cx) / fx, (vv - cy) / fy)
    return fx * xd + cx, fy * yd + cy


def polygon_spans(pts, y_max=None):
    """把凸多边形按水平扫描线切成 [(y, x_left, x_right), ...]（整像素、闭区间）。

    用于把"板子形状"变成掩膜：掩膜里每一行画一条 1px 高的矩形即可。
    只做一次（启动时），运行时不调用。
    pts 是 [(x, y), ...] 顺时针或逆时针的顶点；y_max 限制在图像高度内。
    """
    n = len(pts)
    if n < 3:
        return []
    ys = [p[1] for p in pts]
    y0 = int(math.floor(min(ys)))
    y1 = int(math.ceil(max(ys)))
    if y0 < 0:
        y0 = 0
    if y_max is not None and y1 > y_max - 1:
        y1 = y_max - 1

    spans = []
    for y in range(y0, y1 + 1):
        xs = []
        for i in range(n):
            ax, ay = pts[i]
            bx, by = pts[(i + 1) % n]
            if (ay <= y < by) or (by <= y < ay):
                t = (y - ay) / float(by - ay)
                xs.append(ax + t * (bx - ax))
        if len(xs) >= 2:
            spans.append((y, int(round(min(xs))), int(round(max(xs)))))
    return spans


def pixel_to_platform(u, v):
    """返回 (x_mm, y_mm, valid)。

    - 没标定 / 分母为 0 / 落在平台范围外：valid=False；
    - 坐标原点、正方向由 CALIB_GRID_MM 的定义决定。
    """
    if not is_ready():
        return 0.0, 0.0, False

    uu, vv = undistort_point(u, v)
    H = C.HOMOGRAPHY

    w = H[2][0] * uu + H[2][1] * vv + H[2][2]
    if abs(w) < 1e-12:
        return 0.0, 0.0, False

    x_mm = (H[0][0] * uu + H[0][1] * vv + H[0][2]) / w
    y_mm = (H[1][0] * uu + H[1][1] * vv + H[1][2]) / w

    if not (C.PLATFORM_X_MIN <= x_mm <= C.PLATFORM_X_MAX):
        return x_mm, y_mm, False
    if not (C.PLATFORM_Y_MIN <= y_mm <= C.PLATFORM_Y_MAX):
        return x_mm, y_mm, False
    return x_mm, y_mm, True
