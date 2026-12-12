# EOS R8：从连拍原片到全高画面验证

**目标机身：EOS R8，固件 1.6.0。当前没有可在此固件上安装的版本。**
这里的“全高”指保留相对于 3:2 照片的上下视野，不能靠把 16:9 拉长或补黑边来证明。
4:3 允许左右裁切。请勿将仓库中继承的 R6 安装文件、地址或配置用到 R8 上。
断电并不能保证恢复，写卡期间拔电池还可能损坏数据。这一阶段不需要更改相机固件或启动设置。

| 路径 | 目前能做什么 | 还不能证明什么 |
| --- | --- | --- |
| 原厂 CR3 → 电脑 | 已实测一卷原厂多帧文件；导出 6000×4000 Bayer DNG，生成无声 SDR 预览 | 其余机型或拍摄模式兼容性、传感器实际帧率、长录能力、机内编码 |
| R8 1.6.0 只读模块 | [r8scope](../../ports/r8/R8.160/r8scope.c) 单次接收 RAW 元数据，计算 3:2 和 4:3 窗口；另可分别统计 VSYNC 与 RAW 更新回调 | 尚无已验证的同版本核心，未在相机上运行；回调不等于完整帧 |
| 合成 RAW → MLV 帧块 | [逐帧接收原型](FRAME_SOURCE.md) 申请稳定读取已完成的帧，校验、裁切后释放；有双线程与逐采样回读测试 | 无真实帧源，不生成完整文件，不测机身吞吐 |
| ML LiveView → MLV | 在独立 R8 1.4.0 参考源码上验证低分辨率采样窗口及编译；检查 MLV 文件结构 | 在 1.6.0 上启动、实机视野、丢帧和稳定性 |
| 机内 3:2 / 4:3 MP4 | [同机位实测](FRAMING.md)这段原厂 UHD 保留照片约 84.35% 的高度，连拍约 99.97% | 尚无修改后编码链路或机内 Open Gate 视频验证 |

## 1. 复现已有采样：不用安装 ML

已有手持连拍卷？**不需要复原旧机位**。测量相机直出视频与普通照片的视野时，另拍一组固定机位的照片和视频即可。见[拍摄说明、定位图和自动对齐工具](FRAMING.md)。以下带运动的样片用于核对连拍解码顺序，目的不同。

