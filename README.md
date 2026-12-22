# 球-板平衡系统 · OpenMV 视觉节点（识别 + 标定 + mm/速度输出）

> 固件口径：**OpenMV 固件 v5.x（`import csi`）**，推荐 IDE 5.1.0 + 固件 5.0.1。
> 最后更新：**2026-12-22**
>
> **当前状态**（细节见项目内的 `agent.md`——本地交接文档，已加入 `.gitignore` 不入库）：
> QVGA 320×240 已标定（内参 RMS 0.161 px、九点 H **RMS 0.446 mm / max 0.716 mm**）→ mm 坐标可用；
> 平台有效范围 **±87 mm**，裁切范围由 `PLATE_MM=85` 按标定自动算出；
> UART 协议 **v3（坐标 + 速度）**，接口说明见 [docs/uart_protocol.md](docs/uart_protocol.md)；
> 支持脱机自动运行（`upload_lib.py --with-main`）；相机调参链路 08 + 三个 PC 工具已就位；
> **尚未与 ESP32 实测联调**，平台倾斜补偿未做。
> 演示视频见 [videos/](videos/)（见下方「演示视频」一节）。

> **命令里的 `%PY%`**：指装好依赖（`environment.yml`）的 Python 解释器。
> Windows 上各开一个终端先设一次（换成你自己的路径）：
>
> ```bat
> set PY=python
> :: 或用 conda 环境里的解释器，例如：
> :: set PY=C:\path\to\python.exe
> ```

## 演示视频（`videos/`）

四段录屏展示识别与跟踪效果。画面是**去畸变 + 单应后的平台俯视图**（板外涂黑），
绿色十字为跟踪点，左上角实时显示平台坐标 `x`/`y`（mm）与速度 `v`（mm/s）。

| 文件 | 时长 | 内容 |
|---|---|---|
| [videos/recognition.mp4](videos/recognition.mp4) | 24.3 s | **识别演示**：白球在平台上移动、十字跟随球心；中途有手 / 白色物体 / 线缆进入画面，用于观察抗干扰表现 |
| [videos/circle.mp4](videos/circle.mp4) | 26.3 s | 球沿**圆形**轨迹运动 |
| [videos/rectangle.mp4](videos/rectangle.mp4) | 15.9 s | 球沿**矩形**轨迹运动 |
| [videos/figure8.mp4](videos/figure8.mp4) | 43.7 s | 球沿 **8 字**轨迹运动（行程最长） |

> 全部 320×240；`recognition.mp4` 28 fps，其余 30 fps（录制帧率，不是相机帧率）。
> 视频仅作效果演示，**不是帧率/精度的测量依据**——帧率见 §8 与 `openmv/10_fps_probe.py`。

## 0. 全流程图

```text
01/03/04 识别与跟踪调稳（像素；03 看单帧检测，04 看跟踪）
   │
   ├─ 棋盘格拍照（host_capture）──→ PC: tools/calibrate_intrinsics.py  → CAMERA_MATRIX / DIST_COEFS
   │
   ├─ 平台拍照（host_capture --out calib\grid）
   │      └→ PC: tools/pick_homography.py --intrinsics <320内参>  → HOMOGRAPHY
   │
   └─ 05/main：台面掩膜 → 检测/打分 → 跟踪 → 去畸变(球心) → 单应 → (x,y)mm
                → 速度估计 → (vx,vy) → valid → UART3(P4/P5) → ESP32
```

关键点：

- OpenMV 固件没有 OpenCV 的 `calibrateCamera`，所以**棋盘格内参在 PC 上算**；
- 摄像头运行时只对**球心一个点**做去畸变，再乘 3x3 单应矩阵，计算量很小；
- 两个矩阵都写在 `openmv/lib/ball_config.py` 的 `CALIB-BEGIN/END` 段里，工具会自动改写；
- 未标定时 `05/main` 仍然发帧，但 `valid=0`，ESP32 必须保持/回中；
- 正式链路是 **`05_uart_output.py`**（IDE 里）或 **`main.py`**（脱机）；`03/04` 不发 UART。

## 1. 目录

```text
jidian\   （项目根目录）
├─ README.md
├─ agent.md                       # 交接说明（**本地文档，已 .gitignore，不入库**）
├─ pyrightconfig.json              # 编辑器：Pylance 路径/检查级别（入仓库）
├─ .vscode\                        # **本地**编辑器配置（含解释器绝对路径，已 .gitignore）
├─ typings\                        # csi/machine/omv 的 .pyi 桩（仅编辑器）
├─ environment.yml                 # conda 环境 jidian 的重建文件
├─ videos\                         # 演示录屏（4 个 mp4，见「演示视频」一节）
├─ openmv\
│  ├─ 01_camera_check.py          # 相机/板型/帧率/曝光自检
│  ├─ 02_threshold_probe.py       # 白球 LAB 阈值采样
│  ├─ 03_ball_detect.py           # 单帧检测（无跟踪）——调阈值/过滤用
│  ├─ 04_ball_track.py            # 跟踪（门限+外推）——调跟踪用
│  ├─ 05_uart_output.py           # 正式链路（IDE 里跑）：mm+速度 -> UART3
│  ├─ main.py                     # 脱机入口：写到 /flash/main.py 后上电自动跑
│  ├─ 08_camera_tune.py           # 相机参数调整（曝光/增益/白平衡/亮度...）
│  ├─ camera_settings.json         # 08 的 Settings Editor 配置
│  ├─ 09_birdseye_preview.py      # 俯视预览：整幅去畸变+单应（调试/验收）
│  ├─ 10_fps_probe.py             # 帧率诊断：裸采集/不同曝光/加识别
│  ├─ 11_plate_mask.py            # 二值化提取板面轮廓 → /flash/plate_mask.txt（掩膜）
│  └─ lib\
│     ├─ ball_config.py           # 唯一参数入口
│     ├─ ball_core.py             # 形状筛选 + pick_best + Tracker + SpeedEstimator
│     ├─ ball_vision.py           # 相机初始化、find_blobs、台面掩膜、绘制
│     ├─ coord_transform.py       # 去畸变 + 单应（正/逆双向）+ 平台边界
│     ├─ protocol.py              # 文本帧 v3（12 字段）
│     ├─ uart_link.py             # UART3 发送
│     └─ ball_app.py              # 05/main 共用集成循环（含心跳灯）
├─ tools\
│  ├─ calibrate_intrinsics.py     # 棋盘格 -> 内参（PC，需要 OpenCV）
│  ├─ calibrate_homography.py     # 九点 -> 单应（PC，numpy）
│  ├─ pick_homography.py          # PC 鼠标点九点：整幅去畸变 -> points.csv -> H
│  ├─ apply_camera_settings.py    # 把 08 调好的参数写回 ball_config.py
│  ├─ upload_camera_settings.py   # 把 camera_settings.json 写进摄像头 /flash
│  ├─ host_capture.py             # PC 主机：混合模式预览 + s 拍无损 raw
│  ├─ upload_lib.py               # 让摄像头自己写 /flash/lib；--with-main 部署脱机
│  ├─ uart_monitor.ps1            # PC 端串口帧监视（含 |v| 和方向）
│  ├─ check_scripts.py            # 上传前预检：语法 / 未定义名字 / CSV 列数
│  ├─ cleanup.ps1                 # 清理无用文件（先加 -DryRun 看清单）
│  ├─ test_*.py                   # 7 个离线测试
│  ├─ _calib_common.py            # 工具共用：写回 ball_config
│  └─ _imgio.py                   # OpenCV 中文路径读写
├─ docs\
│  ├─ test_record.md              # 验收/测试记录模板
│  └─ uart_protocol.md            # 通信接口说明（可直接发组员）
└─ calib\
   ├─ chess\                      # 棋盘格原图（内参的输入）
   ├─ grid\                       # 平台照片（pick_homography 用）
   ├─ points.csv                  # 九点（头 `image_size=320x240`、`undistorted=1`）
   ├─ intrinsics.json             # 内参（和 FRAMESIZE 同分辨率）
   ├─ intrinsics_320x240.json     # QVGA 内参，pick_homography --intrinsics 用
   └─ homography.json             # 单应结果 + 每点残差
```

