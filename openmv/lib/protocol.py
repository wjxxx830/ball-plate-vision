# -*- coding: utf-8 -*-
"""OpenMV -> ESP32 的文本帧格式（纯 Python，可 PC 单测）。

帧格式（v3，单位 mm 和 mm/s，一行一帧，\\n 结尾）：

    $BPV,3,M,<seq>,<x_mm>,<y_mm>,<vx>,<vy>,<valid>,<fps>,<age_ms>,<ts_ms>*<xor>\\n

- BPV     协议名
- 3       协议版本（v2 只有坐标；v3 在坐标后加了速度）
- M       单位：M=mm / mm/s（v1 用 P=像素，已废弃）
- seq     0~9999 递增序号，用于丢帧检测
- x/y     平台 mm 坐标，保留 1 位小数
- vx/vy   平台速度分量，mm/s，保留 1 位小数；valid=0 时是衰减后的残留值，不要用
- valid   1=本帧可用，0=不可用
- fps     最近 1 s 的识别帧率，保留 1 位小数
- age_ms  从采集到发送的年龄（ms）
- ts_ms   OpenMV 上电毫秒时间戳（采集时刻）
- xor     '$' 和 '*' 之间所有字符的异或，两位十六进制

速度为什么给分量而不是只给"大小+方向"：
- 分量等价，ESP32 端用 hypot/atan2 一步就能得到大小和方向，反过来要三角函数才能还原分量；
- 平衡控制一般直接用 (x, y, vx, vy) 状态向量，少一次三角函数。
OpenMV 控制台仍会打印 speed(mm/s) 和 dir(deg)，方便人看。

ESP32 端解析建议：读到 '\\n' 后校验 '$'、'*' 和 xor，再按逗号 split（12 个字段）。
"""

import ball_config as C

FIELDS = 12


def checksum(text):
    value = 0
    for ch in text:
        value ^= ord(ch)
    return value


def format_frame(seq, x_mm, y_mm, vx_mm_s, vy_mm_s, valid, fps, age_ms, ts_ms):
    """返回可直接 uart.write() 的一行文本。"""
    body = "BPV,%d,M,%d,%.1f,%.1f,%.1f,%.1f,%d,%.1f,%d,%d" % (
        C.PROTOCOL_VERSION, seq, float(x_mm), float(y_mm),
        float(vx_mm_s), float(vy_mm_s),
        1 if valid else 0, float(fps), int(age_ms), int(ts_ms))
    return "$" + body + "*%02X\n" % checksum(body)


def parse_frame(line):
    """解析一行帧；合法返回 dict，否则返回 None（PC 工具/测试用）。"""
    try:
        text = line.strip()
    except Exception:
        return None
    if not text.startswith("$"):
        return None
    star = text.rfind("*")
    if star <= 1 or star + 3 != len(text):
        return None

    body = text[1:star]
    try:
        expected = int(text[star + 1:], 16)
    except Exception:
        return None
    if checksum(body) != expected:
        return None

    parts = body.split(",")
    if len(parts) != FIELDS or parts[0] != "BPV":
        return None
    if parts[1] != str(C.PROTOCOL_VERSION) or parts[2] != "M":
        return None
    try:
        return {
            "version": int(parts[1]),
            "unit": parts[2],
            "seq": int(parts[3]),
            "x_mm": float(parts[4]),
            "y_mm": float(parts[5]),
            "vx_mm_s": float(parts[6]),
            "vy_mm_s": float(parts[7]),
            "valid": int(parts[8]) != 0,
            "fps": float(parts[9]),
            "age_ms": int(parts[10]),
            "ts_ms": int(parts[11]),
        }
    except Exception:
        return None
