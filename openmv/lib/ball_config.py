# -*- coding: utf-8 -*-
"""小球识别参数（唯一参数入口）。

只改这个文件里的数字，不要改 03/04 的业务代码。
本工程面向 OpenMV 固件 v5.x（import csi），白色/浅色小球：
阈值以 L 通道为主，A/B 放宽；重点是锁曝光、防过曝和反光。
"""

# ---------------- 相机 ----------------
PIXFORMAT = "RGB565"       # "RGB565"（彩色，默认）或 "GRAYSCALE"
# ---------------- 分辨率挡位（调试时改这一行） ----------------
# "QQVGA" = 160x120（最快，约 4 倍像素量省掉）
# "QVGA"  = 320x240（默认，标定基准）
# "VGA"   = 640x480（最清，帧率最低）
# 切换时 CAMERA_MATRIX / HOMOGRAPHY / 像素门槛会自动按比例换算（见文件末尾
# use_resolution；标定值本身固定以 CALIB_BASE_SIZE=320x240 为基准，不用重标）。
# 某个脚本里临时换挡位：在该脚本开头写  C.use_resolution("QQVGA")
RESOLUTION = "QQVGA"
# 帧缓冲数：**必须 >= 2 才能边采集边处理**。
# 实测（2026-12-18）：裸 snapshot 循环 QQVGA/QVGA 都 46.6 fps，
# 但加上 find_candidates（仅 3~5 ms）就掉到 23.5 fps（正好一半）——
# 因为只有 1 个缓冲时，识别期间传感器不能写下一帧，每帧都白等一个周期。
# 改成 2 后传感器可以往另一个缓冲写，帧率应接近 40+ fps。
# 内存：QVGA 每帧 150 KB，2 帧约 300 KB；VGA 每帧 614 KB（2 帧 1.2 MB，可能不够）。
FRAMEBUFFERS = 2
SETTLE_MS = 2000           # 上电后等自动曝光/增益/白平衡收敛的时间
LOCK_GAIN = True
LOCK_WHITEBAL = True
LOCK_EXPOSURE = True
# 曝光/增益：0 = 开机读当前值后锁定。这是 08_camera_tune.py 调参**之前**的原始行为，
# 2026-11-27 已按要求回退（调参时曾改成 10000 us / 6.0 dB）。
EXPOSURE_US = 0            # >0：直接写固定曝光；0：读当前值后锁定
# 增益同理：0 = 读到当前值后锁定。
# 代价：每次开机的成像条件会跟着当时的灯光走（实测两次开机 13.1 / 13.5 dB），
# 同一阈值跨次开机不完全可比。要复现性时再把 01/03 打印的 exposure/gain 填成固定值。
GAIN_DB = 0.0              # >0：直接写固定增益(dB)；0：读到当前值后锁定

# 相机手动参数（08_camera_tune.py 调整，tools/apply_camera_settings.py 写回）
# 说明：以下几项在调参前后**数值相同**（都是默认值），所以这次回退不受影响。
# WB_GAIN_DB：None = 锁定开机时的白平衡；或 (r_db, g_db, b_db) 固定白平衡。
# BRIGHTNESS / CONTRAST / SATURATION：OV5640 通常取 -3..3，0 为默认。
WB_GAIN_DB = None
BRIGHTNESS = 0
CONTRAST = 0
SATURATION = 0