## 2. 一次性准备

### 2.1 IDE、固件、板型

1. 装 OpenMV IDE（<https://openmv.io/pages/download/>），连接 H7 Plus；
2. 首次连接按提示升级到 **固件 5.0.1**；
3. **确认状态栏是 `OpenMV Cam H7 Plus`**，不是 `OpenMV Cam H7`；
   板型不对会画面绿紫，按 README 旧版/论坛方法重刷 `OPENMV4P/firmware.bin`；
4. `01_camera_check.py` 现在会打印 `board=...`，不是 H7 Plus 会直接警告。

### 2.2 把 lib 放到摄像头

**推荐：`tools/upload_lib.py`（USB 协议写入，不用 U 盘）**

1. 摄像头插好，OpenMV IDE 断开连接；
2. 在项目根目录下执行：

   ```bat
   %PY% tools\upload_lib.py
   ```

3. 它把 `openmv\lib` 里的 7 个 `.py` 让**摄像头自己**写进 `/flash/lib`，最后检查
   `import ball_config, ball_vision` 是否成功；
4. 如果 check 失败，拔插摄像头再试；以后每次改了 lib，重跑这个工具即可。

**想让摄像头脱机自动跑**（不接 IDE，上电就识别并发 UART）：

```bat
%PY% tools\upload_lib.py --with-main
```

它额外把 `openmv\main.py` 写到 `/flash/main.py`；之后**拔插摄像头**（冷启动）就自动执行。
取消：`--remove-main`。详见 §6.5。

**为什么不用 U 盘直接拷：** 摄像头和 Windows 同时挂载 FAT 时，往 `E:` 写可能缓存不一致，
甚至把 `lib` 弄丢（刚才就发生过）。`upload_lib.py` 不写 E:，由摄像头写自己的 flash，最稳。

旧方法（U 盘复制）也能用，但必须：摄像头空闲时复制 → **弹出 E: 盘** → 拔插/复位；
不要在摄像头运行脚本时写 E:。

建议先不要插 SD 卡，统一用内部 flash（`/flash`）。如果插了 SD 卡，启动目录会切到 `/sdcard`，`lib` 和 `CALIB_DIR` 都要相应改到 SD 卡。

### 2.3 PC 端 Python 依赖

| 工具 | 依赖 |
|---|---|
| `calibrate_intrinsics.py` | OpenCV（4.12 实测可用）+ numpy |
| `calibrate_homography.py` | numpy |
| `host_capture.py` | openmv（1.0.9 实测）+ OpenCV + pyserial |
| 测试脚本 | 同上 |

> 依赖清单见 `environment.yml`，重建环境：
>
> ```bat
> conda env create -f environment.yml
> conda activate jidian
> ```
>
> 激活后 `set PY=python` 即可；或按 §0 的说明把 `%PY%` 指向该环境的解释器。
> 注意：**系统自带 Python 通常没有 cv2**，内参工具请用上面的环境运行。

### 2.4 VS Code 编辑设置（消除 Pylance 报红）

`csi`、`machine`、`omv` 是 OpenMV 固件里的模块，不是 pip 包，所以 Pylance 会报
`无法解析导入“csi” (reportMissingImports)`。这不是代码错误，按下面设置即可消除：

