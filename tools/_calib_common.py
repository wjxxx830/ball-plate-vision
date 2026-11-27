# -*- coding: utf-8 -*-
"""标定工具共用：项目路径、矩阵格式化、把结果写回 ball_config.py。

PC 端工具；需要 Python 3 + numpy；内参工具还需要 OpenCV。
"""

import os
import shutil
import sys

TOOLS_DIR = os.path.dirname(os.path.abspath(__file__))
PROJECT_ROOT = os.path.dirname(TOOLS_DIR)
LIB_DIR = os.path.join(PROJECT_ROOT, "openmv", "lib")
CONFIG_PATH = os.path.join(LIB_DIR, "ball_config.py")
CALIB_DIR = os.path.join(PROJECT_ROOT, "calib")

if LIB_DIR not in sys.path:
    sys.path.insert(0, LIB_DIR)

BEGIN_MARK = "# ===== CALIB-BEGIN"
END_MARK = "# ===== CALIB-END"


def fmt_matrix(matrix):
    if matrix is None:
        return "None"
    rows = []
    for row in matrix:
        rows.append("[" + ", ".join("%.8f" % float(v) for v in row) + "]")
    return "[" + ", ".join(rows) + "]"


def fmt_dist(dist):
    if dist is None:
        return "[0.0, 0.0, 0.0, 0.0, 0.0]"
    return "[" + ", ".join("%.8f" % float(v) for v in list(dist)[:5]) + "]"


def format_block(camera_matrix, dist_coeffs, homography):
    return (
        "# ===== CALIB-BEGIN（工具生成，不要手改这一行） =====\n"
        "# 相机内参矩阵（3x3），None 表示还没做棋盘格标定。\n"
        "CAMERA_MATRIX = %s\n"
        "# 畸变系数，OpenCV 顺序：[k1, k2, p1, p2, k3]\n"
        "DIST_COEFFS = %s\n"
        "# 去畸变后的像素 (u,v) -> 平台 mm 的单应矩阵（3x3），None 表示还没标定。\n"
        "HOMOGRAPHY = %s\n"
        "# ===== CALIB-END =====\n"
    ) % (fmt_matrix(camera_matrix), fmt_dist(dist_coeffs), fmt_matrix(homography))


def write_config_block(camera_matrix, dist_coeffs, homography):
    """替换 ball_config.py 里的 CALIB 段；返回 (ok, message)。"""
    try:
        with open(CONFIG_PATH, "r", encoding="utf-8") as handle:
            text = handle.read()
    except OSError as err:
        return False, "读取 %s 失败：%s" % (CONFIG_PATH, err)

    begin = text.find(BEGIN_MARK)
    end = text.find(END_MARK)
    if begin < 0 or end < 0 or end < begin:
        return False, "ball_config.py 里找不到 CALIB-BEGIN/END 标记"

    end_line = text.find("\n", end)
    if end_line < 0:
        end_line = len(text)

    new_text = (text[:begin]
                + format_block(camera_matrix, dist_coeffs, homography)
                + "\n"
                + text[end_line + 1:])

    try:
        compile(new_text, CONFIG_PATH, "exec")
    except SyntaxError as err:
        return False, "生成的新配置有语法错误：%s" % err

    try:
        shutil.copyfile(CONFIG_PATH, CONFIG_PATH + ".bak")
        with open(CONFIG_PATH, "w", encoding="utf-8") as handle:
            handle.write(new_text)
    except OSError as err:
        return False, "写入 %s 失败：%s" % (CONFIG_PATH, err)

    return True, "已写入 %s（备份 %s.bak）" % (CONFIG_PATH, CONFIG_PATH)


def parse_pattern(text):
    parts = str(text).lower().replace("*", "x").split("x")
    if len(parts) != 2:
        raise ValueError("pattern 要写成 9x6 这种格式")
    cols, rows = int(parts[0]), int(parts[1])
    if cols < 3 or rows < 3:
        raise ValueError("棋盘格内角点数至少 3x3")
    return cols, rows


def load_ball_config():
    import ball_config
    return ball_config
