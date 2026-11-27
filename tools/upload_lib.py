#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""把 openmv/lib 通过 USB 协议写进摄像头 /flash/lib（不用 U 盘拷贝）。

为什么要它：
- 摄像头和 Windows 同时挂载同一个 FAT 时，往 E: 拷贝可能丢文件/缓存不一致；
- 这个工具让**摄像头自己**写 /flash/lib，宿主机不写盘，避免这种问题。

用法：
1. 摄像头插好，OpenMV IDE 断开连接；
2. 运行：
       D:\\anaconda3\\envs\\jidian\\python.exe tools\\upload_lib.py
3. 如果最后 CHECK 失败，拔插一次摄像头再跑 host_capture。

脱机自动运行（上电就跑识别程序）：
       ... tools\\upload_lib.py --with-main
   它会把 openmv\\main.py 写到 /flash/main.py；之后拔插摄像头（冷启动）
   就会自动执行 ball_app.run(send_uart=True)，不需要 IDE。

   想取消自动运行：
       ... tools\\upload_lib.py --remove-main
   （删掉 /flash/main.py 后，复位只会进 REPL。）

注意：摄像头必须正常启动（不是 DFU/引导模式）。
"""

import argparse
import glob
import os
import sys
import time

from openmv import Camera

from host_capture import find_port

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LIB = os.path.join(ROOT, "openmv", "lib")
MAIN_PY = os.path.join(ROOT, "openmv", "main.py")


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


def _write(cam, target, content):
    script = (
        "import os\n"
        "d = %r\n"
        "try:\n"
        "    os.mkdir(d)\n"
        "except OSError:\n"
        "    pass\n"
        "f = open(%r, 'w')\n"
        "f.write(%r)\n"
        "f.close()\n"
        "print('WROTE')\n"
    ) % (os.path.dirname(target), target, content)
    cam.exec(script)
    return "WROTE" in wait_for(cam, "WROTE")


def _verify(cam, target, expect_chars):
    """读回文件并 compile 一遍。

    摄像头写 flash 偶尔会写半截（本项目已发生多次），
    只比对"字数"不够，必须让摄像头自己 compile 一次，
    才能确认没有语法错误（半截文件通常报 SyntaxError 在最后一行）。
    """
    script = (
        "src = open(%r).read()\n"
        "print('VERIFY_N', len(src))\n"
        "try:\n"
        "    compile(src, %r, 'exec')\n"
        "    print('COMPILE_OK')\n"
        "except Exception as e:\n"
        "    print('COMPILE_FAIL', e)\n"
    ) % (target, target)
    cam.exec(script)
    out = ""
    deadline = time.time() + 6.0
    while time.time() < deadline:
        chunk = cam.read_stdout()
        if chunk:
            out += chunk
            if "COMPILE_OK" in out or "COMPILE_FAIL" in out:
                break
        time.sleep(0.02)

    got = None
    for line in out.splitlines():
        line = line.strip()
        if line.startswith("VERIFY_N"):
            try:
                got = int(line.split()[1])
            except Exception:
                got = None
    ok_compile = "COMPILE_OK" in out
    # 以 compile 结果为准：截断/坏块几乎一定会让 compile 失败；
    # 字数只是辅助，读不到时（串口偶尔丢行）不判失败。
    ok_size = (got is None) or (got == expect_chars)
    if got is not None and got != expect_chars:
        print("        verify: 字数 %d != 期望 %d" % (got, expect_chars))
    if not ok_compile:
        msg = [l.strip() for l in out.splitlines() if "COMPILE_FAIL" in l]
        print("        verify: compile 失败 %s" % (msg[0] if msg else out[-120:]))
    return ok_size and ok_compile


def _remove(cam, target):
    script = (
        "import os\n"
        "try:\n"
        "    os.remove(%r)\n"
        "except Exception:\n"
        "    pass\n"
        "print('RM_OK')\n" % target)
    cam.exec(script)
    return "RM_OK" in wait_for(cam, "RM_OK", timeout=3.0)


def _write_verified(cam, target, content, tries=3):
    """写 + 校验，失败就"删掉再写"（最多 tries 次）。

    只重写不够：如果上一次写坏的是某个物理扇区，原地覆盖可能还落回同一块，
    读出来照样 EIO。先 os.remove 再写，让文件系统重新分配。
    """
    for attempt in range(1, tries + 1):
        if attempt > 1:
            _remove(cam, target)
        if not _write(cam, target, content):
            print("        write 失败（第 %d 次）" % attempt)
            continue
        if _verify(cam, target, len(content)):
            return True
        print("        第 %d 次写入不完整，删掉重写" % attempt)
    return False


def main():
    parser = argparse.ArgumentParser(description="把 openmv/lib 写进摄像头 /flash/lib")
    parser.add_argument("--with-main", action="store_true",
                        help="同时把 openmv/main.py 写到 /flash/main.py（脱机自动运行）")
    parser.add_argument("--remove-main", action="store_true",
                        help="删除 /flash/main.py（取消脱机自动运行）")
    args = parser.parse_args()

    port = find_port()
    if not port:
        print("没有找到 OpenMV 串口。摄像头插好、IDE 断开后重试。")
        return 1

    files = sorted(glob.glob(os.path.join(LIB, "*.py")))
    if not files:
        print("本地没有 lib 文件：", LIB)
        return 1

    print("port:", port)
    print("local lib:", LIB)
    print("upload via camera-side writes (no U-disk copy)")

    failed = []
    with Camera(port) as cam:
        cam.stop()
        for path in files:
            name = os.path.basename(path)
            with open(path, "r", encoding="utf-8") as handle:
                content = handle.read()
            ok = _write_verified(cam, "/flash/lib/" + name, content)
            print("  %-22s %s" % (name, "OK" if ok else "FAILED"))
            if not ok:
                failed.append(name)

        if args.with_main:
            if not os.path.exists(MAIN_PY):
                print("找不到", MAIN_PY)
            else:
                with open(MAIN_PY, "r", encoding="utf-8") as handle:
                    content = handle.read()
                ok = _write_verified(cam, "/flash/main.py", content)
                print("  %-22s %s" % ("main.py", "OK" if ok else "FAILED"))
                if ok:
                    print("  -> 拔插摄像头（冷启动）后会自动运行 ball_app")
                else:
                    failed.append("main.py")

        if args.remove_main:
            cam.exec(
                "import os\n"
                "try:\n"
                "    os.remove('/flash/main.py')\n"
                "    print('REMOVED')\n"
                "except OSError:\n"
                "    print('NOFILE')\n")
            out = wait_for(cam, "REMOVED") 
            if "REMOVED" not in out:
                out += wait_for(cam, "NOFILE", timeout=1.0)
            print("  main.py:", "已删除" if "REMOVED" in out else "本来就没有")

        cam.exec("import ball_config, ball_vision\nprint('CHECK_OK')\n")
        output = wait_for(cam, "CHECK_OK")
        if "CHECK_OK" in output:
            print("check: OK（摄像头已能 import ball_config / ball_vision）")
        else:
            print("check: FAILED；请拔插摄像头后再运行 host_capture")
            print(output)

    if failed:
        print("以下文件写入不完整（已重试 3 次）：", ", ".join(failed))
        print("处理：拔插摄像头后重跑本工具；仍失败就检查 USB 线/换口。")
        print("done (with failures)")
        return 1

    print("done")
    return 0


if __name__ == "__main__":
    sys.exit(main())
