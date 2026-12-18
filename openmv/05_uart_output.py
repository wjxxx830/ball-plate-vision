# -*- coding: utf-8 -*-
"""第 5 步：最终输出（mm -> UART3 -> ESP32）。

运行前：
1. 完成 06/07 和 tools 里的两个标定，把矩阵写进 ball_config.py；
2. 把 openmv/lib 复制到摄像头 U 盘根目录并复位；
3. 按 README 接线：P4->ESP32 RX，P5<-ESP32 TX（可选），GND 共地。

帧格式见 lib/protocol.py：
    $BPV,3,M,<seq>,<x_mm>,<y_mm>,<vx>,<vy>,<valid>,<fps>,<age_ms>,<ts_ms>*<xor>\n
（v3：坐标后多了 vx/vy，单位 mm/s）

未标定时也会发帧，但 valid=0（用于先调通链路）。
"""

import ball_config as C

# ★ 分辨率挡位：None = 用 ball_config.RESOLUTION；或 "QQVGA" / "QVGA" / "VGA"
PRESET = None
C.use_resolution(PRESET)

import ball_app

ball_app.run(send_uart=True)