# ---------------- 识别（白色球） ----------------
# 先跑 02_threshold_probe.py，把它打印的 THRESHOLDS 复制到下面这一行。
# 格式：[(L_min, L_max, A_min, A_max, B_min, B_max)]，可写多组做多色。
#
# 实测（calib/grid/chess_05..10，QVGA，当前灯光）：
#   球是**过曝**的：球芯 53%~85% 的像素削顶在 L=100（中位数就是 100），
#   背光那一侧掉到 L≈48~56、b 到 -18。所以 L_min 定多高，决定"灯一暗还能不能识别"：
#     L_min=82 -> 只留 18 个单位的余量，光照稍降球就出界（实际就是这样丢球的）；
#     L_min=50 -> 留 50 个单位的余量，实测 6/6 检出、球面积还大 10~25 px（形状更完整）。
#   台面 L 只有 27~37，离 50 还有 13 的余量，所以放到 50 是安全的。
# a/b 的作用是**排桌面**，不是排台面：桌面木纹 a≈+6（95% 到 +15）、b≈+5，
#   球 a≈0、b≈0。所以 a_max 必须收在 +4 附近——之前放到 8 等于把桌面放进来了。
# 2026-12-18：有了板面掩膜（背景已涂黑）后，不必再靠 L_min 挡桌面，把它从 70 降到 65。
# 2026-12-22 换环境后实测：球 L 均值 65（最高 100）、B 范围 0~11，所以再降到
#   L_min=45、B_max=15，让球块更完整、质心更稳；台面 L 约 17~29，L_min=45 仍安全。
#   仍以 02_threshold_probe.py 采样为准；若出现误检（台面反光/亮条），先回调 L_min 或收紧 B_max。
#   A/B（尤其 a_max=+4）继续留作桌面误检的保险。
THRESHOLDS = [(45, 100, -19, 4, -20, 15)]

# find_blobs 的采样步长（像素）。默认 x_stride=2 会"每两列只取一个点"——
# QQVGA 下球只有 6~7 px，这会让质心和长宽比被量化得偏差 ~1px。
# 改成 1 后 blob 更准（识别层优先做的改进），代价是扫描像素数翻倍；
# QQVGA/QVGA 负担得起，VGA 若嫌慢可改回 2。
BLOB_X_STRIDE = 1
BLOB_Y_STRIDE = 1

# 面积门槛（像素）。实测（calib/grid/chess_05..08，QVGA 320x240，当前阈值下）：
#   球直径只有 12~13 px —— 中心 122 px、四周 85~107 px（透视+桶形畸变让外围变小）。
#   原来 120 正好卡在中间，导致中心勉强过、四周全被拒。
#   降到 60 后四张照片全部检出且无假阳性（60 px 约等于直径 8.7 px 的小圆）。
#   若以后提高分辨率、或把相机拉近让球变大，这个值可以相应调回。
MIN_PIXELS = 60            # 色块最少像素数（QVGA 下球约 85~122 px）
MAX_PIXELS = 2000          # 上限，防止大面积白色背景/反光被当成球（球约 120 px）
MIN_ROUNDNESS = 0.50       # 0=线，1=圆；球被裁掉一块时会下降
MIN_DENSITY = 0.45         # 色块像素数 / 外接矩形面积
ASPECT_TOL = 0.35          # |w/h - 1| 的上限

# 小球放宽：面积 <= SMALL_BLOB_PIXELS 的候选改用下面这套更松的门槛。
# 原因：QVGA 下球只有 12~13 px，被光切掉一角时圆度/密度天然掉到 0.4~0.5，
# 用大色块那套硬门槛就等于"光照一变就把球判死"。
# 放宽后靠 pick_best（圆度×密度打分）和跟踪门限去排干扰，比硬筛更耐光照。
SMALL_BLOB_PIXELS = 150    # 小于等于这个面积算"小球"，用宽松门槛
SMALL_ROUNDNESS = 0.35
SMALL_DENSITY = 0.35
SMALL_ASPECT_TOL = 0.50

# 跟踪锁定后放宽形状门槛（治"高速运动时丢球"）。
# 实测：13 px 的球以 100 mm/s 运动、曝光 21.45 ms 时，模糊约 3 px（长宽比 1.0~1.15，没事）；
# 球速到 ~300 mm/s 以上模糊超过 10 px，球被拉成 19x13（长宽比 1.46），
# 超过 ASPECT_TOL=0.35 就被拒——这时候滤波救不了（本来就没有观测）。
# 锁定时位置已有 MAX_JUMP_PX 门限保护，所以可以把形状放宽。
TRACK_RELAX = True         # 锁定后是否放宽（False = 全部用严格门槛）
RELAX_ROUNDNESS = 0.35
RELAX_DENSITY = 0.35
RELAX_ASPECT = 0.70        # 允许 |w/h-1| <= 0.70（即长宽比 0.30~1.70），能容纳 ~11 px 模糊
MERGE_MARGIN = 8           # merge=True 时合并碎片的间距（像素）
ROI = None                 # (x, y, w, h) 只处理平台区域；None 表示全画面