1. **在 VS Code 里打开本仓库的根目录**（只打开单个 .py 文件不会加载 `.vscode` 配置）：
2. `Ctrl+Shift+P` → `Python: Select Interpreter` → 选你装好依赖的那个解释器（就是 `%PY%` 指向的那个）；
3. 仓库已带 `pyrightconfig.json` 和 `typings/`（csi/machine/omv 桩）；
   `.vscode\` 是**本地**配置（里面存了解释器绝对路径，已 `.gitignore`），
   按上面选好解释器后 VS Code 会自己生成；
   设置完按 `Ctrl+Shift+P` → `Developer: Reload Window` 重载一次；
4. `openmv/01..09` 是摄像头 MicroPython 脚本，只能在 **OpenMV IDE** 里点绿三角运行；
   在 VS Code 里直接运行 02 会提示“必须在 OpenMV IDE 里运行”，这是预期行为；
5. VS Code + jidian 环境用于编辑和运行 `tools/` 下的 PC 标定工具（内参/单应/UART 监视）。

## 3. 第 1 步：识别调稳（01–04）

### 3.1 相机参数调整（08，可选，建议在 02 前做）

如果画面过曝、偏色、太暗或噪点明显，先调相机参数，再采样阈值。

1. 摄像头停止运行、IDE 断开，先上传 JSON（或手动复制到 `E:\camera_settings.json`）：

   ```bat
   %PY% tools\upload_camera_settings.py
   ```

2. OpenMV IDE：`Tools -> OpenMV Cam Settings Editor -> Open OpenMV Cam Settings Config File`，
   调 **曝光 / 增益 / 白平衡 / 亮度 / 对比度 / 饱和度**，点 **Save**；
3. 运行 `openmv\08_camera_tune.py` 看实时画面和当前参数；
   - 默认是手动 10000 us / 6 dB；不合适就拖滑块；
   - `exposure_mode=Manual` 时可调曝光滑块，`Lock current` 表示锁定开机收敛值；
   - `gain_mode` 同理；
   - `wb_mode=Lock current` 锁定开机白平衡，`Manual RGB` 才用 R/G/B 三个 dB 滑块；
4. 调好后回到 PC，运行：

   ```bat
   %PY% tools\apply_camera_settings.py
   ```

   它从摄像头读 `/flash/camera_settings.json`，把 `EXPOSURE_US / GAIN_DB /
   WB_GAIN_DB / BRIGHTNESS / CONTRAST / SATURATION` 写回 `ball_config.py`；
   如果 JSON 在电脑上，加 `--source file`。
5. 再跑 `tools\upload_lib.py`，然后重新跑 `02_threshold_probe.py` 更新 `THRESHOLDS`。

> 没有 Settings Editor 也可以：直接改 `camera_settings.json` 里的 `value`，
> 用 `upload_camera_settings.py` 上传，Stop 再 Run `08` 看效果。
> 调参只影响成像，不改内参/单应；但**改完一定要重新采样颜色阈值**。

### 3.2 识别调稳（01–04）

1. 跑 `01_camera_check.py`：确认 `board=OpenMV Cam H7 Plus`、OV5640、QVGA、fps；
2. 把白球放在画面中心，跑 `02_threshold_probe.py`，把打印的 `THRESHOLDS = [...]` 填进 `ball_config.py`；
3. 复制 lib、弹出、复位，跑 `03_ball_detect.py`；
4. 跑 `04_ball_track.py`：正常 `valid=1`；遮挡 0.2 s 时前 3 帧外推、之后 `valid=0`；移开 1~2 帧恢复。

验收：fps ≥ 15、静态 u/v 极差 ≤ 3 px、无稳定误检。`03/04` 的 `x_mm/y_mm` 是否有效取决于 `HOMOGRAPHY`；当前已标定，应显示 `mm_ok=1`（未标定时才是 0）。

## 4. 第 2 步：棋盘格相机内参（PC 标定）

### 4.1 准备棋盘格

- 你们用的标定板是 **Q12-240-15**：**12×9 个方格、方格 15 mm、外框 240 mm**；
- OpenCV 要的是**内角点**：12×9 个方格对应 `CALIB_PATTERN=(11, 8)`、`CALIB_SQUARE_MM=15.0`，已经填好；
- 如果厂家把“12×9”标的是内角点数（少见），把 `CALIB_PATTERN` 改成 `(12, 9)`，或跑内参工具时加 `--pattern 12x9`；
- 铝基板容易反光：用柔和漫射光，避免灯管/窗户直接映在棋盘上；
- 量一下实物方格边长；不是 15 mm 就改 `CALIB_SQUARE_MM`，或加 `--square-mm`。

### 4.2 采集（PC 主机混合模式 + 键盘 s，推荐）

> 这条路径不碰 P9/GND，也没有 OpenMV IDE 主终端不能输入的问题。
> 用的是官方 `openmv` Python 包（已装进 jidian 环境），和 IDE 走同一套 USB 协议。
> 默认 `--mode hybrid`：**JPEG 预览 + 按 `s` 时临时切 raw 抓一帧无损**。

1. **断开 OpenMV IDE 的摄像头连接**（不是关掉 IDE 也行，释放 COM 口即可），摄像头插好；
2. 在 VS Code 的 jidian 环境终端运行：

   ```bat
   %PY% tools\host_capture.py
   ```

   或 `conda activate jidian` 后 `python tools\host_capture.py`；
   也可以直接在 VS Code 按 **F5**，选 `OpenMV capture (s=save)`（`.vscode/launch.json` 已配好）；
3. PC 会弹出 `OpenMV capture` 窗口，实时预览；**先点一下这个窗口**；
4. 摆好棋盘格，按 **`s`** 保存一张；换姿势再按；按 **`q`** 或 **Esc** 退出；
5. 图片直接保存到 `calib\chess\chess_XX.bmp`，**不需要弹出 E: 或拷贝**；
6. 继续第 4.3 步。

说明：

- **默认 hybrid**：预览用 JPEG（流畅），按 `s` 时临时切到 raw 抓一帧再切回 JPEG，所以**保存的 BMP 是无损的**（分辨率 = `RESOLUTION`，当前 QVGA 320×240），预览暂停约 0.3 秒；
- 实测（`RESOLUTION=QVGA` 320×240）：JPEG 预览约 **23 fps**，raw 预览约 **3.5 fps**，按 `s` 抓 raw 约 **0.3 s**；
- 如果改成 `RESOLUTION=VGA` 640×480：JPEG 预览约 **8.5 fps**，按 `s` 抓 raw 约 **1.1 s**；
- raw 预览只有 3 fps 是 USB 全速传原始帧的带宽限制，**正常**，hybrid 已经用它只抓单帧、不拖慢预览；
- `--raw`：全程 raw（最稳，预览 3.5 fps）；`--jpeg`：全程 JPEG（预览快，但保存的是有损帧）；也可以用 `--mode raw|jpeg|hybrid`；
- `--jpeg`/hybrid 需要 Pillow（已装，`environment.yml` 里也有）；
- **分辨率在 `openmv/lib/ball_config.py` 的 `RESOLUTION` 改**（`QQVGA`=160×120 / `QVGA`=320×240 / `VGA`=640×480）；改完用 `tools/upload_lib.py` 写进摄像头。内参固定以 QVGA 为基准，运行时自动按挡位换算（见 §7 末尾「分辨率挡位」）；
- 自动找 OpenMV 串口；找不到或想指定：`--port COM21`；
- 连不上时先查：IDE 是否还连着（COM 被占用）、摄像头是否正常启动、摄像头 lib 是否完整；
- 画面窗口要先点一下，键盘 `s` 才会被窗口接收；
- 保存的图已经在 `calib\chess`，内参工具直接读。

**不再提供 P9 触发采集**

早期用 `06_chessboard_capture.py` + `CALIB_TRIGGER_MODE="pin"`（P9 与最下面 GND 短接一次拍一张），
但裸线很容易碰到上级的 VIN/Reset 导致 USB 掉线，该脚本已删除，**只用 §4.1 的主机采集**。
如果曾经用 P9 弄掉线过，先拔插摄像头、确认 IDE 能正常连接。

### 4.3 算内参（PC）

```bat
%PY% tools\calibrate_intrinsics.py
```

默认读 `calib\chess`，输出 `calib\intrinsics.json`，并自动改写 `ball_config.py` 的 CALIB 段：

- `CAMERA_MATRIX`：3×3 内参；
- `DIST_COEFFS`：`[k1,k2,p1,p2,k3]`（默认固定 k3=0，12 张更稳；需要更强广角时加 `--free-k3`）；
- `HOMOGRAPHY` 会被清空，因为旧 H 不再匹配新内参，需要重跑第 3 步。

**标定基准固定为 QVGA 320×240**：`CALIB` 段的 K/H 都是这个分辨率下的值，标定图要按
`calib\intrinsics_320x240.json` 对应的 320×240 拍；运行时换挡位由 `ball_config` 自动换算，**不用重标**。

> **⚠️ 现在不要直接跑 `calibrate_intrinsics.py`**
> `calib\chess` 里现有 15 张是 **640×480 的旧图**（当初 VGA 标定用的）。工具发现尺寸和
> `CALIB_BASE_SIZE=QVGA` 不一致时**只打印警告、仍然会写**：结果是把内参写成 640 版，
> 并且**清空 `HOMOGRAPHY`**（当前 RMS 0.446 mm 的九点成果会丢）。
> 真要重标内参：先用 `--images` 指向一目录放 320 的棋盘格图，或先把旧图移走。

看点：

- 有效图片 ≥ 8 张，RMS 建议 < 1.0 px；
- 如果很多图检测失败：棋盘格没占满/对焦不清/反光/角度太平；
- 如果 RMS 偏大：重拍，别硬用；
- 工具会先备份 `ball_config.py.bak`；`--no-write` 可只打印不写。

### 4.4 运行时怎么用

运行时 `coord_transform.undistort_point()` 用同一套 k1,k2,p1,p2,k3 模型，对球心做 6 次迭代反解，把畸变像素换成理想像素；**不对整幅图像做去畸变**，所以每帧开销很小。

## 5. 第 3 步：去畸变后的九点单应（PC 标定）

### 5.1 平台上标九个点

当前 `CALIB_GRID_MM` 是（按实际贴的标记改过一次）：

```text
(-85,-65) ( 0,-65) ( 85,-65)
(-85,  0) ( 0,  0) ( 85,  0)
(-85, 65) ( 0, 65) ( 85, 65)   mm
```

坐标约定：**平台中心为原点**，单位 mm。

- **+x = 画面右侧**；
- **+y = 从远端（画面上方）指向近端（靠近操作者）**——注意九点第 1 个 `(-85,-65)` 落在画面**上方**，
  所以 y 为负是远端。这和早期文档里写的"y 向前"是反的，**以实际标定和实测为准**；
- 自检方法：球放右侧 → `x` 为正；球放靠近自己一侧 → `y` 为正。

其余：

- 按你们平台的实际尺寸、标记位置改 `CALIB_GRID_MM`；
- 平台有效范围是 `PLATFORM_X/Y = ±87`，超出 `valid=0`；裁切由 `PLATE_MM=85` 按标定自动算；
  这个矩形同时也是**候选过滤**的依据（`REQUIRE_PLATFORM`），别设得比台面小太多；
- 这 9 个点必须真实标在平台上，球要能准确放上去；
- 改完把 lib 推到摄像头、复位。

### 5.2 采集（PC 点选，推荐）

用 `tools/pick_homography.py` 在电脑上对着一张平台照依次点 9 个点（见 §5.2b），
不需要在摄像头上跑采集脚本。

> 早期的 `07_grid_capture.py`（摄像头端按倒计时摆球采点）已删除：它要手工摆球 9 次、每次 5 秒，
> 比 PC 点选慢得多，且球心偏差直接进标定。

注意：

- 点的顺序就是 `CALIB_GRID_MM` 的顺序，放错点 H 会完全错；
- 某点没检测到会写 `-99999`，工具会跳过并提示重采；
- 采样时球必须静止，不要有手/反光进入画面。

### 5.2b 鼠标点九点（推荐，不用小球识别）

如果不想摆球、等倒计时，可以直接在电脑上点平台标记。球有反光/滚动，鼠标点标记中心通常更准。

1. 拍一张平台照片（**按标定基准 QVGA 320×240**；球不要挡住格点）：

   ```bat
   %PY% tools\host_capture.py --out calib\grid
   ```

   文件名会叫 `chess_XX.bmp`，不影响。

2. 运行点选工具。**QVGA 必须加 `--intrinsics`**，否则会因为"320 图 vs 640 内参"的尺寸检查被拒：

   ```bat
   %PY% tools\pick_homography.py --image calib\grid\chess_01.bmp --intrinsics calib\intrinsics_320x240.json
   ```

   不写 `--image` 时自动取 `calib\grid` 里最新的一张。

3. 窗口显示的是**整幅去畸变图**（原始 `K`，不裁边）。按 `CALIB_GRID_MM` 的顺序点 9 个格点：

   ```text
   1 2 3
   4 5 6
   7 8 9     # 默认行优先，1 左上 -> 9 右下
   ```

   当前配置里 1 号 = `(-85,-65)`、5 号 = `(0,0)`、9 号 = `(85,65)`；以脚本启动时打印的 1~9 坐标为准。

4. 左键加点，右键/`u` 撤销，`r` 重来，`s` 保存并自动算 H，`q`/Esc 退出。
   只想检查图片/内参是否匹配、不打开窗口：加 `--check`。
5. 工具写 `calib\points.csv`（文件头 `# undistorted=1`），然后自动调用
   `calibrate_homography.py`，打印残差并改写 `ball_config.py`；接着跑 `upload_lib.py`。

