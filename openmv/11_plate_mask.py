# -*- coding: utf-8 -*-
"""第 11 步：用二值化把"板面"抠出来，存成运行时掩膜。

为什么要它：摄像头画面没有去畸变，板子的边缘在原始图里是**弯的**，用单应算出来的
四边形只是近似。这里直接在原始图上实测板面轮廓，按行记录左右边界，运行时直接调用。

用法（OpenMV IDE）：
1. 把球拿开，灯光/机位保持和平时一样；
2. 运行本文件，3 秒倒计时后自动拍一帧；
3. 按 `PLATE_FIND_THRESHOLDS`（默认取暗色 L 0~55：台面 L≈27~37、桌面 70~90）
   逐像素判断明暗（等价于二值化；固件 5.0.1 的 get_pixel 对 x,y 分开传参报
   TypeError，所以用 get_statistics(roi=1x1) 取亮度），每一行取最长的连续"暗段"
   作为板面宽度，过滤噪点行、小范围中值平滑；
4. 轮廓写到 `PLATE_MASK_FILE`（/flash/plate_mask.txt）：
       # plate_mask 160x120
       y,x0,x1
   同时在画面上用绿点画出识别到的左右边界；
5. 运行时 `PLATE_MASK_SHAPE="file"`（默认）自动读这个文件，用预生成掩膜 + b_and 逐帧应用。

轮廓不对时：
- 先看绿点是不是贴着板子边缘；不是 → 调 `PLATE_FIND_THRESHOLDS`（换灯光后最常见）；
- 板面边缘有亮边被漏掉 → 可把阈值上限 55 调高一点（如 60），或把 EXPAND_PX 改大；
- 想回到标定四边形：`PLATE_MASK_SHAPE="polygon"`。
"""

import time

import ball_config as C
import ball_vision as v

COUNTDOWN_MS = 3000
MIN_RUN_RATIO = 0.35      # 行内暗段最短长度（相对最长暗段）——短于它当噪点丢掉
SMOOTH = 2                # 左右边界做 ±2 行的中值平滑
EXPAND_PX = 1             # 左右各外扩 1 px，盖住抗锯齿的边


def scan_spans(img):
    """逐行找板面（最长的连续"暗段"）→ [(y, x0, x1), ...]。

    用 get_statistics(roi=(x,y,1,1)).l_mean 取每个像素的 L，判断是否在
    PLATE_FIND_THRESHOLDS[0] 的 L 区间内（等价于二值化，但不建二值图——
    固件 5.0.1 的 get_pixel(x, y, False) 会报 TypeError: object 'int' isn't
    a tuple or list）。一次工具运行扫描约 w*h 个点，QQVGA 很快、QVGA 稍慢，可接受。
    """
    w = img.width()
    h = img.height()
    l_lo = int(C.PLATE_FIND_THRESHOLDS[0][0])
    l_hi = int(C.PLATE_FIND_THRESHOLDS[0][1])

    raw = []
    longest = 0
    for y in range(h):
        best_len = 0
        best_x0 = -1
        best_x1 = -1
        run_start = -1
        for x in range(w):
            l = img.get_statistics(roi=(x, y, 1, 1)).l_mean
            if l_lo <= l <= l_hi:
                if run_start < 0:
                    run_start = x
            else:
                if run_start >= 0:
                    run = x - run_start
                    if run > best_len:
                        best_len = run
                        best_x0 = run_start
                        best_x1 = x - 1
                    run_start = -1
        if run_start >= 0:
            run = w - run_start
            if run > best_len:
                best_len = run
                best_x0 = run_start
                best_x1 = w - 1
        if best_len <= 0:
            continue
        raw.append((y, best_x0, best_x1))
        if best_len > longest:
            longest = best_len

    if not raw or longest <= 0:
        return []

    min_len = longest * MIN_RUN_RATIO
    rows = [r for r in raw if (r[2] - r[1] + 1) >= min_len]

    # 中值平滑（避免个别行被反光/噪点带偏）
    n = len(rows)
    smoothed = []
    for i in range(n):
        a = i - SMOOTH
        if a < 0:
            a = 0
        b = i + SMOOTH + 1
        if b > n:
            b = n
        x0s = sorted(r[1] for r in rows[a:b])
        x1s = sorted(r[2] for r in rows[a:b])
        smoothed.append((rows[i][0], x0s[(b - a) // 2], x1s[(b - a) // 2]))

    spans = []
    for (y, x0, x1) in smoothed:
        x0 -= EXPAND_PX
        x1 += EXPAND_PX
        if x0 < 0:
            x0 = 0
        if x1 > w - 1:
            x1 = w - 1
        spans.append((y, x0, x1))
    return spans


def save_spans(spans, w, h, path):
    lines = ["# plate_mask %dx%d" % (w, h)]
    for (y, x0, x1) in spans:
        lines.append("%d,%d,%d" % (y, x0, x1))
    handle = open(path, "w")
    try:
        handle.write("\n".join(lines) + "\n")
    finally:
        handle.close()


def draw_spans(img, spans, color=(0, 255, 0)):
    for (y, x0, x1) in spans:
        img.draw_rectangle((x0, y, 1, 1), color=color, fill=True)
        img.draw_rectangle((x1, y, 1, 1), color=color, fill=True)


def main():
    cam = v.init_camera()
    print("[11] plate mask: take the ball away; capturing in %d s" % (COUNTDOWN_MS // 1000))

    start = time.ticks_ms()
    while True:
        img = cam.snapshot()
        left = COUNTDOWN_MS - time.ticks_diff(time.ticks_ms(), start)
        if left <= 0:
            break
        img.draw_string((6, 6), "clear plate: %d" % (left // 1000 + 1),
                        color=(255, 255, 255))

    img = cam.snapshot()
    w = img.width()
    h = img.height()
    spans = scan_spans(img)

    if not spans:
        print("[11] FAILED: no dark plate region found")
        print("[11] tune PLATE_FIND_THRESHOLDS in ball_config.py and run again")
        return

    tops = [s[1] for s in spans]
    bots = [s[2] for s in spans]
    print("[11] %dx%d: rows=%d  top row width=%d  bottom row width=%d"
          % (w, h, len(spans), spans[0][2] - spans[0][1] + 1,
             spans[-1][2] - spans[-1][1] + 1))
    print("[11] width range: %d .. %d px"
          % (min(bots[i] - tops[i] + 1 for i in range(len(spans))),
             max(bots[i] - tops[i] + 1 for i in range(len(spans)))))

    try:
        save_spans(spans, w, h, C.PLATE_MASK_FILE)
        print("[11] saved:", C.PLATE_MASK_FILE)
    except Exception as err:
        print("[11] save failed:", err)

    # 预览：绿点 = 识别到的左右边界；保持 3 秒，方便在 IDE 里看
    draw_spans(img, spans)
    print("[11] check the green outline in the frame buffer; then run 03/05")
    end = time.ticks_ms()
    while time.ticks_diff(time.ticks_ms(), end) < 3000:
        frame = cam.snapshot()
        draw_spans(frame, spans)


main()