# 台面在画面里的像素矩形 (x, y, w, h)：候选中心不在里面就当作"桌面/背景"丢掉。
# 实测（calib/grid 的 320x240 照片，沿亮度剖面找木桌→台面的过渡）：
#   台面 u 约 41..284、v 约 8..239，所以取 (40, 8, 246, 232)。
# 这一步专门治"误识桌面"：日志里的假目标 100% 落在矩形外
#   (19,220) (314,234) (20,127) (4,234) (9,161) (6,234) (260,4) (65,5) (8,22)
# 用当前阈值实测 6 张照片：台面内误检 0 个、球 6/6 全部保留。
# 注意：它和 H 一样是"当前机位"的量——相机或台面挪过就要重新量。
# 设成 None 可关闭。
PLATE_PIXELS = (40, 8, 246, 232)

# 优先用"平台 ±PLATE_MM 计算出的像素矩形"来裁切/涂黑，而不是上面的固定像素值。
# >0 时：按标定把 ±PLATE_MM 的四角反算成像素，取包围矩形（启动时打印一次），
#         重标九点或挪相机后不用手工改像素值，跟着标定自动走；
# 0 或 None 时：退回用固定的 PLATE_PIXELS。
# 当前 ±87 mm 对应像素矩形约 (42, 2, 241, 237)。
PLATE_MM = 85.0

# 每帧把裁切矩形以外涂黑（等效裁剪，但不动传感器窗口，内参/坐标不变）。
# 这样桌面、手、白纸、画面四角的亮斑在分割阶段就不存在了，
# 不会再有"亮块和球 merge 到一起"或"假目标抢球"。
# 想对比效果时改成 False。
PLATE_MASK = True

# 掩膜形状：
#   "file"（默认）  = 读 PLATE_MASK_FILE —— 由 11_plate_mask.py 用二值化实测
#                     出的板面轮廓（未去畸变时边缘是弯的，只有实测轮廓才贴合）；
#   "polygon"       = 按平台 ±PLATE_MM 的四角组成四边形（透视近似，边缘是直的）；
#   "rect"          = 四角的外接矩形（最旧的行为）。
# 文件不存在时自动退回 polygon，再不行退回 rect。
PLATE_MASK_SHAPE = "file"

# 11_plate_mask.py 生成的轮廓文件：每行 "y,x0,x1"（板面在打孔该行的左右边界）。
# 第一行 "# plate_mask 160x120" 记录生成时的分辨率；运行时分辨率不同会按比例缩放。
PLATE_MASK_FILE = "/flash/plate_mask.txt"

# 11_plate_mask.py 找板面用的二值化阈值：取"暗"的板面（L 低），
# 实测台面 L 约 27~37，桌面 70~90，所以用 L 0~55 能分开；
# 换灯光后如果轮廓不对，先改这里。
PLATE_FIND_THRESHOLDS = [(0, 55, -128, 127, -128, 127)]

# 标定完成后，优先使用"球心落在 PLATFORM_* 之内"的候选：
#   界内有候选 -> 只用界内的（画面四角的亮斑/白纸/手会被排除，不会靠面积把球挤掉；
#                 实测见过 1309 px 的假目标 vs 95 px 的球）；
#   界内没有候选 -> 退回使用全部候选（球滚到台面边上时仍能看见框，只是 mm_ok=0）。
# 注意：这是"排序"不是"丢弃"，不会让球在台面边缘凭空消失。
# 想完全关掉这道逻辑、回到最原始行为：改成 False。
REQUIRE_PLATFORM = True

# 调试：界内一个候选都没有时，在串口打印一行提示（默认关，排查"球看不见"时打开）。
DEBUG_CANDIDATES = False

# ---------------- 阈值采样（02） ----------------
# 采样方框必须小于球在画面里的直径。QVGA 下球只有约 13 px，
# 原来 20 比球还大，会把背景一起采进去，所以改成 8（约球直径的 60%）。
SAMPLE_BOX = 8             # 画面中心采样方框边长（像素），必须小于球的直径
SAMPLE_FRAMES = 5          # 采样帧数，取各帧四分位的并集
SAMPLE_MARGIN_L = 15       # L 通道余量
SAMPLE_MARGIN_AB = 10      # A/B 通道余量

