#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""PC 主机采集：OpenMV 实时预览 + 键盘 s 拍照（不经过 OpenMV IDE 的输入限制）。

依赖 jidian 环境里的 openmv / opencv / pyserial（已安装）：
    D:\\anaconda3\\envs\\jidian\\python.exe -m pip install openmv

用法：
1. 关掉/断开 OpenMV IDE 里的摄像头连接（释放 COM 口）；
2. 插好摄像头，运行：
       D:\\anaconda3\\envs\\jidian\\python.exe tools\\host_capture.py
   或激活环境后：
       python tools\\host_capture.py
3. 弹出的窗口里：
       s = 保存当前帧到 calib\\chess\\chess_XX.bmp
       q / Esc = 退出
4. 图片已经在电脑上，直接跑 tools\\calibrate_intrinsics.py。

说明：
- 默认用 raw 无损流；如果帧率太低，可加 --jpeg（有损，仅应急）。
- 自动找 OpenMV 串口；找不到或想指定：--port COM21。
- 采集窗口要先点一下，键盘 s 才会被窗口接收。
"""

import argparse
import glob
import os
import sys
import time

import cv2
import numpy as np
import serial.tools.list_ports

from openmv import Camera, OMVException

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LIB = os.path.join(ROOT, "openmv", "lib")
if LIB not in sys.path:
    sys.path.insert(0, LIB)

try:
    import ball_config as C
except Exception:
    C = None

FRAME_SIZES = {
    "QQVGA": (160, 120),
    "QVGA": (320, 240),
    "VGA": (640, 480),
}


def frame_size():
    if C is not None:
        return FRAME_SIZES.get(str(C.FRAMESIZE).upper(), (320, 240))
    return (320, 240)


# 摄像头端只需要持续截图；所有保存都在 PC 上完成。
CAM_SCRIPT = """
import ball_vision as v
cam = v.init_camera()
print("HOST_STREAM_READY")
while True:
    cam.snapshot()