- **旧照片也可以**：优先同一机位、同一焦段、按拍摄顺序的 2–3 张原始 `.CR3`，普通低速或高速连拍均可。可先试单张 RAW 或 C-RAW，不要双像素 RAW。旧照片可以验证裁切、像素与导出，但不是一个多帧容器。
- **多帧样片**：照片模式，使用全画幅镜头，菜单里打开「拍摄 6」→[佳能 EOS R8「RAW 连拍模式」](https://cam.start.canon/zh/C013/manual/html/UG-04_Shooting-1_0330.html)，选择「启用」，关闭预拍摄。它和驱动模式里的 H/H+ 不是同一件事。请预留至少 4 GB 卡内可用空间；如果「全像素双核 RAW」已启用，先关闭。
- 推荐在自然光下用 M 档、1/250 秒、f/4–5.6、自动 ISO。固定相机，画面四边留明显参照物，让手或其他物体横向移动，完全按下快门约 0.3–0.5 秒即可。参数是取样建议，不是格式要求。
- 在[单张回放左上方](https://cam.start.canon/zh/C013/manual/html/UG-06_Playback_0360.html)确认图像组图标。等写卡结束，**复制卡上的单个原始卷文件**。不要先在机内提取单帧、转 DNG 或经软件重存。若方便，关闭该模式后以相同机位、焦距、对焦距离再拍一张普通 3:2 RAW，作为视野参照。不要把参照帧一起传给 `export`。
- 原片可能包含机身序列号和位置。把素材及输出放在仓库外，工具不上传文件。报告不复制源路径、序列号或位置，但含像素摘要，也不要默认公开。

## 2. 在电脑上检查与导出

以下为 PowerShell，在本分支仓库根目录运行。`inspect` 只需要 Python 3.10+，读容器元数据，不解码 `mdat`。`firmware` 为拍摄时写入的版本提示，未知时为 `null`，不是对当前机身的检测。`bits` 是 CMP1 中的值，不代表实测动态范围。`nominal_fps` 来自主 RAW 轨的时间表，不是传感器实测频率。

```powershell
python tools/r8/r8burst.py inspect ../R8_samples/ROLL.CR3
```

`frames > 1` 表示主 RAW 轨有多个样本，仍须逐帧解码确认。只有一张照片时可以检查，但不能单独导出为一段视频。多条同级主 RAW 轨、机型不符、裁切异常或解码到完全重复的像素时会拒绝导出，而不是猜测。

导出验证环境：Python 3.11、rawpy 0.28.0 / LibRaw 0.22.2、NumPy 2.4.6、tifffile 2026.3.3。预览另需 PATH 中的 FFmpeg（含 libx264）和 ffprobe。先用新文件夹和 `--limit 3`；单帧未压缩 DNG 约 48 MB，30 帧约 1.44 GB。工具不复用已有输出目录。

```powershell
python -m venv ../r8-env
$py = '../r8-env/Scripts/python.exe'
& $py -m pip install -r tools/r8/requirements.txt

# 路径 A：只给一个原厂卷。默认写 DNG，加 --preview 同时出 MP4。
& $py tools/r8/r8burst.py export ../R8_samples/ROLL.CR3 --limit 3 --fps source --verify-dng --preview 3840x2560 -o ../r8-take01

# 路径 B：普通照片显式指定先后顺序，不会按 EXIF 重排。
& $py tools/r8/r8burst.py export ../R8_samples/IMG_0001.CR3 ../R8_samples/IMG_0002.CR3 --fps 25 -o ../r8-stills01
```

- `--fps source` 用主 RAW 轨 `mdhd` 的时间基和 `stts` 的等间隔样本时长确定播放帧率。例如时间基 30000、每帧 1001 个单位时，使用 30000/1001，约 29.97 fps。表缺失、时长不符、变帧率、独立照片序列或帧率不在支持列表时不会猜测；此时请自行指定数值。
- `--fps` 指定**播放速度**，不会测量拍摄间隔、补帧或校正掉帧。低速连拍按 25 fps 播放会加速。无音频。`--mp4-only` 可配合 `--preview` 节省空间。
- `--verify-dng` 会逐张重新打开 DNG，核对尺寸和像素 SHA-256。若不符，不发布该批次的输出目录。该选项不能和 `--mp4-only` 同用。去掉 `--limit 3` 即可处理整卷。
- `dng/` 是相机建议裁切内的 16 位容器 Bayer 样值，不是包含光学黑区的整块传感器数据。DNG 不保留全部 Canon 元数据，也不保证所有剪辑软件都能直接识别为视频。请保留 CR3。
- `review.mp4` 按传感器横向方向输出，第一帧确定白平衡和预览增益，不是 Canon Log 或机内色彩。`1920x1280`、`3840x2560` 保留完整 3:2；`4096x2736` 从 4104×2736 左右各去 4 像素；`3840x2880` 从 4320×2880 左右各去 240 像素。以上预览都不裁上下，不拉伸，不改变 DNG。
- `report.json` 记录各轨道、样本序号、裁切、输出几何和每帧小端 16 位 Bayer 数据的 SHA-256。预览写完后用 ffprobe 解码计数，检查尺寸、方形像素、帧率和单一 H.264 流。摘要不同不能单独证明时间顺序，需再看移动物体的轨迹。

## 3. 验证范围和复现

| 输入 | 结果 | 限制 |
| --- | --- | --- |
| [raw.pixls.us](https://raw.pixls.us/) R8 公开样片 6585（RAW）、6587（C-RAW） | 识别为单张，文件标记固件 1.0.0；6188×4120 中按 `(168,108)` 取 6000×4000，DNG 读回像素一致 | 两张独立照片，不是 1.6.0 实机卷 |
| 公开样片 6588（Dual Pixel RAW） | 多主轨拒绝，未误判为连拍 | 不支持双像素合成 |
| 两段真实 CRX 负载组成的**合成**双帧文件 | 两次解码得到不同样值，DNG 读回一致，可生成预览 | 只测试选帧，不模拟佳能完整卷结构 |
| 原厂 R8 1.6.0 RAW 连拍卷（本地单卷） | 全卷解码，6000×4000 DNG 读回逐帧一致，未发现完全重复的帧；另与内嵌 JPEG 序列交叉验证顺序 | 单一场景，不代表全部设置或长时间视频能力；不公开素材与逐帧摘要 |
| MLV | 在合成文件上核对结构，并单独核对 C 生成的 VIDF 采样 | 未取得 R8 实拍 MLV；检查器不对 RAW 图像解码 |

```powershell
# 标准库用例可单独运行；缺少可选依赖或样片时，相关用例会跳过。
python -m unittest discover -s tools/r8/tests -v

# 可选：只设置手头有的那一项。画面配准测试需 requirements-fov.txt。
$env:R8_TEST_STILLS = '../R8_samples/A.CR3;../R8_samples/B.CR3'
$env:R8_TEST_ROLL = '../R8_samples/ROLL.CR3'
# 可选：具有内嵌 JPEG、细节充足的原厂卷，验证同帧配准。
$env:R8_TEST_JPEG_ROLL = $env:R8_TEST_ROLL
& $py -m unittest discover -s tools/r8/tests -v
```

多帧解码在 `open_file()` **之前**设置 `shot_select`，解包之前再设置一次。仅在打开之后选择样本，在上述测试环境中可能重复解出第 0 帧。集成测试会另用 LibRaw 打开 DNG 逐帧比对像素摘要，不能代替真实原厂卷的人工顺序核对。

## 4. 机身侧：独立源码实验，不是安装包

本仓库继承 R6 工程；**不要**直接在本树套用补丁。参考基线是 [bilalfakhouri 的 R8 源码](https://github.com/bilalfakhouri/magiclantern_simplified/tree/8d47c764d678281f0598632f3b7960edd61ac68e)，见 [`src/raw.c`](https://github.com/bilalfakhouri/magiclantern_simplified/blob/8d47c764d678281f0598632f3b7960edd61ac68e/src/raw.c#L935-L945) 及 `platform/R8.140/`。这不是 1.6.0 数据。

### 面向 1.6.0 的独立检查模块：r8scope

[`r8scope.c`](../../ports/r8/R8.160/r8scope.c) 与下方 MLV Lite 补丁是**两个互相独立**的实验。`R8.160` 放在 `ports/r8/` 下，不是 `platform/` 中的可启动平台。此处没有移植或猜测任何硬件地址。仅用参考树的通用模块头文件和接口做目标文件检查，不代表存在同版本可加载的核心。

- `is_camera("R8", "1.6.0")` 只接受核心报告的这一机型和版本。默认关闭。按 SET 监听一次，5 秒内只接受未变动的 1×、未裁切短片待机；再次按 SET 取消或清除。`RAW LV off` 表示核心报告 RAW 未开启，`Waiting` 表示已开启但尚未收到更新。两者都不主动请求 RAW；等待期间允许其他来源开启 RAW。`Timed out` 只表示没有及时收到事件，不代表不支持全高读出。
- 参考树 `src/raw.c` 只在 RAW 参数更新成功时发出 `CBR_RAW_INFO_UPDATE`，**不是逐帧通知**。菜单关闭时由 `CBR_SECONDS_CLOCK` 检查；重绘和事件本身也核对时间，不接受截止时刻及之后到达的事件。检测到标称帧率、UHD、低分辨率待机或其他受检模式变化即作废。只检查这些采样时刻，不能排除两次检查之间曾切换再复原，也不能替 1.6.0 验证 `is_movie_mode()`。
- 事件回调处于 RAW 信号量内，只复制一次元数据，不等待、不读像素、不写卡、不计算窗口。RAW 未启用、API 版本未知或空缓冲会被拒绝。`Held` 表示历史快照，之后切换模式不会更新；`set` 是标称帧率，读出步长来自核心，都不是独立测量。
- 独立的 `R8 LV events` 默认也关闭。SET 开始统计，首次满 5 秒的秒回调或菜单轮询封存两项计数，显示实际经过的毫秒数。`V` 是 VSYNC 回调次数，`RAW` 是元数据更新次数。再次 SET 取消或清除。轮询发现模式变化、超过 6500 ms 未封存或任一计数超过 1023 时，样本作废。VSYNC 内不读时钟、不调相机接口。[为什么不能把 V 当成帧数](FRAME_SOURCE.md#参考源码核对)。
- [`geometry.c`](../../ports/r8/R8.160/geometry.c) 校验 14 位打包、行跨度、帧长度、有效区及采样步长。按 `(宽 × 横向步长) : (高 × 纵向步长)` 分别求精确 3:2 和 4:3 的最大内接窗口，并对齐到 8 像素列组、偶数行和 16 字节负载。另算保持有效区全宽做 3:2 至少还差多少行（不含对齐损耗）。即使差 0 行，也不能证明当前视野等同照片。
- **两个测试用例，不是 1.6.0 实测**：用 1.4.0 参考待机几何输入，得到 1992×664 和 1760×660 的存储窗口，纵向步长是横向的两倍。用假设的方形采样 3840×2160 输入，3:2 只能内裁到 3240×2160；若要保留全宽，还差 400 行。两种情况下都没有多读出一行。

**另一个编译参考**：[DangLamTung 的 R8.150 树](https://github.com/DangLamTung/magic-lantern-r8_build150/tree/5db1f71cd7609b1c0cdbd8daa905258ff6b4a7bc/platform/R8.150) 的 `features.h` 定义了 `CONFIG_RAW_LIVEVIEW`，但 [读出说明](https://github.com/DangLamTung/magic-lantern-r8_build150/blob/5db1f71cd7609b1c0cdbd8daa905258ff6b4a7bc/src/raw.c#L950-L959) 仍标注 1.4.0。该提交用于核对回调来源与 `r8scope` 的接口编译检查，不用于录制补丁、启动或实测推断。[reticulatedpines 的这个提交](https://github.com/reticulatedpines/magiclantern_simplified/tree/142472e95054d73640f50789ac0fd66325499d82/platform) 有 `RP.160`，不是 `R8.160`。这几棵树均未提供匹配的 1.6.0 平台。

### 从帧完成通知到短时录制缓冲

[`stream.c`](../../ports/r8/R8.160/stream.c) 在 `take.c` 前增加了一个深度为 2 的通知队列。回调只提交帧标识，工作线程必须拿到同一帧的稳定读取权，才能复制。缓冲已被复用、序号异常、队列满或超时都中止，不补帧。**不把 `r8scope` 的事件接到录制入口**。详见[帧源接口、实机前提和测试范围](FRAME_SOURCE.md)。

### 短时 RAW 缓冲：合成帧实验

[`take.c`](../../ports/r8/R8.160/take.c) 是独立的 C 数据处理代码，**没有接到 `r8scope`、相机内存或写卡接口**。调用方必须提供已完成、可由 CPU 读取且复制期间保持稳定的帧，以及独立的输出内存。`CBR_RAW_INFO_UPDATE` 不符合这个约定。参考树中也存在 CPU 无法直接寻址的缓冲区；不能把地址直接传给此原型。

- `r8_take_begin` 按 `geometry.c` 规划选中的 3:2 或 4:3 窗口，为 2–60 帧检查整段空间、对齐和有效模式。帧率显式传入（单位 1/1000 fps），不能从菜单上的 24 或 30 判断是整数还是分数帧率。60 帧只是软件测试上限，不是机身容量。
- `r8_take_push` 先检查源帧尺寸、输入输出重叠、模式、源序号和微秒时间戳。单帧间隔偏差或累计漂移达到半帧就中止；不补帧，不覆盖前帧。随后从每行复制完整的 8 像素组，不解码也不换位序，写入 64 字节头区和 512 字节对齐的 VIDF 帧块。失败、取消和完成后都不再写入，需显式重新开始。这是单生产者同步复制，不是实时队列。
- [`test_take.c`](../../ports/r8/test_take.c) 生成合成帧。Python 只为集成测试构造文件级元数据，帧头和负载来自编译后的 C 代码。针对以下两个低分辨率用例，按参考用的 LSB-first 14 位格式独立解包，各 3 帧，共核对 7,452,864 个采样值。不能据此判断 1.6.0 的位序或覆盖范围。

| 仅用于测试的输入 | 选择 | 存储宽×高 / 左上角 | 每帧含对齐的字节数 |
| --- | --- | --- | ---: |
| 2064×688，步长 3×6 | `fit-3x2` | 1992×664 / (64,18) | 2,315,264 |
| 同上 | `fit-4x3` | 1760×660 / (176,20) | 2,033,152 |
| 假设的 6000×4000，步长 1×1 | 3:2 大帧字节比对，2 帧 | 6000×4000 / (0,0) | 42,000,384 |

以 29.97 fps 作预算，上表仅帧块分别需要约 **69.4、60.9、1258.8 MB/s**（十进制，不含文件级元数据、源帧缓冲与额外复制）。这是算术需求，不是存储卡测速或实机可达帧率。假设的 6000×4000 帧不来自 CR3 或已知 LiveView，也不是 MLV 检查器支持的低分辨率配置。

### 1.4.0 参考实验：MLV Lite

- 参考代码描述电影低分辨率待机时 2064×688、3×6 采样，普通 FHD 为 2064×1168，UHD 为 6192×3496。变焦时的 6192×4120 不是持续全高录制的证据。照片 CR3 与 LiveView 行宽也不能互换。
- [`r8_gate.h`](../../ports/r8/r8_gate.h) 只计算与校验几何。预期待机有效区为 `[52,2064) × [16,684)`，14 位打包、行跨度 3612 字节。按 8 像素列组、Bayer 相位和 16 字节负载对齐后，窗口为 `(56,18)` 起的 **2008×664**。纵向显示拉伸 2 倍约为 2008×1328，不是原生 1328 行，也不是精确 3:2 或 4K。
- [`mlv_lite.patch`](../../ports/r8/mlv_lite.patch) 为现有 MLV Lite 添加默认关闭的会话选项。`Inspect` 显示现有状态，阻止本模块触发 RAW 录制；它不代表整个 ML 或相机只读。`Low RAW` 仅对参考 1.4.0 开放，拒绝代理、变焦、裁切、冲突设置和不匹配的读出或缓冲区。即便未来具备兼容核心，1.6.0 在此实验中也仅开放 `Inspect`。`OFF` 不改变上游的正常录制入口。
- 源码不包含 1.6.0 启动支持，不移植 R6 寄存器表，也不主动切换到新传感器读出模式。现有录制模块涉及实时缓冲区、写卡等操作，不能由通过编译推断其安全。

### 复现编译与测试

以下仅在电脑端检查。工作目录需在其他 Git 仓库之外；`stage.py` 从指定提交导出全新目录，不改动参考工作树。若已有准确基线的本地克隆，可跳过前两行。

```powershell
git clone --no-checkout https://github.com/bilalfakhouri/magiclantern_simplified.git ../r8-ref
git -C ../r8-ref checkout --detach 8d47c764d678281f0598632f3b7960edd61ac68e

# 1.6.0 目标：用模拟的 ML 事件测试菜单和算法，再独立编译 ARM 对象。
cc -std=c11 -Wall -Wextra -Werror ports/r8/test_scope.c ports/r8/R8.160/geometry.c -o ../scope-test.exe
& ../scope-test.exe
python ports/r8/check_arm.py ../r8-ref --target r8scope

# 独立内存实验：不使用 ML 树。宿主端大帧测试约需 130 MB 额外内存。
cc -std=c11 -Wall -Wextra -Werror -O2 ports/r8/test_take.c ports/r8/R8.160/take.c ports/r8/R8.160/geometry.c -o ../take-test.exe
& ../take-test.exe
python ports/r8/check_arm.py --target take

# 独立队列实验。若无 pthread，去掉 -DR8_TEST_THREADS -pthread 即可跳过双线程压力测试。
cc -std=c11 -Wall -Wextra -Werror -O2 -DR8_TEST_THREADS -pthread ports/r8/test_stream.c ports/r8/R8.160/stream.c ports/r8/R8.160/take.c ports/r8/R8.160/geometry.c -o ../stream-test.exe
& ../stream-test.exe
python ports/r8/check_arm.py --target stream
# 仅指向自己刚编译的宿主端测试程序；Python 会执行它们并在临时目录回读两种帧块。
$env:R8_TEST_TAKE = (Resolve-Path ../take-test.exe).Path
$env:R8_TEST_STREAM = (Resolve-Path ../stream-test.exe).Path
python -m unittest discover -s tools/r8/tests -p test_formats.py -k TestMLV -v

# 可选：独立检查另一棵参考树。仍只编译观察模块，并未放开机型过滤。
git clone --no-checkout https://github.com/DangLamTung/magic-lantern-r8_build150.git ../r8-ref150
git -C ../r8-ref150 checkout --detach 5db1f71cd7609b1c0cdbd8daa905258ff6b4a7bc
python ports/r8/check_arm.py ../r8-ref150 --target r8scope

# 单独复现 1.4.0 参考补丁，不依赖上面的检查模块。
python ports/r8/stage.py ../r8-ref ../r8-staged
cc -std=c99 -Wall -Wextra -Werror ports/r8/test_gate.c -o ../gate-test.exe
& ../gate-test.exe
python ports/r8/check_arm.py ../r8-ref
```

`cc` 可替换为 `zig cc`。`check_arm.py` 另需 `arm-none-eabi-{gcc,ld,nm,size}`（本地验证为 GCC 7-2017q4），及上游 README 生成工具 `python3`、`rst2html`（docutils）、`sh`、`cat`、`grep`、`sed` 在 PATH 中。检查在临时目录编译、执行 `ld -r` 并检查符号。`--target r8scope` 使用 ARMv7-A 以支持无锁状态交接，仅编译检查模块和几何计算，不应用录制补丁；还核对外部符号白名单。默认 `mlv_lite` 检查仍使用 ARMv5TE。两种参考树还用 [`test_layout.c`](../../ports/r8/test_layout.c) 静态核对 MLV 结构长度和字段偏移，不链接到观察模块。`--target take` 只需 ARM 工具链和 Python，单独编译 `take.c` 与 `geometry.c`；`--target stream` 在此基础上加入 `stream.c`。两者仅允许整除与内存复制、填充等运行库符号。以上都不生成安装文件，不验证核心接口能否解析、实时行为或设备兼容性。模拟测试使用 4096 组不同步长、起点组合，与逐个枚举合法宽度的结果交叉验证；这不是 4096 帧实拍。

今后如取得上述 1.4.0 MLV Lite 配置的实拍文件，可用 `python tools/r8/check_mlv.py TAKE.MLV TAKE.M00` 按顺序传入全部分卷（单文件省略 `.M00`）。默认 `--profile legacy` 只接受上文 2008×664 的旧配置。`--profile fit-3x2` 或 `--profile fit-4x3` 分别检查表中两种合成配置，不能互换，不自动猜测。检查器核对头、序号、时间戳、块长度和已知几何，不解码画面；只有另行运行的合成集成测试比对采样值。`fileCount=0` 时无法仅靠头部证明最后一个分卷没有丢失。

**下一步：**先核实可审查的 R8 1.6.0 核心、模块接口和退出方式，再对比低分辨率与正常短片待机的 RAW 有效区、采样步长及回调计数。该版本的帧完成、缓冲持有、释放、缓存一致性与实际位序需要独立验证，之后才考虑低分辨率短时 MLV。机内 MP4 需另做编码、回放、上下视野、持续帧率和稳定性验证，不能由照片或低分辨率 MLV 推断。

## 来源与贡献说明

沿用仓库 [GPL 许可](../../COPYING)。新增 R8 工具、测试、源码补丁和说明由 OpenAI Codex 生成，尚待人工审查。本实验分支不代表官方 Magic Lantern 发布，也不作为上游投稿；参见 [LLM_POLICY.md](../../LLM_POLICY.md)。原始照片、相机固件和编译物均不在本次 R8 提交内。
