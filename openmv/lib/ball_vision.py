# -*- coding: utf-8 -*-
"""相机初始化、候选筛选和画面绘制（OpenMV 固件 v5.x，import csi）。

上机前把本目录（lib）整体复制到 OpenMV 的 U 盘根目录：
- 没有 SD 卡：/flash/lib
- 有 SD 卡：/sdcard/lib（启动目录会切到 SD 卡）
"""

import csi

try:
    import omv
except Exception:
    omv = None

import ball_config as C
import ball_core as core
import coord_transform as ct

_FRAMESIZES = {
    "QQVGA": csi.QQVGA,
    "QVGA": csi.QVGA,
    "VGA": csi.VGA,
}

_PIXFORMATS = {
    "RGB565": csi.RGB565,
    "GRAYSCALE": csi.GRAYSCALE,
}


def init_camera():
    """初始化并锁定相机，返回 csi.CSI 对象。"""
    cam = csi.CSI()
    cam.reset()
    cam.pixformat(_PIXFORMATS[C.PIXFORMAT])
    cam.framesize(_FRAMESIZES[C.FRAMESIZE])
    try:
        cam.framebuffers(C.FRAMEBUFFERS)
    except Exception:
        # 个别固件/内存状态下不支持多缓冲，保持默认即可。
        pass

    # 亮度/对比度/饱和度：**必须在自动曝光收敛之前**设置。
    # 实测（H7 Plus 固件 5.0.1）：在 AE 已收敛、但还没锁定曝光时调用
    # `cam.saturation(0)`，画面会直接过曝——mean 47 -> 96、min 13 -> 80，
    # 整个画面几乎全白（01 不走 lib 所以看不出来，05 一进 init_camera 就白）。
    # 另外 0 本来就是这几项的默认值，所以为 0 时直接跳过，不做无效调用。
    for attr, method in (("BRIGHTNESS", "brightness"),
                         ("CONTRAST", "contrast"),
                         ("SATURATION", "saturation")):
        value = getattr(C, attr, None)
        if not value:          # None 或 0 都跳过
            continue
        try:
            getattr(cam, method)(int(value))
        except Exception as e:
            print("[CAM] %s skipped:" % attr.lower(), e)

    # 先让自动曝光/增益/白平衡收敛（此时 bcs 已经生效）；这一帧会被丢弃。
    cam.snapshot(time=C.SETTLE_MS)

    if C.LOCK_GAIN:
        gain = float(getattr(C, "GAIN_DB", 0.0) or 0.0)
        try:
            if gain > 0.0:
                # 固定增益：让每次开机的成像条件一致，阈值才有可比性
                cam.auto_gain(False, gain_db=gain)
            else:
                cam.auto_gain(False)
        except Exception as e:
            print("[CAM] gain lock skipped:", e)
    if C.LOCK_WHITEBAL:
        wb = getattr(C, "WB_GAIN_DB", None)
        try:
            if wb is None:
                cam.auto_whitebal(False)
            else:
                cam.auto_whitebal(
                    False, rgb_gain_db=tuple(float(v) for v in wb))
        except Exception as e:
            print("[CAM] whitebal lock skipped:", e)
            try:
                cam.auto_whitebal(False)
            except Exception:
                pass

    # 08_camera_tune.py 的亮度/对比度/饱和度已在上面（收敛之前）处理，
    # 这里不能再调用一次——在 AE 收敛后调用 saturation() 会导致过曝。
    if C.LOCK_EXPOSURE:
        exposure = C.EXPOSURE_US
        if exposure <= 0:
            try:
                exposure = cam.exposure_us()
            except Exception:
                exposure = 0
        if exposure > 0:
            try:
                cam.auto_exposure(False, exposure_us=exposure)
            except Exception as e:
                # 锁定失败不致命：继续用自动曝光，打印出来提示重跑。
                print("[CAM] exposure lock skipped:", e)

    if omv is not None and not is_h7_plus():
        print("[CAM] WARNING: board is not H7 Plus:", board_name(), board_id())
        print("[CAM] check firmware OPENMV4P (wrong firmware -> green/purple image)")
    return cam


def board_name():
    try:
        return str(omv.board_type())
    except Exception:
        return "unknown"


def board_id():
    try:
        return str(omv.board_id())
    except Exception:
        return "unknown"