# ---------------- 跟踪（04） ----------------
MAX_JUMP_PX = 60           # 相对预测点的最大允许跳变（像素）
LOST_FRAMES_MAX = 3        # 允许速度外推的连续丢帧数；超过则 valid=0
EMA_ALPHA = 0.5            # 位置一阶平滑（0~1，越大越跟随测量）
VEL_ALPHA = 0.3            # 速度一阶平滑
MAX_DT_MS = 100            # 两帧间隔上限，异常时按 100 ms 处理

# 关键：位置更新方式。
# True  -> 先按速度预测到本帧，再用残差修正（α-β 形式）。
#          匀速运动时几乎没有滞后，04 的绿十字能和球贴合。
# False -> 旧行为 "上一帧 + α*(测量-上一帧)"，对匀速运动有 (1-α)/α*Δt 的稳态滞后
#          （实测 EMA_ALPHA=0.5、20 fps、100 mm/s 时约 7.8 px ≈ 5 mm）。
PREDICT_BEFORE_FILTER = True

# ---------------- 速度（平台 mm/s） ----------------
# 速度在 mm 空间差分得到（不用像素速度，因为畸变会让 mm/px 随位置变化）。
# QA：QVGA 下 1 px ≈ 0.64 mm，30 fps 时单帧位置抖动 0.5 px 就有约 10 mm/s 噪声，
# 所以 alpha 不要设太大；0.35 是"跟手"和"平滑"的折中。
SPEED_EMA_ALPHA = 0.35     # 速度一阶平滑（0~1，越大越跟手、噪声越大）
SPEED_DECAY_LOST = 0.85    # 没测到球的帧，速度按此系数衰减
SPEED_MAX_MM_S = 1500.0    # 单帧速度上限，钳位异常跳变
SPEED_MAX_DT_MS = 200      # 两帧间隔超过此值，按重新初始化处理（避免卡顿算出假速度）

# ---------------- 日志 ----------------
PRINT_EVERY = 10           # 每多少帧打印一行 CSV；静态测试时可改成 1

# 脱机运行时用板载蓝灯做心跳（每 20 帧翻转一次）。
# 不接 IDE 也能一眼看出脚本还在跑；接 IDE 看画面时也不影响。
HEARTBEAT_LED = True

# ================= 标定（一次性；矩阵就填在这一段） =================
# 这一段由 tools/calibrate_intrinsics.py 和 tools/calibrate_homography.py
# 自动改写（会先备份 ball_config.py.bak），也可以手动粘贴。
# 注意：所有内参都对应 FRAMESIZE 的分辨率（默认 QVGA 320x240）。

# ===== CALIB-BEGIN（工具生成，不要手改这一行） =====
# 相机内参矩阵（3x3），None 表示还没做棋盘格标定。
CAMERA_MATRIX = [[292.83399477, 0.00000000, 162.61825659], [0.00000000, 292.87464182, 125.71699116], [0.00000000, 0.00000000, 1.00000000]]
# 畸变系数，OpenCV 顺序：[k1, k2, p1, p2, k3]
DIST_COEFFS = [-0.46751126, 0.26496239, 0.00060658, -0.00038962, 0.00000000]
# 去畸变后的像素 (u,v) -> 平台 mm 的单应矩阵（3x3），None 表示还没标定。
HOMOGRAPHY = [[0.62589851, -0.02778939, -99.73973902], [0.03094395, 0.62396034, -81.39204302], [-0.00008314, -0.00007775, 1.00000000]]
# ===== CALIB-END =====






UNDISTORT_ENABLE = True    # 有 CAMERA_MATRIX 时是否做点去畸变

# 平台有效范围（mm）；超出范围输出 valid=0，防止把画面边缘/台面外当平台。
# 按需求设为"名义 ±85"：|x| 或 |y| 超过 85 mm 的点一律不理会（valid=0，
# 且 REQUIRE_PLATFORM 会把这类候选直接从候选列表里丢掉）。
# 留 0.5 mm 余量（85.5）的原因：九点外圈正好在 ±85，拟合残差实测 max 0.716 mm，
# 左列三个点实测为 -85.14 ~ -85.18 mm；若严格卡 85，这三个标定点自己会变成
# valid=0，验证时边界会闪。
PLATFORM_X_MIN = -87
PLATFORM_X_MAX = 87
PLATFORM_Y_MIN = -87
PLATFORM_Y_MAX = 87

