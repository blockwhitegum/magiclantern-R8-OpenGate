# EOS R8：从连拍原片到全高画面验证

**目标机身：EOS R8，固件 1.6.0。当前没有可在此固件上安装的版本。**
这里的“全高”指保留相对于 3:2 照片的上下视野，不能靠把 16:9 拉长或补黑边来证明。
4:3 允许左右裁切。请勿将仓库中继承的 R6 安装文件、地址或配置用到 R8 上。
断电并不能保证恢复，写卡期间拔电池还可能损坏数据。这一阶段不需要更改相机固件或启动设置。

| 路径 | 目前能做什么 | 还不能证明什么 |
| --- | --- | --- |
| 原厂 CR3 → 电脑 | 已实测一卷原厂多帧文件；导出 6000×4000 Bayer DNG，生成无声 SDR 预览 | 其余机型或拍摄模式兼容性、传感器实际帧率、长录能力、机内编码 |
| ML LiveView → MLV | 在独立 R8 1.4.0 参考源码上验证低分辨率采样窗口及编译；检查 MLV 文件结构 | 在 1.6.0 上启动、实机视野、丢帧和稳定性 |
| 机内 3:2 / 4:3 MP4 | 已有[同机位画面范围测量工具](FRAMING.md)，可对照照片、连拍和原厂 UHD | 尚无 R8 编码链路或实机视频验证 |

## 1. 采样：不用安装 ML

已有手持连拍卷？**不需要复原旧机位**。测量相机直出视频与普通照片的视野时，另拍一组固定机位的照片和视频即可。见[拍摄说明、定位图和自动对齐工具](FRAMING.md)。以下带运动的样片用于核对连拍解码顺序，目的不同。

- **旧照片也可以**：优先同一机位、同一焦段、按拍摄顺序的 2–3 张原始 `.CR3`，普通低速或高速连拍均可。可先试单张 RAW 或 C-RAW，不要双像素 RAW。旧照片可以验证裁切、像素与导出，但不是一个多帧容器。
- **最需要的样片**：照片模式，使用全画幅镜头，菜单里打开「拍摄 6」→[佳能 EOS R8「RAW 连拍模式」](https://cam.start.canon/zh/C013/manual/html/UG-04_Shooting-1_0330.html)，选择「启用」，关闭预拍摄。它和驱动模式里的 H/H+ 不是同一件事。请预留至少 4 GB 卡内可用空间；如果「全像素双核 RAW」已启用，先关闭。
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
| MLV | 仅通过合成块测试 | 未取得 R8 实拍 MLV；检查器不对 RAW 图像解码 |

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

- 参考代码描述电影低分辨率待机时 2064×688、3×6 采样，普通 FHD 为 2064×1168，UHD 为 6192×3496。变焦时的 6192×4120 不是持续全高录制的证据。照片 CR3 与 LiveView 行宽也不能互换。
- [`r8_gate.h`](../../ports/r8/r8_gate.h) 只计算与校验几何。预期待机有效区为 `[52,2064) × [16,684)`，14 位打包、行跨度 3612 字节。按 8 像素列组、Bayer 相位和 16 字节负载对齐后，窗口为 `(56,18)` 起的 **2008×664**。纵向显示拉伸 2 倍约为 2008×1328，不是原生 1328 行，也不是精确 3:2 或 4K。
- [`mlv_lite.patch`](../../ports/r8/mlv_lite.patch) 为现有 MLV Lite 添加默认关闭的会话选项。`Inspect` 显示现有状态，阻止本模块触发 RAW 录制；它不代表整个 ML 或相机只读。`Low RAW` 仅对参考 1.4.0 开放，拒绝代理、变焦、裁切、冲突设置和不匹配的读出或缓冲区。即便未来具备兼容核心，1.6.0 在此实验中也仅开放 `Inspect`。`OFF` 不改变上游的正常录制入口。
- 源码不包含 1.6.0 启动支持，不移植 R6 寄存器表，也不主动切换到新传感器读出模式。现有录制模块涉及实时缓冲区、写卡等操作，不能由通过编译推断其安全。

以下仅在电脑端检查。工作目录需在其他 Git 仓库之外；`stage.py` 从指定提交导出全新目录，不改动参考工作树。若已有准确基线的本地克隆，可跳过前两行。

```powershell
git clone --no-checkout https://github.com/bilalfakhouri/magiclantern_simplified.git ../r8-ref
git -C ../r8-ref checkout --detach 8d47c764d678281f0598632f3b7960edd61ac68e
python ports/r8/stage.py ../r8-ref ../r8-staged
cc -std=c99 -Wall -Wextra -Werror ports/r8/test_gate.c -o ../gate-test.exe
& ../gate-test.exe
python ports/r8/check_arm.py ../r8-ref
```

`cc` 可替换为 `zig cc`。`check_arm.py` 另需 `arm-none-eabi-{gcc,ld,nm,size}`（本地验证为 GCC 7-2017q4），及上游 README 生成工具 `python3`、`rst2html`（docutils）、`sh`、`cat`、`grep`、`sed` 在 PATH 中。它在临时目录编译三个源文件、执行 `ld -r` 并检查新增符号。不生成可安装文件，不验证核心接口解析、实时行为或设备兼容性。

今后如取得此配置的实拍文件，可用 `python tools/r8/check_mlv.py TAKE.MLV TAKE.M00` 按顺序传入全部分卷（单文件省略 `.M00`）。它核对头、序号、时间戳、载荷长度和已知几何，不验证画面本身。`fileCount=0` 时无法仅靠头部证明最后一个分卷没有丢失。

**后续判据：**进一步用同机位静态图核对视野，补测更多原厂卷；独立取得适配 1.6.0 的可靠核心及同版本读出测量后，才有依据评估连续 MLV。机内 MP4 需另做编码、回放、上下视野、持续帧率和稳定性验证，不能由照片或低分辨率 MLV 推断。

## 来源与贡献说明

沿用仓库 [GPL 许可](../../COPYING)。新增 R8 工具、测试、源码补丁和说明由 OpenAI Codex 生成，尚待人工审查。本实验分支不代表官方 Magic Lantern 发布，也不作为上游投稿；参见 [LLM_POLICY.md](../../LLM_POLICY.md)。原始照片、相机固件和编译物均不在本次 R8 提交内。