"""


def find_port():
    usb_ports = []
    for port in serial.tools.list_ports.comports():
        text = " ".join(
            str(x) for x in (port.description, port.manufacturer, port.product)
            if x
        )
        # OpenMV 旧 VID 0x1209；新固件/新批次可能是 0x37C5（COM21 实测）。
        if port.vid in (0x1209, 0x37C5) or "OpenMV" in text:
            return port.device
        if str(port.hwid).startswith("USB VID:PID="):
            usb_ports.append(port)
    if len(usb_ports) == 1:
        return usb_ports[0].device
    if usb_ports:
        print("发现多个 USB 串口，请用 --port 指定：")
        for port in usb_ports:
            print("  ", port.device, port.description)
    return None


def save_bmp(path, image):
    """cv2.imwrite 对中文路径可能失败；用 imencode + tofile。"""
    ok, buffer = cv2.imencode(".bmp", image)
    if not ok:
        return False
    try:
        buffer.tofile(path)
        return True
    except Exception as err:
        print("[error] save:", path, err)
        return False


def next_index(folder):
    numbers = []
    for path in glob.glob(os.path.join(folder, "chess_*.bmp")):
        name = os.path.splitext(os.path.basename(path))[0]
        try:
            numbers.append(int(name.split("_")[1]))
        except (IndexError, ValueError):
            pass
    return max(numbers, default=0) + 1


def capture_raw(cam, size, timeout=2.0):
    """临时切到 raw 流抓一帧，再切回 JPEG 预览。"""
    result = None
    try:
        cam.streaming(False)
        time.sleep(0.05)
        cam.streaming(True, raw=True, resolution=size)
        deadline = time.time() + timeout
        while time.time() < deadline:
            frame = cam.read_frame()
            if frame is not None:
                width = frame["width"]
                height = frame["height"]
                data = np.frombuffer(frame["data"], dtype=np.uint8)
                if data.size == width * height * 3:
                    result = cv2.cvtColor(
                        data.reshape(height, width, 3),
                        cv2.COLOR_RGB2BGR,
                    )
                    break
            time.sleep(0.01)
    except Exception as err:
        print("raw capture failed:", err)
    finally:
        try:
            cam.streaming(False)
            time.sleep(0.05)
            cam.streaming(True)  # 回到 JPEG 预览
        except Exception as err:
            print("restore preview failed:", err)
    return result


def main():
    parser = argparse.ArgumentParser(description="OpenMV 主机预览 + 键盘拍照")
    parser.add_argument("--port", default=None, help="OpenMV 串口，例如 COM21；默认自动查找")
    parser.add_argument("--out", default=os.path.join(ROOT, "calib", "chess"),
                        help="保存目录（默认 calib/chess）")
    parser.add_argument("--mode", choices=("hybrid", "raw", "jpeg"), default="hybrid",
                        help="hybrid=JPEG 预览 + s 抓 raw（默认）；raw=全程 raw；jpeg=全程 JPEG")
    parser.add_argument("--jpeg", action="store_true",
                        help="同 --mode jpeg（兼容旧命令）")
    parser.add_argument("--raw", action="store_true",
                        help="同 --mode raw")
    args = parser.parse_args()

    if args.jpeg and args.raw:
        parser.error("--jpeg 和 --raw 不能同时用")
    mode = args.mode
    if args.jpeg:
        mode = "jpeg"
    elif args.raw:
        mode = "raw"

    if mode in ("hybrid", "jpeg"):
        try:
            import PIL  # noqa: F401
        except ImportError:
            print("JPEG 预览需要 Pillow，请先安装：")
            print(r"  D:\anaconda3\envs\jidian\python.exe -m pip install pillow")
            return 1

    os.makedirs(args.out, exist_ok=True)
    port = args.port or find_port()
    if not port:
        print("没有找到 OpenMV 串口。")
        print("请确认：摄像头已插好；OpenMV IDE 已断开连接；设备管理器里有 COM 口。")
        return 1

    size = frame_size()
    print("OpenMV port :", port)
    print("frame size  :", size)
    print("mode        :", mode)
    print("save to     :", args.out)

    try:
        with Camera(port) as cam:
            print("firmware:", cam.version())
            cam.stop()
            cam.exec(CAM_SCRIPT)

            # 等摄像头初始化（ball_vision 会先稳定 2 s）并打印它的输出。
            deadline = time.time() + 8.0
            ready = False
            while time.time() < deadline:
                text = cam.read_stdout()
                if text:
                    print(text, end="")
                    if "HOST_STREAM_READY" in text:
                        ready = True
                        break
                time.sleep(0.05)
            if not ready:
                print("警告：没等到 HOST_STREAM_READY，检查摄像头 lib 是否完整，继续尝试。")

            if mode == "raw":
                cam.streaming(True, raw=True, resolution=size)
            else:
                cam.streaming(True)  # hybrid/jpeg 都是 JPEG 预览

            window = "OpenMV capture [%s] - s=save  q=quit" % mode
            cv2.namedWindow(window, cv2.WINDOW_NORMAL)
            cv2.resizeWindow(window, size[0] * 2, size[1] * 2)
            try:
                cv2.setWindowProperty(window, cv2.WND_PROP_TOPMOST, 1)
            except Exception:
                pass

            index = next_index(args.out)
            saved = 0
            last_bgr = None
            fps = 0.0
            fps_start = time.time()
            fps_frames = 0

            try:
                while True:
                    frame = cam.read_frame()
                    if frame is not None:
                        width = frame["width"]
                        height = frame["height"]
                        data = np.frombuffer(frame["data"], dtype=np.uint8)
                        if data.size == width * height * 3:
                            last_bgr = cv2.cvtColor(
                                data.reshape(height, width, 3),
                                cv2.COLOR_RGB2BGR,
                            )
                            fps_frames += 1
                            now = time.time()
                            if now - fps_start >= 1.0:
                                fps = fps_frames / (now - fps_start)
                                fps_start = now
                                fps_frames = 0
                            display = last_bgr.copy()
                            save_label = "raw" if mode in ("hybrid", "raw") else "jpeg"
                            cv2.putText(display,
                                        "s=save %s  q=quit  saved=%d  %.1f fps" % (
                                            save_label, saved, fps),
                                        (8, 24), cv2.FONT_HERSHEY_SIMPLEX,
                                        0.55, (0, 255, 0), 2)
                            cv2.putText(display, "Q12-240-15  11x8 corners",
                                        (8, 46), cv2.FONT_HERSHEY_SIMPLEX,
                                        0.45, (0, 255, 255), 1)
                            cv2.imshow(window, display)

                    key = cv2.waitKey(1) & 0xFF
                    if key in (ord("s"), ord("S")):
                        if last_bgr is None:
                            print("还没有收到画面，稍等再按 s。")
                        else:
                            image_to_save = last_bgr
                            if mode == "hybrid":
                                print("[capture] switching to raw ...")
                                raw = capture_raw(cam, size)
                                if raw is not None:
                                    image_to_save = raw
                                else:
                                    print("raw capture failed; saving JPEG preview frame")
                            path = os.path.join(args.out, "chess_%02d.bmp" % index)
                            if save_bmp(path, image_to_save):
                                print("[saved]", path)
                                saved += 1
                                index += 1
                            else:
                                print("[error] 保存失败:", path)
                    elif key in (ord("q"), ord("Q"), 27):
                        break
                    time.sleep(0.001)
            except KeyboardInterrupt:
                pass
            finally:
                try:
                    cam.streaming(False)
                except Exception:
                    pass
                try:
                    cam.stop()
                except Exception:
                    pass
                cv2.destroyAllWindows()
                print("共保存 %d 张到 %s" % (saved, args.out))
    except OMVException as err:
        print("OpenMV 连接/协议错误:", err)
        print("检查：OpenMV IDE 是否已断开？USB 是否稳定？固件是否 v5.x？")
        return 1
    except Exception as err:  # noqa: BLE001
        print("错误:", repr(err))
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