注意：

- 点的是**去畸变图**，`points.csv` 会标记 `undistorted=1`，H 工具不会再去畸变一次；
- 用 `host_capture.py` 拍的**原始 BMP**（不要用经过 `getOptimalNewCameraMatrix` 之类的图，
  那会改变 K，坐标和运行时对不上）；本工具自己用原始 K 去畸变、不裁边，坐标和运行时一致；
- 顺序必须和 `CALIB_GRID_MM` 一致；不确定就先看终端打印的 1~9 坐标；
- 点击精度：默认放大 1.4 倍；屏幕够大可用 `--zoom 2`，屏幕小用 `--zoom 1`。

### 5.3 算单应（PC）

```bat
python tools\calibrate_homography.py
```

默认读 `calib\points.csv` + `calib\intrinsics.json`，做：

1. 用内参把 9 个点**去畸变**；如果 `points.csv` 头里有 `# undistorted=1`
   （`pick_homography.py` 生成），说明已经是去畸变坐标，跳过这一步；
2. 归一化 DLT 求 3×3 `HOMOGRAPHY`：去畸变像素 → 平台 mm；
3. 打印每个点残差、RMS；
4. 把 `CAMERA_MATRIX / DIST_COEFFS / HOMOGRAPHY` 写回 `ball_config.py`（备份 `.bak`）。

> **⚠️ 单独跑这个工具要小心分辨率**
> 它会**校验** `points.csv` 的 `image_size` 和 `--intrinsics` 的一致，不一致直接报错退出（不会写坏配置）。
> 但当前 `calib\intrinsics.json` 还是 **640×480** 的那份原始内参（历史文件），而 `points.csv` 是 320 的，
> 所以**直接跑 `python tools\calibrate_homography.py` 会报"图像尺寸不一致"**——这是保护，不是 bug。
> 正确做法：走 §5.2b 的 `pick_homography.py --intrinsics calib\intrinsics_320x240.json`，
> 它会自动把正确的内参传下去。
>
> 当前文件状态：
>
> | 文件 | 分辨率 | 说明 |
> |---|---|---|
> | `calib\intrinsics.json` | 640×480 | 原始 VGA 标定（历史） |
> | `calib\intrinsics_320x240.json` | 320×240 | 由 640 版精确缩放 0.5，QVGA 用这份 |
> | `calib\homography.json` | 320×240 | 当前 H，RMS 0.446 mm / max 0.716 mm |

看点：

- 残差建议 < 3 mm；大于 3 mm 先检查九点是否放准、平台是否水平、球心是否就是识别到的质心；
- 工具会打印 H 矩阵和每点误差，`--no-write` 可只打印。

### 5.4 标定后验证

1. 把更新后的 lib 复制到摄像头、弹出、复位；
2. 跑 `04_ball_track.py`：第二行应显示 `x=.. y=.. mm ok=1`；
3. 把球放在平台中心，`x,y` 应接近 `(0,0)`；放在九点，数值应接近对应的 mm；
4. 记录到 `docs/test_record.md`。

> 单应假设平台是**平面且水平**。平台倾斜时会有透视误差，倾角越大误差越大；课程验收的 ±15° 内先按水平标定使用，后续要补偿再加平台姿态。

## 6. 第 4 步：mm 输出与 UART

### 6.1 运行时数据流

