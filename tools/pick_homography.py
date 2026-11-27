#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""在电脑上对一张平台照片做整幅去畸变，鼠标点九个格点，生成 points.csv 并求 H。

为什么可以不用小球识别：
- 白球有反光/滚动，球心不一定正好落在平台标记上；
- 鼠标直接点平台标记的中心，九点更准，也不需要 07 的倒计时和稳定放置。

流程：
1. 用 host_capture.py 拍一张平台照片（VGA 640x480，和标定内参同分辨率）；
2. 运行本脚本，窗口里按 CALIB_GRID_MM 的顺序点 9 个格点；
3. 按 s 保存 calib/points.csv，并自动调用 calibrate_homography.py 求 H；
4. 看残差，确认后运行 tools/upload_lib.py 把配置传到摄像头。

用法（在工程根目录下）：
    D:\\anaconda3\\envs\\jidian\\python.exe tools\\pick_homography.py --image calib\\grid\\chess_01.bmp
    ... --image calib\\grid\\chess_01.bmp --zoom 2
    ... --image calib\\grid\\chess_01.bmp --no-write

按键：
    左键       添加当前点
    右键 / u   撤销上一个点
    r          全部重来
    s / Enter  保存并计算 H（必须 9 个点）
    q / Esc    退出（不保存）

注意：
- 本工具显示的是**整幅去畸变图**，用的是原始 K（不做 alpha 裁剪），
  和运行时 coord_transform.undistort_point() 的坐标一致；
- 因此 points.csv 里的 u,v 已经是去畸变坐标，文件头会写 `# undistorted=1`，
  calibrate_homography.py 看到后不会再重复去畸变；
- 点必须按 CALIB_GRID_MM 的顺序点（默认 3x3、行优先、1 左上 -> 9 右下），
  点错顺序 H 会完全错。
