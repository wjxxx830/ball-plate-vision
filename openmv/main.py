# -*- coding: utf-8 -*-
"""脱机运行入口：复制到 OpenMV 的 U 盘根目录（E:\\main.py）后上电自动执行。

内容与 05_uart_output.py 相同；依赖根目录下的 lib 文件夹。
注意：IDE 连接时会默认停止正在运行的脚本（Stop Script on Connect）。
"""

import ball_app

ball_app.run(send_uart=True)