def is_h7_plus():
    # board_type() 在 H7 Plus 上也可能返回 "H7"；
    # 部分固件的 board_id() 返回十六进制 ID（本机看到 "393439333033510700390032"），
    # 里面没有型号字符串，无法据此区分 H7 / H7 Plus。
    text = (board_name() + " " + board_id()).upper()
    if ("H7 PLUS" in text) or ("4P" in text) or ("OPENMV4P" in text):
        return True
    # 认不出型号时不误报：H7 系列都算通过，避免每次启动都刷假警告。
    # 真要确认板型，看 IDE 状态栏或 print(omv.board_id()) 的完整输出。
    return board_name().upper().startswith("H7")


def camera_info(cam):
    """返回一行相机信息，便于串口日志。"""
    try:
        cid = cam.cid()
    except Exception:
        cid = 0
    try:
        exposure = cam.exposure_us()
    except Exception:
        exposure = -1
    try:
        gain = cam.gain_db()
    except Exception:
        gain = -1.0
    try:
        wb = cam.rgb_gain_db()
    except Exception:
        wb = None
    try:
        bcs = (cam.brightness(), cam.contrast(), cam.saturation())
    except Exception:
        bcs = None
    return "board=%s cid=0x%X %dx%d %s exposure=%sus gain=%.1fdB wb=%s bcs=%s" % (
        board_name(), cid, cam.width(), cam.height(), C.FRAMESIZE,
        exposure, gain, wb, bcs)


_plate_rect_cache = None
_plate_rect_key = None


_plate_poly_cache = None
_plate_poly_key = None


def plate_polygon(iw, ih):
    """平台 ±PLATE_MM 的四角在**原始图像**里的像素位置（左上→右上→右下→左下）。

    这就是摄像头拍到的板子形状（矩形板经过透视后的四边形）。返回 None 表示
    没标定 / PLATE_MM<=0，调用方应退回矩形掩膜。
    """
    global _plate_poly_cache, _plate_poly_key

    mm = float(getattr(C, "PLATE_MM", 0.0) or 0.0)
    if mm <= 0.0 or not ct.is_ready():
        return None
    key = (str(getattr(C, "FRAMESIZE", "")), int(iw), int(ih), mm)
    if _plate_poly_cache is not None and _plate_poly_key == key:
        return _plate_poly_cache

    pts = []
    for (x, y) in ((-mm, -mm), (mm, -mm), (mm, mm), (-mm, mm)):
        p = ct.platform_to_pixel(x, y)
        if p is None:
            return None
        pts.append((float(p[0]), float(p[1])))
    _plate_poly_cache = pts
    _plate_poly_key = key
    print("[VIS] plate polygon from PLATE_MM=%.0f: %s"
          % (mm, [(round(p[0], 1), round(p[1], 1)) for p in pts]))
    return _plate_poly_cache


_span_mask_cache = None
_span_mask_key = None