```text
find_blobs -> 形状筛选 + 小球放宽 -> pick_best（圆度×密度打分）
    -> 台面掩膜（PLATE_PIXELS 外涂黑）+ 平台范围过滤（REQUIRE_PLATFORM）
    -> Tracker（门限 + 预测式平滑 + ≤3 帧外推）
    -> coord_transform.undistort_point()  # K + dist，只对球心
    -> HOMOGRAPHY                          # 去畸变像素 -> mm
    -> 平台边界检查 -> (x_mm, y_mm, mm_valid)
    -> SpeedEstimator                      # mm 空间差分 + EMA -> (vx, vy) mm/s
    -> valid = track_valid AND mm_valid
    -> UART3 文本帧 v3
```

- `05/main` 用这个组合 valid；`04` 里 `valid` 是像素跟踪的，`mm_ok` 单独表示 mm 是否有效；
- 未标定 / 球跑出平台 / 外推超 3 帧 → `valid=0`；
- 摄像头运行时**只对球心一个点做去畸变**，不做整幅图去畸变，所以开销很小。

### 6.2 接线（H7 Plus → ESP32）

| OpenMV | ESP32 |
|---|---|
| `P4`（UART3 TX） | ESP32 RX |
| `P5`（UART3 RX） | ESP32 TX（可选，用于回传） |
| `GND` | `GND`（必须共地） |

- 3.3 V 逻辑，不需要电平转换；不要接 5 V；
- OpenMV 可 USB 或 VIN（3.6–5 V）供电；H7 Plus 没有充电器，**LiPo 和 VIN 不要同时接**；
- 115200，8N1。

### 6.3 帧格式（v3，mm + mm/s）

```text
$BPV,3,M,<seq>,<x_mm>,<y_mm>,<vx>,<vy>,<valid>,<fps>,<age_ms>,<ts_ms>*<xor>\n
```

示例（校验和已实测通过，可直接当测试向量）：

```text
$BPV,3,M,42,12.3,-45.6,60.0,40.0,1,30.0,12,123456*10
```

> 完整的字段说明、ESP32 参考解析代码、更多测试向量见 [docs/uart_protocol.md](docs/uart_protocol.md)
> （那份文档是给组员的独立接口说明，可直接转发）。

- `seq`：0~9999，丢帧检测；
- `x/y`：平台 mm，保留 1 位小数；
- `vx/vy`：平台速度分量，**mm/s**，保留 1 位小数；
- `valid`：1 可用 / 0 不可用；
- `fps`：最近 1 s 识别帧率；
- `age_ms`：采集到发送的年龄；
- `ts_ms`：OpenMV 上电毫秒（采集时刻）；
- `xor`：`$` 和 `*` 之间字符的异或，两位十六进制。

**为什么给 vx/vy 而不是"大小+方向"**：两者等价，但分量可以直接进控制器的状态向量
`(x, y, vx, vy)`，ESP32 端要大小/方向时用一次 `hypot`/`atan2` 就能算出来，反过来还要三角函数才能还原分量。
OpenMV 控制台和 `uart_monitor.ps1` 会直接打印 `|v|` 和 `dir`，方便人看。

- `valid=0` 时 `x/y/vx/vy` 是衰减后的残留值，**不要用**；
- 速度在平台 mm 空间差分得到（不是像素速度换算），因为畸变让 mm/px 随位置变化；
- 速度带 EMA 平滑（`SPEED_EMA_ALPHA`）。Qt 下 1 px≈0.64 mm，30 fps 时 0.5 px 的质心抖动就有约 10 mm/s 原始噪声，平滑后约 3~4 mm/s。

### 6.4 ESP32 接收建议

- 读到 `\n` 再解析；先校验 `$`、`*`、xor；
- 用 `sscanf`/手写 split 解析 **12 个字段**（v3 比 v2 多了 `vx,vy`）；
- `valid=0` 或超过 200 ms 没收到新帧 → 保持上一目标或回中；
- 串口解析放在低优先级任务/`loop()`，不要放进控制中断；
- 调试日志走 ESP32 的 USB Serial，不要和 UART2 混用。

### 6.5 运行/部署

- IDE 里跑 `05_uart_output.py`：实时看帧、同时发 UART；
- **脱机自动运行（推荐）**：让摄像头自己把 main.py 写到 `/flash/main.py`，不用碰 E: 盘：

  ```bat
  %PY% tools\upload_lib.py --with-main
  ```

  然后**拔插摄像头（冷启动）**，上电就会自动执行 `main.py` → `ball_app.run(send_uart=True)`。
  板载蓝灯每 20 帧翻转一次作为心跳（`HEARTBEAT_LED`），不接 IDE 也能确认在跑。
  取消自动运行：`tools\upload_lib.py --remove-main`。
- 为什么不用手动拷到 E:：摄像头和 Windows 同时挂载同一 FAT 时容易丢文件/写坏
  （本项目已经出过两次 lib 半写），让摄像头自己写最稳；
- IDE 连接时会默认停止正在运行的脚本（Stop Script on Connect），所以脱机演示时不要开 IDE，
  或先关掉该选项。

### 6.6 PC 端监视

用 USB-TTL 接 OpenMV 的 `P4`（TTL 的 RX）和 `GND`（不要接 5 V），或直接监听 ESP32 的调试串口：

```powershell
.\tools\uart_monitor.ps1 -Port COM21 -Baud 115200
```

会校验帧、打印 `x/y/valid/fps/age` 和收帧率。

## 7. 参数说明（`openmv/lib/ball_config.py`）