"""

import argparse
import glob
import json
import os
import shutil
import subprocess
import sys

import cv2
import numpy as np

from _calib_common import CALIB_DIR, PROJECT_ROOT, load_ball_config
from _imgio import imread_unicode

TOOLS_DIR = os.path.dirname(os.path.abspath(__file__))
H_TOOL = os.path.join(TOOLS_DIR, "calibrate_homography.py")
DEFAULT_INTR = os.path.join(CALIB_DIR, "intrinsics.json")
GRID_DIR = os.path.join(CALIB_DIR, "grid")
IMAGE_EXTS = (".bmp", ".png", ".jpg", ".jpeg")
MAX_POINTS = 9

WHITE = (255, 255, 255)
BLACK = (0, 0, 0)
GREEN = (0, 255, 0)
YELLOW = (0, 255, 255)
RED = (0, 0, 255)
FONT = cv2.FONT_HERSHEY_SIMPLEX


def find_default_image():
    """默认取 calib/grid 里最新的一张图；不再回退到 chess 标定图。"""
    files = []
    for ext in IMAGE_EXTS:
        files.extend(glob.glob(os.path.join(GRID_DIR, "*" + ext)))
        files.extend(glob.glob(os.path.join(GRID_DIR, "*" + ext.upper())))
    files = [path for path in files if os.path.isfile(path)]
    if not files:
        return None
    return max(files, key=os.path.getmtime)


def load_intrinsics(path):
    with open(path, "r", encoding="utf-8") as handle:
        data = json.load(handle)
    K = np.asarray(data["camera_matrix"], dtype=np.float64)
    dist = np.asarray(data["dist_coeffs"], dtype=np.float64).reshape(-1)
    size = tuple(int(v) for v in data["image_size"])
    return K, dist, size, data


def load_grid(text, cfg):
    if text:
        points = []
        for chunk in text.replace(";", " ").split():
            parts = chunk.split(",")
            if len(parts) != 2:
                raise ValueError("--grid 格式应为 'x,y;x,y;...'，共 9 个点")
            points.append((float(parts[0]), float(parts[1])))
    else:
        points = [(float(x), float(y)) for x, y in cfg.CALIB_GRID_MM]
    if len(points) != MAX_POINTS:
        raise ValueError("九点标定需要正好 9 个 mm 坐标，当前 %d 个" % len(points))
    return points


def undistort_full(image, K, dist):
    """整幅去畸变，newCameraMatrix 保持原始 K。

    不能用 getOptimalNewCameraMatrix(alpha=0)：它会裁剪/缩放，点出来的
    坐标和运行时 undistort_point() 不在同一个坐标系里。
    """
    return cv2.undistort(image, K, dist)


def save_points(path, points, grid, image_size):
    """points 是去畸变图上的像素坐标；写文件头 undistorted=1。"""
    directory = os.path.dirname(os.path.abspath(path))
    if directory:
        os.makedirs(directory, exist_ok=True)
    if os.path.exists(path):
        shutil.copyfile(path, path + ".bak")
        print("[backup]", path + ".bak")

    with open(path, "w", encoding="utf-8") as handle:
        handle.write("# image_size=%dx%d\n" % (int(image_size[0]), int(image_size[1])))
        handle.write("# undistorted=1\n")
        handle.write("# u,v,x_mm,y_mm  (u,v 已是去畸变像素，不要再做一次去畸变)\n")
        for (u, v), (x_mm, y_mm) in zip(points, grid):
            handle.write("%.4f,%.4f,%.3f,%.3f\n" % (u, v, x_mm, y_mm))
    print("[saved]", path, "(%d points)" % len(points))


def put_text(image, text, org, scale=0.5, color=WHITE, thickness=1):
    cv2.putText(image, text, org, FONT, scale, BLACK, thickness + 2, cv2.LINE_AA)
    cv2.putText(image, text, org, FONT, scale, color, thickness, cv2.LINE_AA)


def point_px(point, zoom):
    return (int(round(point[0] * zoom)), int(round(point[1] * zoom)))


def render(fixed, points, grid, zoom, message=""):
    image = cv2.resize(
        fixed, None, fx=zoom, fy=zoom, interpolation=cv2.INTER_LINEAR)
    image_h, width = image.shape[:2]
    panel_h = 56
    canvas = np.zeros((image_h + panel_h, width, 3), dtype=np.uint8)
    canvas[:image_h] = image
    canvas[image_h:] = (28, 28, 28)

    # 已点满 9 个时，把 3x3 的网格连起来，方便检查顺序有没有点错。
    if len(points) == MAX_POINTS:
        for row in range(3):
            for col in range(2):
                cv2.line(canvas, point_px(points[row * 3 + col], zoom),
                         point_px(points[row * 3 + col + 1], zoom),
                         (0, 180, 0), 1, cv2.LINE_AA)
        for col in range(3):
            for row in range(2):
                cv2.line(canvas, point_px(points[row * 3 + col], zoom),
                         point_px(points[(row + 1) * 3 + col], zoom),
                         (0, 180, 0), 1, cv2.LINE_AA)

    for index, point in enumerate(points):
        px, py = point_px(point, zoom)
        cv2.drawMarker(canvas, (px, py), GREEN, cv2.MARKER_CROSS, 14, 2)
        cv2.circle(canvas, (px, py), 4, RED, 1, cv2.LINE_AA)
        put_text(canvas, str(index + 1), (px + 7, py - 7), 0.5, YELLOW, 1)

    count = len(points)
    if count < MAX_POINTS:
        x_mm, y_mm = grid[count]
        line = "click %d/%d  target (%.0f, %.0f) mm" % (
            count + 1, MAX_POINTS, x_mm, y_mm)
    else:
        line = "9/9 done - press s to save and compute H"
    if message:
        line = message
    put_text(canvas, line, (8, image_h + 22), 0.52, WHITE, 1)

    hint = "L=add  R/u=undo  r=reset  s=save  q=quit    order 1 2 3 / 4 5 6 / 7 8 9"
    put_text(canvas, hint, (8, image_h + 45), 0.43, (200, 255, 200), 1)
    return canvas


def run_ui(fixed, grid, zoom):
    """返回 9 个去畸变像素点；退出返回 None。"""
    window = "pick 9 grid points - L=add R=undo s=save q=quit"
    state = {"points": [], "message": ""}
    image_h, image_w = fixed.shape[:2]

    def on_mouse(event, x, y, flags, param):
        if event == cv2.EVENT_LBUTTONDOWN:
            if len(state["points"]) >= MAX_POINTS:
                state["message"] = "already 9 points; u=undo or r=reset"
                return
            if not (0 <= x < image_w * zoom and 0 <= y < image_h * zoom):
                state["message"] = "click inside the image"
                return
            state["points"].append((x / zoom, y / zoom))
            if len(state["points"]) >= MAX_POINTS:
                state["message"] = "9/9 done - press s to save"
            else:
                state["message"] = ""
        elif event == cv2.EVENT_RBUTTONDOWN:
            if state["points"]:
                state["points"].pop()
                state["message"] = "undo"

    cv2.namedWindow(window, cv2.WINDOW_AUTOSIZE)
    try:
        cv2.setWindowProperty(window, cv2.WND_PROP_TOPMOST, 1)
    except Exception:
        pass
    cv2.setMouseCallback(window, on_mouse)
    try:
        while True:
            canvas = render(fixed, state["points"], grid, zoom, state["message"])
            cv2.imshow(window, canvas)
            key = cv2.waitKey(20) & 0xFF

            if key in (ord("q"), ord("Q"), 27):
                return None
            if key in (ord("u"), ord("U"), 8):
                if state["points"]:
                    state["points"].pop()
                    state["message"] = "undo"
            elif key in (ord("r"), ord("R")):
                state["points"] = []
                state["message"] = "reset"
            elif key in (ord("s"), ord("S"), 13):
                if len(state["points"]) == MAX_POINTS:
                    return list(state["points"])
                state["message"] = "need %d more point(s)" % (
                    MAX_POINTS - len(state["points"]))

            try:
                if cv2.getWindowProperty(window, cv2.WND_PROP_VISIBLE) < 1:
                    return None
            except cv2.error:
                return None
    finally:
        try:
            cv2.destroyWindow(window)
        except cv2.error:
            pass


def run_solver(points_path, intrinsics_path, no_write):
    command = [
        sys.executable, H_TOOL,
        "--points", points_path,
        "--intrinsics", intrinsics_path,
    ]
    if no_write:
        command.append("--no-write")
    print("\n[run]", " ".join(command))
    code = subprocess.call(command, cwd=PROJECT_ROOT)
    if code == 0 and not no_write:
        print("\n下一步：")
        print("  D:\\anaconda3\\envs\\jidian\\python.exe tools\\upload_lib.py")
        print("  然后复位摄像头，运行 04_ball_track.py 验证 mm 坐标。")
    return code


def main():
    parser = argparse.ArgumentParser(
        description="鼠标点九点：整幅去畸变 -> points.csv -> 单应矩阵 H")
    parser.add_argument("--image", default=None,
                        help="平台照片；默认取 calib/grid 里最新的一张")
    parser.add_argument("--intrinsics", default=DEFAULT_INTR,
                        help="calib/intrinsics.json")
    parser.add_argument("--points", default=os.path.join(CALIB_DIR, "points.csv"),
                        help="输出 points.csv")
    parser.add_argument("--grid", default=None,
                        help="覆盖 CALIB_GRID_MM，格式 'x,y;x,y;...' 共 9 点")
    parser.add_argument("--zoom", type=float, default=1.4,
                        help="显示放大倍数（默认 1.4；屏幕大可用 2.0）")
    parser.add_argument("--no-write", action="store_true",
                        help="只生成 points.csv/homography.json，不改 ball_config.py")
    parser.add_argument("--check", action="store_true",
                        help="只检查图片/内参/去畸变，不打开点选窗口")
    args = parser.parse_args()

    if args.zoom <= 0.2:
        parser.error("--zoom 必须大于 0.2")

    # 统一成绝对路径：后面 subprocess 的 cwd 是工程根目录，相对路径会变。
    args.image = os.path.abspath(args.image) if args.image else None
    args.intrinsics = os.path.abspath(args.intrinsics)
    args.points = os.path.abspath(args.points)

    cfg = load_ball_config()
    try:
        grid = load_grid(args.grid, cfg)
    except ValueError as err:
        print("九点坐标错误：", err)
        return 1

    if not os.path.exists(args.intrinsics):
        print("找不到内参文件：", args.intrinsics)
        print("先跑 tools/calibrate_intrinsics.py。")
        return 1

    K, dist, intr_size, intr_data = load_intrinsics(args.intrinsics)

    image_path = args.image or find_default_image()
    if not image_path:
        print("没有找到平台照片。")
        print("先拍一张（VGA，和标定内参同分辨率）：")
        print("  D:\\anaconda3\\envs\\jidian\\python.exe tools\\host_capture.py --out calib\\grid")
        print("然后：")
        print("  ... tools\\pick_homography.py --image calib\\grid\\chess_01.bmp")
        return 1

    image = imread_unicode(image_path)
    if image is None:
        print("读不了图片：", image_path)
        return 1

    height, width = image.shape[:2]
    if (width, height) != intr_size:
        print("图片尺寸 %dx%d 和内参 %dx%d 不一致。" % (
            width, height, intr_size[0], intr_size[1]))
        print("九点标定图必须和棋盘格内参同分辨率；请用 VGA 重拍，")
        print("或重新用同分辨率图片标定内参。")
        return 1

    print("image      :", image_path)
    print("size       :", (width, height))
    print("intrinsics :", args.intrinsics,
          "RMS=%.4f px" % float(intr_data.get("rms_px", 0.0)))
    print("grid order :")
    for row in range(3):
        print("  " + "  ".join(
            "%d:(%.0f,%.0f)" % (row * 3 + col + 1, grid[row * 3 + col][0],
                                grid[row * 3 + col][1])
            for col in range(3)))

    fixed = undistort_full(image, K, dist)
    print("undistorted: full image, original K (no alpha crop)")
    if args.check:
        print("check OK: image/intrinsics/undistort are usable")
        return 0
    print("window     : click 9 points in the order above")

    points = run_ui(fixed, grid, args.zoom)
    if points is None:
        print("取消，没有保存。")
        return 0

    save_points(args.points, points, grid, (width, height))
    return run_solver(args.points, args.intrinsics, args.no_write)


if __name__ == "__main__":
    sys.exit(main())