def _rows_mask(img, spans):
    """按行跨度 spans=[(y, xl, xr), ...] 生成掩膜：内部白（全 1）、外部黑。

    只生成一次并缓存；每帧只需 `img.b_and(mask)`（C 代码，很快）。
    生成方式：每行画一条白色的 1px 高的矩形——只做一次，行数 120/240/480，
    在第一次调用时完成。任意形状（弯的边、缺口）都能表示。
    """
    global _span_mask_cache, _span_mask_key

    spans = list(spans)
    iw = img.width()
    ih = img.height()
    n = len(spans)
    key = (iw, ih, str(getattr(C, "FRAMESIZE", "")), n,
           spans[0] if n else None,
           spans[n // 2] if n else None,
           spans[-1] if n else None)
    if _span_mask_cache is not None and _span_mask_key == key:
        return _span_mask_cache

    try:
        mask = img.copy()
        mask.clear()
    except Exception as err:
        print("[VIS] mask: copy/clear failed:", err)
        return None

    white = (255, 255, 255)
    for (y, xl, xr) in spans:
        if y < 0 or y >= ih:
            continue
        if xl < 0:
            xl = 0
        if xr > iw - 1:
            xr = iw - 1
        if xr >= xl:
            try:
                mask.draw_rectangle((xl, y, xr - xl + 1, 1),
                                    color=white, fill=True)
            except Exception as err:
                print("[VIS] mask: draw failed:", err)
                return None

    _span_mask_cache = mask
    _span_mask_key = key
    return _span_mask_cache


def _polygon_mask(img, pts):
    """把标定四边形转成行跨度后交给 _rows_mask（旧的多边形掩膜路径）。"""
    return _rows_mask(img, ct.polygon_spans(pts, img.height()))


_plate_file_cache = None
_plate_file_key = None
_plate_file_warned = False


def plate_spans_from_file(iw, ih):
    """读 PLATE_MASK_FILE（由 11_plate_mask.py 生成），返回 [(y, xl, xr)]。

    文件格式：
        # plate_mask 160x120
        y,x0,x1
    分辨率与当前不同时按比例缩放（和 K/H 的挡位换算一致）。
    文件不存在/格式不对返回 None（调用方退回标定四边形）。
    """
    global _plate_file_cache, _plate_file_key, _plate_file_warned

    path = str(getattr(C, "PLATE_MASK_FILE", "") or "")
    if not path:
        return None
    key = (path, int(iw), int(ih))
    if _plate_file_cache is not None and _plate_file_key == key:
        return _plate_file_cache

    try:
        handle = open(path, "r")
        lines = handle.readlines()
        handle.close()
    except Exception:
        if not _plate_file_warned:
            _plate_file_warned = True
            print("[VIS] plate mask file not found:", path, "-> fallback")
        return None

    sw = 0
    sh = 0
    spans = []
    for line in lines:
        line = line.strip()
        if not line:
            continue
        if line[0] == "#":
            try:
                tok = line.split()[-1]
                a, b = tok.split("x")
                sw = int(a)
                sh = int(b)
            except Exception:
                pass
            continue
        parts = line.split(",")
        if len(parts) < 3:
            continue
        try:
            spans.append((int(parts[0]), int(parts[1]), int(parts[2])))
        except Exception:
            continue
    if not spans or sw <= 0 or sh <= 0:
        return None
    spans.sort()

    if sw != iw or sh != ih:
        sx = float(iw) / float(sw)
        sy = float(ih) / float(sh)
        merged = {}
        for (y, x0, x1) in spans:
            ny = int(round(y * sy))
            if ny < 0 or ny >= ih:
                continue
            n0 = int(round(x0 * sx))
            n1 = int(round(x1 * sx))
            if n0 < 0:
                n0 = 0
            if n1 > iw - 1:
                n1 = iw - 1
            if n1 < n0:
                continue
            cur = merged.get(ny)
            if cur is None:
                merged[ny] = (n0, n1)
            else:
                merged[ny] = (min(cur[0], n0), max(cur[1], n1))
        spans = [(ny, v[0], v[1]) for ny, v in sorted(merged.items())]

    _plate_file_cache = spans
    _plate_file_key = key
    print("[VIS] plate mask file:", path, "rows=%d" % len(spans),
          "(file %dx%d -> %dx%d)" % (sw, sh, iw, ih))
    return spans


def plate_rect(iw, ih):
    """返回台面掩膜/候选过滤用的像素矩形 (x, y, w, h)。

    两种来源：
    - `PLATE_MM > 0` 且已标定：按平台 ±PLATE_MM 的四角**自动算出**包围矩形，
      跟着标定走，重标九点或挪相机后不需要手工改像素值；
    - 否则用固定的 `PLATE_PIXELS`（老办法，机位变了要重量）。

    结果缓存（一次运行内标定不会变），避免每帧都做 4 次 H 反算。
    """
    global _plate_rect_cache, _plate_rect_key

    mm = float(getattr(C, "PLATE_MM", 0.0) or 0.0)
    if mm <= 0.0 or not ct.is_ready():
        return getattr(C, "PLATE_PIXELS", None)
    key = (str(getattr(C, "FRAMESIZE", "")), int(iw), int(ih))
    if _plate_rect_cache is not None and _plate_rect_key == key:
        return _plate_rect_cache

    pts = []
    for (x, y) in ((-mm, -mm), (mm, -mm), (mm, mm), (-mm, mm)):
        p = ct.platform_to_pixel(x, y)
        if p is None:
            return getattr(C, "PLATE_PIXELS", None)
        pts.append(p)
    us = [p[0] for p in pts]
    vs = [p[1] for p in pts]
    x0 = int(max(0.0, min(us)))
    y0 = int(max(0.0, min(vs)))
    x1 = int(min(float(iw - 1), max(us)))
    y1 = int(min(float(ih - 1), max(vs)))
    if x1 <= x0 or y1 <= y0:
        return getattr(C, "PLATE_PIXELS", None)

    _plate_rect_cache = (x0, y0, x1 - x0 + 1, y1 - y0 + 1)
    _plate_rect_key = key
    print("[VIS] plate rect from PLATE_MM=%.0f: %s" % (mm, _plate_rect_cache))
    return _plate_rect_cache


def mask_plate(img):
    """把台面**形状以外**的像素涂黑：等效于"裁剪画面"，但不动传感器窗口。

    为什么不直接用 csi.window() 真裁剪：那会改变视场和主点，
    等于把已经标好的内参 K 和单应 H 全部作废。涂黑则一个坐标都不动。

    涂黑之后：桌面、手、白纸、画面四角的亮斑在**分割阶段**就不存在了，
    不再是"先检出再过滤"，也不会出现亮块和球 merge 到一起的情况。

    形状由 `PLATE_MASK_SHAPE` 决定：
    - "file"（默认）：读 11_plate_mask.py 生成的 `PLATE_MASK_FILE`——二值化
      实测的板面轮廓（弯边也能贴合），逐行跨度 → 预生成掩膜 → b_and；
    - "polygon"：按平台 ±PLATE_MM 四角组成的四边形（未去畸变时边缘是弯的，
      只是近似）；
    - "rect"：外接矩形（旧行为）。
    文件/标定缺失或接口不支持时自动逐级回退到矩形填充。
    """
    if not bool(getattr(C, "PLATE_MASK", True)):
        return
    iw = img.width()
    ih = img.height()

    shape = str(getattr(C, "PLATE_MASK_SHAPE", "file")).lower()
    if shape in ("file", "auto"):
        spans = plate_spans_from_file(iw, ih)
        if spans:
            mask = _rows_mask(img, spans)
            if mask is not None:
                try:
                    img.b_and(mask)
                    return
                except Exception as err:
                    print("[VIS] b_and failed, fallback:", err)
    if shape in ("file", "auto", "polygon"):
        pts = plate_polygon(iw, ih)
        if pts is not None:
            mask = _polygon_mask(img, pts)
            if mask is not None:
                try:
                    img.b_and(mask)
                    return
                except Exception as err:
                    print("[VIS] b_and failed, fallback rect:", err)

    rect = plate_rect(iw, ih)
    if not rect:
        return

    x0, y0, w, h = rect
    x1 = x0 + w
    y1 = y0 + h
    if x1 > iw:
        x1 = iw
        w = x1 - x0
    if y1 > ih:
        y1 = ih
        h = y1 - y0
    if w <= 0 or h <= 0:
        return

    black = (0, 0, 0)
    if x0 > 0:
        _fill_rect(img, (0, 0, x0, ih), black)
    if x1 < iw:
        _fill_rect(img, (x1, 0, iw - x1, ih), black)
    if y0 > 0:
        _fill_rect(img, (x0, 0, w, y0), black)
    if y1 < ih:
        _fill_rect(img, (x0, y1, w, ih - y1), black)


_mask_style = None


def _fill_rect(img, rect, color):
    """用黑色矩形覆盖。不同固件对 draw_rectangle 的 fill 支持不一样，
    这里按顺序试几种写法，第一次成功后记住（_mask_style），避免每帧都试错。
    """
    global _mask_style
    if _mask_style == "none":
        return False
    styles = ("fill", "mask_rect", "thickness0") if _mask_style is None else (_mask_style,)
    for style in styles:
        try:
            if style == "fill":
                img.draw_rectangle(rect, color=color, fill=True)
            elif style == "mask_rect":
                img.mask_rectangle(rect[0], rect[1], rect[2], rect[3], color=color)
            else:
                img.draw_rectangle(rect, color=color, thickness=0)
            if _mask_style is None:
                _mask_style = style
                print("[VIS] plate mask style:", style)
            return True
        except Exception:
            continue
    if _mask_style is None:
        print("[VIS] WARNING: cannot fill rectangles, plate mask disabled")
        _mask_style = "none"
    return False


def find_candidates(img, loose=False):
    """颜色分割后用形状条件筛出像球的候选列表。

    标定完成后还会用平台边界做一次"优先排序"（不是硬丢弃）：
    - 只要界内（球心落在 PLATFORM_* 之内）有候选，就只返回界内的，
      这样画面四角的亮斑/白纸/手就不会靠面积把球挤掉
      （实测见过 1309 px 的假目标 vs 95 px 的球）；
    - 界内一个候选都没有时，退回返回全部候选——球滚到台面边上、暂时越界时
      仍然能看见框（此时 mm_ok=0），不会因为这道过滤把球整个丢掉。
    """
    kwargs = {
        "pixels_threshold": C.MIN_PIXELS,
        "area_threshold": C.MIN_PIXELS,
        "merge": True,
        "margin": C.MERGE_MARGIN,
        # 步长=1：默认 x_stride=2 每两列才采一个点，QQVGA 球只有 6~7px，
        # 质心/长宽比会被量化（改见 ball_config.BLOB_X_STRIDE 注释）
        "x_stride": int(getattr(C, "BLOB_X_STRIDE", 2)),
        "y_stride": int(getattr(C, "BLOB_Y_STRIDE", 1)),
    }
    if C.ROI:
        kwargs["roi"] = C.ROI

    # 把台面以外涂黑（等效于"裁剪画面"，但不动传感器窗口：
    # 内参 K、单应 H、所有像素坐标都不变，标定完全不用重做）。
    mask_plate(img)

    use_platform = bool(getattr(C, "REQUIRE_PLATFORM", True)) and ct.is_ready()

    blobs = img.find_blobs(C.THRESHOLDS, **kwargs)

    good = []
    for blob in blobs:
        if core.is_ball_like(blob, C, loose):
            good.append(blob)

    if not good:
        return good

    prect = plate_rect(img.width(), img.height())

    def _in_plate(blob):
        """候选中心是否在台面上（像素矩形 + mm 边界，两个都过才算）。"""
        rect = prect
        if rect:
            x0, y0, w, h = rect
            if not (x0 <= blob.cx <= x0 + w and y0 <= blob.cy <= y0 + h):
                return False
        if use_platform:
            return ct.pixel_to_platform(blob.cx, blob.cy)[2]
        return True

    inside = []
    outside = []
    for blob in good:
        (inside if _in_plate(blob) else outside).append(blob)

    if bool(getattr(C, "DEBUG_CANDIDATES", False)):
        _debug_dump(good, inside)

    if inside or not use_platform:
        return inside if inside else good

    # 界内没有候选：退回旧行为，别把球也一起丢掉
    return outside


_dbg_counter = 0


def _debug_dump(good, inside):
    """DEBUG_CANDIDATES=True 时，每 10 帧打印一次候选清单，用来查"哪个候选被谁吃掉"。

    输出形如：
        [VIS] n=2 kept=1 | (96,41) a=95 round=0.91 den=0.78 IN
                          | (19,220) a=1309 round=0.73 den=0.61 OUT
    """
    global _dbg_counter
    _dbg_counter += 1
    if _dbg_counter % 10:
        return
    parts = []
    for b in good:
        on = b in inside
        try:
            rnd = float(b.roundness)
            den = float(b.density)
        except Exception:
            rnd = den = -1.0
        parts.append("(%d,%d) a=%d round=%.2f den=%.2f %s"
                     % (b.cx, b.cy, b.pixels, rnd, den, "IN" if on else "OUT"))
    print("[VIS] n=%d kept=%d | %s" % (len(good), len(inside), " | ".join(parts)))


def draw_candidate(img, blob, color=(0, 128, 255)):
    """画候选框（蓝色细框），用于调试。"""
    img.draw_rectangle(blob.rect, color=color, thickness=1)


def draw_target(img, x, y, valid, lost):
    """画跟踪点：绿=测量/有效，黄=外推，红=失效。"""
    if not valid:
        color = (255, 0, 0)
    elif lost > 0:
        color = (255, 255, 0)
    else:
        color = (0, 255, 0)
    img.draw_cross((int(x), int(y)), color=color, size=8, thickness=2)


def draw_status(img, text):
    """左上角状态文字。"""
    img.draw_string((6, 6), text, color=(255, 255, 255))