| 参数 | 当前值 | 说明 |
|---|---|---|
| `RESOLUTION` | QVGA | **分辨率挡位**：`QQVGA`(160×120) / `QVGA`(320×240) / `VGA`(640×480)。改这一行即可，K/单应/像素门槛自动换算，**不用重标**（详见本节末尾） |
| `EXPOSURE_US` / `GAIN_DB` | 0 / 0.0 | 0 = 开机读当前值后锁定。想跨次开机一致就填实测值（08 可自动写） |
| `WB_GAIN_DB` | None | None = 锁定开机白平衡；或 `(r_db, g_db, b_db)` 固定白平衡（08 可写） |
| `BRIGHTNESS` / `CONTRAST` / `SATURATION` | 0 / 0 / 0 | 08 调整后写回，02/03/04/05 自动应用 |
| `THRESHOLDS` | L[45,100] a[-19,4] b[-20,15] | 白球 LAB 阈值（2026-12-18 从 L_min=70 降到 65；2026-12-22 换环境后实测球 L 均值 65、B 到 11 → L_min 45、B_max 15，以 `02` 采样为准）。**改过曝光/光照后必须用 02 重采** |
| `BLOB_X_STRIDE` / `BLOB_Y_STRIDE` | 1 / 1 | `find_blobs` 采样步长。默认 x_stride=2 会漏半列；QQVGA 球仅 6~7 px，改成 1 质心更准 |
| `MIN_PIXELS` / `MAX_PIXELS` | 60 / 2000 | 面积上下限。球在 QVGA 只有 12~13 px（85~130 px²） |
| `MIN_ROUNDNESS` / `MIN_DENSITY` | 0.50 / 0.45 | 形状筛选（大色块用） |
| `SMALL_BLOB_PIXELS` | 150 | 面积 ≤ 它的候选改用下面这套放宽门槛 |
| `SMALL_ROUNDNESS` / `SMALL_DENSITY` / `SMALL_ASPECT_TOL` | 0.35 / 0.35 / 0.50 | 小球被光切角时不至于判死 |
| `TRACK_RELAX` | True | **锁定后放宽形状**：治高速运动被模糊拉长导致的误拒 |
| `RELAX_ROUNDNESS` / `RELAX_DENSITY` / `RELAX_ASPECT` | 0.35 / 0.35 / 0.70 | 锁定后用的宽松门槛（长宽比容忍到 1.70） |
| `MERGE_MARGIN` | 8 | 碎片合并间距。球只有 13 px，**偏大容易和旁边亮条粘一起**（左边沿就踩过，可降到 3） |
| `PLATE_MM` | 85.0 | **裁切范围**：按平台 ±85 mm 自动算四角（跟着标定走，优先于下面的固定值） |
| `PLATE_PIXELS` | (40, 8, 246, 232) | 固定像素矩形；`PLATE_MM=0` 时才用它 |
| `PLATE_MASK` | True | 每帧把平台形状外涂黑（等效裁剪，不动传感器窗口，内参/坐标不变） |
| `PLATE_MASK_SHAPE` | `"file"` | 掩膜来源：`file`=读 `PLATE_MASK_FILE` 的实测轮廓（11 生成，弯边也贴合）；`polygon`=标定四边形；`rect`=外接矩形 |
| `PLATE_MASK_FILE` | `/flash/plate_mask.txt` | 11 生成的轮廓文件（行格式 `y,x0,x1`，首行记 `# plate_mask WxH`） |
| `PLATE_FIND_THRESHOLDS` | L 0~55 | 11 找板面用的二值化阈值（板面 L≈27~37、桌面 70~90） |
| `REQUIRE_PLATFORM` | True | 候选按平台范围做"优先排序"（界内有候选就只用界内） |
| `DEBUG_CANDIDATES` | False | 打开后每 10 帧打印 `[VIS]` 候选清单（面积/圆度/密度/IN-OUT） |
| `MAX_JUMP_PX` | 60 | 跟踪门限（相对预测点） |
| `LOST_FRAMES_MAX` | 3 | 允许外推的连续丢帧数 |
| `EMA_ALPHA` / `VEL_ALPHA` | 0.5 / 0.3 | 位置/速度平滑系数 |
| `PREDICT_BEFORE_FILTER` | True | **α-β 预测式更新**：先按速度预测再用残差修正，匀速时无滞后 |
| `CALIB_PATTERN` | (11, 8) | 棋盘内角点数（Q12-240-15：12×9 格） |
| `CALIB_SQUARE_MM` | 15.0 | 方格边长 |
| `CALIB_GRID_MM` | x ±85 / y ±65 | 九点平台坐标，**必须按实物改** |
| `PLATFORM_*` | ±87 mm | 坐标有效范围，超出 valid=0；同时用于剔除画面四角的假目标 |
| `CAMERA_MATRIX` | 320 版 | 内参，工具自动写 |
| `DIST_COEFFS` | k1=-0.4675… | 畸变系数，工具自动写 |
| `HOMOGRAPHY` | 320 版 | 去畸变像素→mm，工具自动写 |
| `UART_ID` / `UART_BAUD` | 3 / 115200 | P4/P5 |
| `PROTOCOL_VERSION` | 3 | 文本帧版本（v3 = mm 坐标 + mm/s 速度） |
| `SPEED_EMA_ALPHA` | 0.35 | 速度平滑（越大越跟手） |
| `SPEED_DECAY_LOST` | 0.85 | 没测到球时速度衰减 |
| `SPEED_MAX_MM_S` | 1500 | 速度钳位上限 |
| `SPEED_MAX_DT_MS` | 200 | 卡帧保护阈值 |
| `HEARTBEAT_LED` | True | 脱机时板载蓝灯每 20 帧翻转一次，作"还在跑"的指示 |

标定段由工具改写，前后有 `CALIB-BEGIN/END` 标记，**不要手动改标记行**；工具会先备份 `.bak`。

### 7.1 分辨率挡位（调试用）

文件顶部有一个开关：

```python
RESOLUTION = "QVGA"     # "QQVGA"=160x120 / "QVGA"=320x240 / "VGA"=640x480
```

改这一个字符串，`01/02/03/04/05/08/09/main` 和 `host_capture` 全部跟着切换。也可以只在一个脚本里临时换挡位——每个脚本开头都有：

```python
PRESET = None           # None = 用 ball_config.RESOLUTION；或 "QQVGA" / "QVGA" / "VGA"
C.use_resolution(PRESET)
```

把 `None` 改成挡位名即可（只影响这个脚本，不用改配置文件、不用上传 lib）。

**会自动换算什么**（标定值固定以 QVGA 为基准，实测 `fx 292.83 → 585.67` 正好 2 倍，和 640 标定一致）：

| 量 | 换算 |
|---|---|
| `CAMERA_MATRIX` 的 fx/fy/cx/cy | × 宽/高比例（QQVGA ×0.5，VGA ×2） |
| `DIST_COEFFS` | 不变（归一化坐标下与分辨率无关） |
| `HOMOGRAPHY` | 左乘 `diag(1/sx, 1/sy, 1)` |
| `MIN_PIXELS` / `MAX_PIXELS` / `SMALL_BLOB_PIXELS` | × 面积比例（QQVGA ×0.25） |
| `MAX_JUMP_PX` / `MERGE_MARGIN` / `SAMPLE_BOX` | × 长度比例（QQVGA ×0.5） |
| `PLATE_PIXELS` / `ROI` | 按轴缩放（仅 `PLATE_MM=0` 时才会用到 `PLATE_PIXELS`） |

所以**不需要为每个挡位重标内参/单应**。标定工具读的是 `BASE_CAMERA_MATRIX` / `BASE_HOMOGRAPHY`（不随挡位变）。

**怎么选挡位**：改 `RESOLUTION`（或某个脚本的 `PRESET`）→ 跑 `01_camera_check.py` 看 fps → 跑
`03/04` 看球是否还能检出、坐标是否和 QVGA 一致。球在 QQVGA 下只有约 6~7 px，`MIN_PIXELS` 自动
变成 15；如果检出变差，可把 `MIN_PIXELS` 的基准值（按 QVGA 写）调到更小再试。当前帧率实测
（`10_fps_probe.py`）：裸采集 QQVGA/QVGA 都是 **46.6 fps**、VGA 33~35 fps；加识别后
（`FRAMEBUFFERS=2`）**47.2 fps**。分辨率基本不影响帧率，帧率由传感器读出决定。

> 注意：换算结果是数学上的等价变换。QQVGA 已上机跑过（`10_fps_probe` 46.6 fps，05 输出正常），
> 但**还没做"同一球位三挡 mm 坐标对比"**；VGA 未测。建议球心固定时对比三个挡位，差几毫米以内即正确。

### 7.2 掩膜形状（`PLATE_MASK_SHAPE`）

掩膜有三个来源，按 `PLATE_MASK_SHAPE` 选，缺一个就自动退到下一个：

