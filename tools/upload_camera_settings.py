#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""把 openmv/camera_settings.json 写进摄像头 /flash/camera_settings.json。

为什么需要：
- OpenMV IDE 的 Settings Editor 从摄像头磁盘读配置；文件不在摄像头上就没得调；
- 直接往 E: 拷又怕摄像头运行时 FAT 不一致。这个工具让**摄像头自己写**。

用法：
1. OpenMV IDE 断开连接；
2. 运行：
       D:\\anaconda3\\envs\\jidian\\python.exe tools\\upload_camera_settings.py
3. 然后用 IDE 的 Settings Editor 打开/保存，或运行 openmv\\08_camera_tune.py。
"""

import os
import sys
import time

from openmv import Camera

from host_capture import find_port

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SETTINGS = os.path.join(ROOT, "openmv", "camera_settings.json")
TARGET = "/flash/camera_settings.json"


def wait_for(cam, token, timeout=4.0):
    deadline = time.time() + timeout
    text = ""
    while time.time() < deadline:
        chunk = cam.read_stdout()
        if chunk:
            text += chunk
            if token in text:
                return text
        time.sleep(0.02)
    return text


def main():
    if not os.path.exists(SETTINGS):
        print("找不到：", SETTINGS)
        return 1

    port = find_port()
    if not port:
        print("没有找到 OpenMV 串口。摄像头插好、IDE 断开后重试。")
        return 1

    with open(SETTINGS, "r", encoding="utf-8") as handle:
        content = handle.read()

    print("port:", port)
    print("local:", SETTINGS)
    print("write:", TARGET)

    with Camera(port) as cam:
        cam.stop()
        script = (
            "import os\n"
            "try:\n"
            "    f = open(%r, 'w')\n"
            "    f.write(%r)\n"
            "    f.close()\n"
            "    print('WROTE_SETTINGS')\n"
            "    print('SETTINGS_SIZE', os.stat(%r)[6])\n"
            "    print('FLASH_FILES', os.listdir('/flash'))\n"
            "except Exception as e:\n"
            "    print('WRITE_ERROR:', e)\n"
        ) % (TARGET, content, TARGET)
        cam.exec(script)
        output = wait_for(cam, "WROTE_SETTINGS")
        if "WROTE_SETTINGS" in output:
            print("OK：摄像头已写入", TARGET)
            for line in output.splitlines():
                if line.startswith("SETTINGS_SIZE") or line.startswith("FLASH_FILES"):
                    print(" ", line)
            print("下一步：IDE 里打开 Tools -> OpenMV Cam Settings Editor 调整，")
            print("或运行 openmv\\08_camera_tune.py 预览。")
            return 0
        print("写入失败：")
        print(output)
        return 1


if __name__ == "__main__":
    sys.exit(main())
