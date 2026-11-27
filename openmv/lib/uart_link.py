# -*- coding: utf-8 -*-
"""UART3（P4=TX, P5=RX）发送平台坐标帧。

只负责串口和序号；帧格式在 protocol.py，便于 PC 端单测。
"""

import machine

import ball_config as C
import protocol


class Link:
    def __init__(self):
        self.uart = machine.UART(C.UART_ID, baudrate=C.UART_BAUD)
        self.seq = 0

    def send(self, x_mm, y_mm, vx_mm_s, vy_mm_s, valid, fps, age_ms, ts_ms):
        self.seq = (self.seq + 1) % 10000
        line = protocol.format_frame(
            self.seq, x_mm, y_mm, vx_mm_s, vy_mm_s, valid, fps, age_ms, ts_ms)
        self.uart.write(line)
        return line