| 值 | 来源 | 说明 |
|---|---|---|
| `"file"`（默认） | `PLATE_MASK_FILE`（`/flash/plate_mask.txt`） | **11_plate_mask.py 二值化实测出的板面轮廓**（逐行左右边界）。画面没去畸变时板边是**弯的**，只有实测轮廓才贴合 |
| `"polygon"` | 标定 H | 平台 ±`PLATE_MM` 四角算出的四边形（直边近似，透视正确但不贴合桶形弯曲） |
| `"rect"` | 标定 H | 四角的外接矩形（最旧的行为） |

三者最终都是「逐行生成一张掩膜图（内白外黑）→ 每帧 `img.b_and(mask)`」，
所以前两个的开销相同（一张掩膜占内存：QQVGA ~38KB / QVGA ~150KB / VGA ~614KB）。

**生成轮廓（11_plate_mask.py）**：IDE 里跑，球拿开、3 秒后自动拍照 →
按 `PLATE_FIND_THRESHOLDS`（默认取暗色 L 0~55）二值化 → 每行取最长暗段 → 噪点行过滤 +
±2 行中值平滑 + 左右各外扩 1px → 写入 `/flash/plate_mask.txt`，同时用绿点画出边界。
启动时会打印 `[VIS] plate mask file: /flash/plate_mask.txt rows=...`。

> `file` 模式的轮廓是"当时"拍的：**动了相机/台面、换了灯光、改了分辨率档位都要重跑 11**。
> 分辨率不同时运行时按比例缩放（与 K/H 换算一致）；想稳妥就在常用挡位下跑 11。

## 8. 验收与记录

| 指标 | 目标 | 当前实测 |
|---|---|---|
| 识别帧率 | ≥ 15 fps | **46.6 fps**（裸采集，QQVGA/QVGA）；识别循环 47.2 fps（`FRAMEBUFFERS=2`，QQVGA 处理 3~5 ms）；VGA 33~35 fps |
| 静态重复性 | ≤ 3 px | 见 `docs/test_record.md` |
| 内参 RMS | ≤ 1.0 px | 320 版 **0.161 px**（由 640 版 0.323 缩放） |
| 单应残差 | ≤ 3 mm | **0.446 mm RMS / 0.716 mm max**（QVGA 九点） |
| mm 精度 | 1 px ≈ 0.64 mm | 中心处实测 **0.641 mm/px** |
| UART 帧率 | ≈ 识别帧率，无校验错 | 待接 ESP32 实测 |
| 短时丢帧 | ≤ 3 帧补位 | 待记录 |

把实测填进 `docs/test_record.md`（已加标定/UART 栏）。

## 9. 排错

| 现象 | 原因 | 处理 |
|---|---|---|
| `ImportError: ball_config` | lib 没复制/没弹出复位 | 复制 `openmv\lib` 到 U 盘根目录，弹出后复位 |
| 板型显示 H7 / 画面绿紫 | 固件刷成 H7 版 | 重刷 `OPENMV4P/firmware.bin`（见 01 警告） |
| 06 保存失败 | flash 满/目录不存在 | 清空摄像头文件；确认 `/flash` 可写 |
| 内参工具找不到图片 | 图片不在 `calib\chess` | 从摄像头 E: 盘拷到 `calib\chess`，或用 `--images` 指定 |
| 棋盘检测失败很多 | 图糊/反光/太小/角度平 | 重拍，棋盘占满画面、增加倾斜 |
| 内参 RMS 大 | 角点不准 | 重拍；确认方格尺寸和 pattern 正确 |
| 单应残差 > 3 mm | 九点放错/平台不水平/球心偏 | 重采九点；检查 `CALIB_GRID_MM` 顺序 |
| 标定后 mm 符号反/xy 交换 | 坐标定义与实物不一致 | 调整 `CALIB_GRID_MM` 的符号/顺序；07 重采，或 picker 加 `--grid` 重跑 |
| `mm_ok=0` | 超出 `PLATFORM_*` 或 H=None | 改边界；确认已写 H 并重拷 lib |
| UART 没数据 | 接线/共地/波特率/没跑 05 | 查 P4→RX、GND、115200；先跑 `05` |
| 校验错多 | 线太长/干扰/波特率高 | 降速、缩短线、共地、加屏蔽 |
| 未标定就发帧 | `HOMOGRAPHY=None` | 帧 valid=0，先完成第 2/3 步 |
| **mm 突然全错（中心读成 -54,-47）** | `ball_config` 被写回了 640 的 K/H，但标定基准是 QVGA | 核对 `BASE_CAMERA_MATRIX[0][0]`：QVGA 应为 **292.83**，VGA 是 585.67。重跑 §5.2b（带 `--intrinsics 320`） |
| `pick_homography` 报"图片尺寸和内参不一致" | QVGA 图 + 默认 640 内参 | 加 `--intrinsics calib\intrinsics_320x240.json` |
| `calibrate_homography` 报"图像尺寸不一致" | `points.csv`(320) vs 默认 `intrinsics.json`(640) | 这是保护；走 picker 并带 `--intrinsics`，别单独跑 |
| 俯视预览裁得太狠/画面变形 | `rotation_corr` 的 `fov` 默认 60°，实际 44.56° | 09 脚本已按内参自动算 fov；还有富余就用 `ZOOM` 调 |
| 04 的十字总比球慢半拍 | 位置用了 EMA，匀速时稳态滞后 (1-α)/α·Δt | 已改 `PREDICT_BEFORE_FILTER=True`（α-β 预测），滞后 7.8 px → 0 |
| 脱机不自动跑 | main.py 没部署 / 软复位不执行 main.py / IDE 连上就停 | `upload_lib.py --with-main` 后**拔插**冷启动；别开 IDE |
| **01 画面正常，05 一跑就几乎全白** | `init_camera()` 在自动曝光收敛后、锁定前调用了 `cam.saturation()`（08 调参脚本加的 bcs 三连），实测会让 mean 47→96、min 13→80 | 已修：bcs 改到**收敛之前**设置，且值为 0 时跳过。见 `ball_vision.init_camera` |
| `.ps1` 里中文报语法错 | Windows PowerShell 5.1 按 GBK 读无 BOM 的 UTF-8 | 脚本开头保留 UTF-8 BOM（`EF BB BF`），别用工具去掉 |
| 08 画面参数不变 | JSON 不在摄像头 / Settings Editor 保存到了电脑 | 先跑 `upload_camera_settings.py` 上传；或先 Stop 再 Run |
| `apply_camera_settings` 读不到 | 摄像头没有 JSON / IDE 占用 COM | 用 `--source file` 读电脑上的 JSON；或先上传 |
| 调完参阈值又不对 | 曝光/增益/白平衡改变了 LAB 值 | 重新跑 `02_threshold_probe.py`，更新 `THRESHOLDS` |
| **`TypeError: object 'int' isn't a tuple or list`（`get_pixel`）** | 固件 5.0.1 的 `get_pixel(x, y, False)` 分开传参会报这个 | 用 `img.get_statistics(roi=(x, y, 1, 1)).l_mean` 取单点亮度（11 就是这么做的），或传元组 `get_pixel((x, y))` |
| **`SyntaxError` 但那行看着完全正常** | 摄像头 `/flash/lib/*.py` 写坏了（截断或 EIO），MicroPython 把读失败报成语法错 | `upload_lib.py` 现在会读回 + 让摄像头自己 `compile()`，失败自动"删掉重写"3 次；仍失败就拔插重传 |
| **跑到某个函数就 NameError: local variable** | 函数内后面把模块别名当局部变量用了（如 `import ball_vision as v` 之后又写 `v = sum/count`） | 改名（07 已改 `bv`）。`check_scripts.py` 现在会静态查"先用后赋值" |
| 球靠近左边沿识别变差，盖黑卡纸就好 | 台面左边缘有条亮条，`merge=True`+`MERGE_MARGIN=8` 把球和它粘成一个长条，被长宽比拒 | 降 `MERGE_MARGIN` 到 3；或把 `PLATE_MM` 收到亮条以内；或直接黑胶带遮住 |