# 九点标定：平台上的 9 个已知点（mm），行优先，从左上到右下。
# TODO(verify)：按实际平台尺寸和标记改这 9 个坐标。
CALIB_GRID_MM = [
    (-85.0, -65.0), (0.0, -65.0), (85.0, -65.0),
    (-85.0, 0.0),   (0.0, 0.0),   (85.0, 0.0),
    (-85.0, 65.0),  (0.0, 65.0),  (85.0, 65.0),
]

# 标定文件写到摄像头的哪个目录（内部 flash；QVGA BMP 约 230 KB/张）
CALIB_DIR = "/flash/calib"
CALIB_CHESS_IMAGES = 15     # 建议张数（脚本最多 30，可 Ctrl+C 提前结束）
# 本项目使用的标定板 Q12-240-15：12x9 个方格、方格 15 mm、外框 240 mm。
# OpenCV 要的是“内角点”，所以 12x9 个方格 -> (11, 8) 个内角点。
# 如果厂家把“12x9”标的是内角点（少见），改成 (12, 9)。
CALIB_PATTERN = (11, 8)     # 内角点列数、行数
CALIB_SQUARE_MM = 15.0      # 每个方格的边长（mm），必须和实物一致

# 06 采集触发方式：
# "pin"      —— 杜邦线/按钮把 P9 与 GND 短接一次拍一张（推荐，保留实时预览）
# "keyboard" —— 独立终端里输入 s + 回车（主 IDE 终端不能输入，且没有实时预览）
CALIB_TRIGGER_MODE = "pin"
CALIB_TRIGGER_PIN = "P9"    # 接 GND 有效，内部上拉

# ---------------- UART（OpenMV -> ESP32） ----------------
UART_ID = 3                 # UART3：P4=TX, P5=RX
UART_BAUD = 115200
PROTOCOL_VERSION = 3        # 文本帧版本；v2 = mm 坐标，v3 = mm 坐标 + 速度(mm/s)


# ================= 分辨率挡位（自动换算） =================
# 上面所有常量都是按 QVGA 320x240 写的；CALIB 段的 K/H 也固定是 QVGA 标定基准。
# 切挡位时在这里按比例换算，不改上面的数字：
#   K      : fx,fy,cx,cy 按 宽/高 比例缩放（畸变系数 k1,k2,p1,p2,k3 是归一化量，不缩放）
#   H      : 左乘 diag(1/sx, 1/sy, 1)，仍然把“去畸变像素”映射到平台 mm
#   面积门槛（MIN/MAX/SMALL_BLOB_PIXELS）× (sx*sy)
#   长度门槛（MAX_JUMP_PX / MERGE_MARGIN / SAMPLE_BOX）× sx（PLATE_PIXELS/ROI 按轴）
# 注意：切到 QQVGA 后球的直径约 6~7 px，阈值（LAB）不用改，但像素门槛会自动减半缩放。
RESOLUTION_PRESETS = {
    "QQVGA": (160, 120),
    "QVGA": (320, 240),
    "VGA": (640, 480),
}
CALIB_BASE_SIZE = (320, 240)   # CALIB 段 K/H 对应的分辨率（不要改）

_BASE_SNAPSHOT = None


def _snapshot_base():
    """记下文件里（QVGA 基准）的原始值，供 use_resolution 按挡位换算。"""
    global _BASE_SNAPSHOT
    if _BASE_SNAPSHOT is not None:
        return
    _BASE_SNAPSHOT = {
        "CAMERA_MATRIX": CAMERA_MATRIX,
        "DIST_COEFFS": list(DIST_COEFFS) if DIST_COEFFS is not None else None,
        "HOMOGRAPHY": HOMOGRAPHY,
        "MIN_PIXELS": MIN_PIXELS,
        "MAX_PIXELS": MAX_PIXELS,
        "SMALL_BLOB_PIXELS": SMALL_BLOB_PIXELS,
        "MAX_JUMP_PX": MAX_JUMP_PX,
        "MERGE_MARGIN": MERGE_MARGIN,
        "SAMPLE_BOX": SAMPLE_BOX,
        "PLATE_PIXELS": PLATE_PIXELS,
        "ROI": ROI,
    }


