# -*- coding: utf-8 -*-
"""OpenCV 读写图片的 Unicode 路径封装。

Windows 上 cv2.imread/imwrite 对中文路径经常失败；用 imdecode/imencode
先转成内存字节，再用 numpy 读写文件即可绕开。
"""

import os

import numpy as np

try:
    import cv2
except ImportError:
    cv2 = None


def imread_unicode(path, flags=None):
    if cv2 is None:
        raise RuntimeError("需要 OpenCV")
    if flags is None:
        flags = cv2.IMREAD_COLOR
    data = np.fromfile(path, dtype=np.uint8)
    if data.size == 0:
        return None
    return cv2.imdecode(data, flags)


def imwrite_unicode(path, image):
    if cv2 is None:
        raise RuntimeError("需要 OpenCV")
    ext = os.path.splitext(path)[1]
    if not ext:
        ext = ".png"
    ok, buffer = cv2.imencode(ext, image)
    if not ok:
        return False
    buffer.tofile(path)
    return True