## 10. 已经通过的离线检查

| 脚本 | 结果 |
|---|---|
| `check_scripts.py`（语法/未定义名字/CSV 列数/**先用后赋值**） | 17 文件全过 |
| `test_ball_core.py` | **23/23**（含"匀速无滞后"、"模糊球锁定后放宽"回归测试） |
| `test_coord_transform.py` | **11/11**（含与 `cv2.undistortPoints` 对比、协议 v3 与拒绝 v2、分辨率挡位换算） |
| `test_calibrate_homography.py` | 4/4 |
| `test_homography_cli.py` | 端到端通过（合成九点 RMS 0.066 mm） |
| `test_pick_homography.py` | 3/3（已去畸变九点 -> H，不重复去畸变） |
| `test_camera_settings.py` | 3/3（相机调参 JSON -> ball_config 字段） |
| `test_calibration_synthetic.py` | 通过（合成棋盘格 12 张，RMS 0.32 px） |

**上传前先跑预检**（能抓出"语法没错但名字未定义"这类上机才炸的问题）：

```bat
%PY% tools\check_scripts.py
```

其余测试：

```bat
%PY% tools\test_ball_core.py
%PY% tools\test_coord_transform.py
%PY% tools\test_calibrate_homography.py
%PY% tools\test_pick_homography.py
%PY% tools\test_camera_settings.py
%PY% tools\test_homography_cli.py
%PY% tools\test_calibration_synthetic.py
```

## 11. 调试与运维工具

### 11.1 俯视预览 `09_birdseye_preview.py`

把整幅图做「去畸变 + 四点单应」，只看平台上的一块矩形，用来肉眼核对标定和球的位置：

- 启动会打印实际可视范围（例如 `x=±87 y=±81 mm`）。**能取多大取决于画面覆盖**：
  脚本按轴分别取最大——x 方向 ±87 mm 在画面内就保 87，y 方向只到 ±81 左右，够不到就自动缩；
- `LENS_STRENGTH`（默认 1.8）：整幅去畸变强度，官方无解析公式，1.0~2.0 之间试，
  标准是"台面上画直的线在预览里也直"；
- `ZOOM`：显示范围缩放（<1 看更多）；
- `FLIP_Y`：`False` = y+ 朝下（与当前 `CALIB_GRID_MM` 一致）；`True` = y+ 朝上（对应"y 向前"的说法）；
- 四个彩色十字（红=左上 绿=右上 蓝=右下 黄=左下）是自检：变换后应落在画面四角；
- `DETECT=False` 只预览不识别，帧率更高。

> 它只是**预览**：四角精确，画面内部仍是单应近似（畸变不是单应），边缘可能差几个像素，别当测量结果用。

### 11.2 相机调参 `08_camera_tune.py`

**滑块面板不在脚本里**，它是 IDE 的一个界面，必须手动打开：

1. 把配置推到摄像头：
   ```bat
   %PY% tools\upload_camera_settings.py
   ```
2. IDE：**Tools → OpenMV Cam Settings Editor → Open Config File** → 选 `openmv/camera_settings.json`，
   面板出现后拖滑块、点 **Save**（Save 只写回**电脑上**这个文件）；
3. 再推一次（第 1 步），`08` 每 15 帧重读一次，约 1 秒内自动生效，不用重启脚本；
4. 调好后写回配置并重部署：
   ```bat
   %PY% tools\apply_camera_settings.py --source camera
   %PY% tools\upload_lib.py
   ```

`--source camera` 读摄像头上的 JSON，`--source file` 读电脑上的（摄像头被 IDE 占用时用）。

**硬规则（都是实测踩出来的）**

| # | 规则 | 原因 |
|---|---|---|
| 1 | 顺序：**曝光 → 增益 → 白平衡 → brightness/contrast/saturation** | 前面的会改画面，后面才调得准 |
| 2 | bcs 三项**保持 0**（0 = 跳过，不调用） | 实测这三个 setter 行为不可预测：同样 `saturation(0)`，可能无影响、可能全黑（mean 0）、可能全白（mean 96） |
| 3 | 改完曝光/增益**必须重跑 02** 更新 `THRESHOLDS` | L 会整体平移 |
| 4 | 验收看串口打印，**不看 `E:` 盘** | MSC 视图有缓存，会看到旧文件 |
| 5 | `apply_camera_settings` 会把曝光/增益写成**正数** | 想保留"开机自动锁定"就别跑它，只把 08 当预览用 |

`08` 启动后会打印一行自检，过曝/全黑当场可见：

```text
[TUNE] image l_mean=47 l_min=13 l_max=100
[TUNE] 曝光看起来正常（台面暗、球亮）
```

### 11.3 脱机部署与清理

```bat
:: 部署脱机自动运行（然后拔插冷启动）
%PY% tools\upload_lib.py --with-main
:: 取消自动运行
%PY% tools\upload_lib.py --remove-main
:: 清理无用文件（先看清单，再去掉 -DryRun）
.\tools\cleanup.ps1 -DryRun
```

### 11.4 板面轮廓 `11_plate_mask.py`

用途与原理见 §7.2。操作就三步：

1. IDE 里打开 `openmv/11_plate_mask.py`，**把球拿开**，点运行；
2. 3 秒倒计时后自动拍一帧，画面出现**绿色边界点**（左右边界），串口打印
   `[11] saved: /flash/plate_mask.txt`；
3. 跑 `03` 或 `05`，启动时会打印 `[VIS] plate mask file: /flash/plate_mask.txt rows=...`。

边界不对时依次检查：

- 看绿点是否贴着板子边缘；整圈错了 → 调 `PLATE_FIND_THRESHOLDS`（灯光变了最常见）；
- 边缘有亮边被漏掉 → 阈值上限 55 调到 60，或把脚本里的 `EXPAND_PX` 改大；
- 想用回标定四边形 → `PLATE_MASK_SHAPE = "polygon"`；想完全关掉 → `PLATE_MASK = False`。

## 参考

- [H7 Plus 引脚/UART3(P4/P5)](https://docs.openmv.io/v5.0.1/zh_CN/openmvcam/quickref/openmv-cam-h7-plus.html)
- [OpenMV 图像保存（BMP 无损）](https://docs.openmv.io/v5.0.1/zh_CN/openmvcam/tutorial/image/io/saving-and-compression.html)
- [v5 `csi` 与 API 变更](https://docs.openmv.io/v5.0.1/changelog/firmware/v5.0.0.html)
- [OpenCV calibrateCamera](https://docs.opencv.org/4.x/dc/dbb/tutorial_py_calibration.html)