def _scaled(value, factor, minimum=0):
    if value is None:
        return None
    out = int(round(float(value) * factor))
    if out < minimum:
        out = minimum
    return out


def use_resolution(name=None):
    """按挡位名换算所有分辨率相关参数；name=None 时用文件顶部的 RESOLUTION。

    返回实际生效的挡位名（"QQVGA" / "QVGA" / "VGA"）。可反复调用，始终从
    QVGA 基准值换算，不会越算越小/越大。MicroPython 和 PC 都能用。
    """
    global FRAMESIZE, CAMERA_MATRIX, HOMOGRAPHY, MIN_PIXELS, MAX_PIXELS
    global SMALL_BLOB_PIXELS, MAX_JUMP_PX, MERGE_MARGIN, SAMPLE_BOX
    global PLATE_PIXELS, ROI, RESOLUTION

    _snapshot_base()
    key = str(RESOLUTION if name is None else name).strip().upper()
    if key not in RESOLUTION_PRESETS:
        raise ValueError("未知分辨率挡位 %r，可选: %s" % (key, sorted(RESOLUTION_PRESETS)))
    w, h = RESOLUTION_PRESETS[key]
    sx = float(w) / float(CALIB_BASE_SIZE[0])
    sy = float(h) / float(CALIB_BASE_SIZE[1])
    area = sx * sy

    RESOLUTION = key
    FRAMESIZE = key

    K = _BASE_SNAPSHOT["CAMERA_MATRIX"]
    if K is not None:
        CAMERA_MATRIX = [
            [K[0][0] * sx, K[0][1] * sx, K[0][2] * sx],
            [K[1][0] * sy, K[1][1] * sy, K[1][2] * sy],
            [K[2][0], K[2][1], K[2][2]],
        ]
    H = _BASE_SNAPSHOT["HOMOGRAPHY"]
    if H is not None:
        HOMOGRAPHY = [
            [H[0][0] / sx, H[0][1] / sy, H[0][2]],
            [H[1][0] / sx, H[1][1] / sy, H[1][2]],
            [H[2][0] / sx, H[2][1] / sy, H[2][2]],
        ]

    MIN_PIXELS = _scaled(_BASE_SNAPSHOT["MIN_PIXELS"], area, 1)
    MAX_PIXELS = _scaled(_BASE_SNAPSHOT["MAX_PIXELS"], area, MIN_PIXELS)
    SMALL_BLOB_PIXELS = _scaled(_BASE_SNAPSHOT["SMALL_BLOB_PIXELS"], area, 1)
    MAX_JUMP_PX = _scaled(_BASE_SNAPSHOT["MAX_JUMP_PX"], sx, 1)
    MERGE_MARGIN = _scaled(_BASE_SNAPSHOT["MERGE_MARGIN"], sx, 0)
    SAMPLE_BOX = _scaled(_BASE_SNAPSHOT["SAMPLE_BOX"], sx, 1)

    plate = _BASE_SNAPSHOT["PLATE_PIXELS"]
    if plate is not None:
        x, y, pw, ph = plate
        PLATE_PIXELS = (_scaled(x, sx), _scaled(y, sy),
                        _scaled(pw, sx, 1), _scaled(ph, sy, 1))
    else:
        PLATE_PIXELS = None

    base_roi = _BASE_SNAPSHOT["ROI"]
    if base_roi is not None:
        x, y, rw, rh = base_roi
        ROI = (_scaled(x, sx), _scaled(y, sy),
               _scaled(rw, sx, 1), _scaled(rh, sy, 1))
    else:
        ROI = None
    return key


# 记下原始 QVGA 标定值，再换算到 RESOLUTION 指定的挡位。
# 标定工具要读不随挡位变的原始值，用下面的 BASE_*。
_snapshot_base()
BASE_CAMERA_MATRIX = _BASE_SNAPSHOT["CAMERA_MATRIX"]
BASE_DIST_COEFFS = _BASE_SNAPSHOT["DIST_COEFFS"]
BASE_HOMOGRAPHY = _BASE_SNAPSHOT["HOMOGRAPHY"]
use_resolution()
