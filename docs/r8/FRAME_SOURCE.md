# R8：什么时候可以复制一张 RAW？

**只有帧源能够确认这一帧已经写完、CPU 读得到最新数据、复制期间不会被覆盖，才可以读像素。** 当前只用合成帧模拟这个约定。没有可用的 R8 1.6.0 帧源实现，也没有把以下代码接到相机。

## 参考源码核对

| 信号或接口 | 在固定版本源码中看到了什么 | 还缺什么 |
| --- | --- | --- |
| `CBR_RAW_INFO_UPDATE` | 1.4.0 参考树在 [更新参数成功](https://github.com/bilalfakhouri/magiclantern_simplified/blob/8d47c764d678281f0598632f3b7960edd61ac68e/src/raw.c#L1520-L1532) 或 [初次启用并成功更新](https://github.com/bilalfakhouri/magiclantern_simplified/blob/8d47c764d678281f0598632f3b7960edd61ac68e/src/raw.c#L2618-L2636) 时通知模块 | 没有逐帧身份和读取权；不能在这里复制画面 |
| 1.4.0 参考树的 `CBR_VSYNC` | [传感器状态事件](https://github.com/bilalfakhouri/magiclantern_simplified/blob/8d47c764d678281f0598632f3b7960edd61ac68e/src/state-object.c#L224-L231) 可以驱动 VSYNC；[模块接口](https://github.com/bilalfakhouri/magiclantern_simplified/blob/8d47c764d678281f0598632f3b7960edd61ac68e/src/module.h#L52-L62) 要求回调内不要做重处理 | 不提供可锁定的对应源帧；不能外推到别的固件 |
| 1.5.0 参考树的 `CBR_VSYNC` | [平台头文件](https://github.com/DangLamTung/magic-lantern-r8_build150/blob/5db1f71cd7609b1c0cdbd8daa905258ff6b4a7bc/platform/R8.150/include/platform/state-object.h#L33-L37) 停用了上述事件路径；[RAW 启用代码](https://github.com/DangLamTung/magic-lantern-r8_build150/blob/5db1f71cd7609b1c0cdbd8daa905258ff6b4a7bc/src/raw.c#L2543-L2552) 启动[按帧率估算周期的定时任务](https://github.com/DangLamTung/magic-lantern-r8_build150/blob/5db1f71cd7609b1c0cdbd8daa905258ff6b4a7bc/src/state-object.c#L128-L197) | 即使计数均匀也不能证明有相同数量的传感器读出或完整帧 |
| MLV Lite 的槽位 | 1.4.0 参考树的 [get_free_slot / release_slot](https://github.com/bilalfakhouri/magiclantern_simplified/blob/8d47c764d678281f0598632f3b7960edd61ac68e/modules/raw_video/mlv_lite/mlv_lite.c#L551-L604) 借出的是**空的输出槽**；[两个全尺寸源指针](https://github.com/bilalfakhouri/magiclantern_simplified/blob/8d47c764d678281f0598632f3b7960edd61ac68e/modules/raw_video/mlv_lite/mlv_lite.c#L1705-L1736) 可能指向同一缓冲 | 不是获取并固定已完成源帧的接口；不能凭两个下标假定双缓冲 |
| `SLOT_FULL` | 1.4.0 参考树的 [DIGIC X 矩形复制](https://github.com/bilalfakhouri/magiclantern_simplified/blob/8d47c764d678281f0598632f3b7960edd61ac68e/src/edmac-memcpy-dx.c#L352-L396) 同步执行，失败可返回空值；[调用处](https://github.com/bilalfakhouri/magiclantern_simplified/blob/8d47c764d678281f0598632f3b7960edd61ac68e/modules/raw_video/mlv_lite/mlv_lite.c#L2950-L2979) 在设置此状态前没有按返回值区分成功与失败 | 单独这个状态不能证明有效像素已复制；不代表已在实机观测到坏帧 |

因此只读模块的 `R8 LV events` 和 `R8 RAW snapshot` 都是诊断手段，不是录制触发器。计数采样与模式检查在菜单和秒时钟轮询时结束；它们可能漏掉两次检查之间来回切换的模式。零次 RAW 更新不等于没有 RAW 数据。

## 接收约定

[`stream.h`](../../ports/r8/R8.160/stream.h) 与 [`stream.c`](../../ports/r8/R8.160/stream.c) 不依赖 ML。一个串行通知源、一个消费线程，可另有取消请求。没有动态分配、主动请求 RAW、文件操作或硬件访问。

1. `r8_stream_begin` 检查整段预分配输出，生成本次会话号。帧源在**订阅时**记住它。深度为 2 的队列只存标识，既不存指针也不取得缓冲所有权；它不意味着相机有两个可读缓冲。
2. 仅在已知写入成功后调用 `r8_stream_ready`。标识含会话、槽号、该槽的复用代次、源序号。旧会话忽略；本次重复、乱序、跳号或队列满时停止，不覆盖未处理项。达到约定帧数后不再接收。源序号允许 32 位自然回绕。
3. 工作线程反复调用 `r8_stream_step`，每次最多处理一帧。`try_hold` 必须从帧源取得真实身份、采集时间与模式。无法阻止重写就应返回失败，不能用检查两次指针是否相同来代替。成功取得读取权后，即使身份不符、数据不完整、模式变化或中途取消，也只调用一次 `release`。未取得读取权则不释放。
4. 只有标识匹配、数据完整、CPU 可读、缓存一致且源帧在释放前稳定时，才由 [`take.c`](../../ports/r8/R8.160/take.c) 同步复制。四项标志是对提供方的要求，并不能在硬件上实现这些保证。原子操作仅用于线程间交接，也不能检测不同虚拟地址指向同一物理页的情况。
5. 采集时间戳用来检查源帧节奏。另用单调微秒时钟检查从开始或上次提交至本次提交的耗时，达到 100 ms 即停止。这是实验阈值，不是实测机身极限。空队列也必须轮询；不能靠它打断阻塞的驱动调用。
6. `r8_stream_cancel` 仅请求停止。工作线程须返回终态，所有回调退出后才能复用或释放存储。取消与复制重叠时，未提交槽内可能已有字节；**只有工作线程返回 `R8_COMPLETE` 才能使用整段结果**。不能按内存中是否出现 `VIDF` 认定成功。

## 已验证与未验证

[测试代码](../../ports/r8/test_stream.c) 在释放时立即改写源缓冲。除故障注入外，双线程用例让两个输入槽轮换，分别按两种画幅处理，64 轮各 60 张小型合成帧，逐行核对输出。另对 2064×688 参考几何的两种裁切各做 3 帧独立 14 位解包比对。运行方式见[编译与测试](README.md#复现编译与测试)。

双线程压力测试中生产者会等空位，时间戳也是合成的。它验证发布、复用和复制次序，**不测吞吐、无丢帧时长或相机写卡能力**。`check_arm.py --target stream` 仅编译、可重定位链接并检查外部符号，不把队列链接进只读模块。

下一次真机验证的前提是同版本、可审查且有退出和恢复方案的核心。首轮只核对已有短片待机状态的元数据与回调计数，不做像素抓取。要启动短时采集，仍需同版本证据确认上面四项保证、真实源序号、时间戳和打包位序；任一未知都不应接入。
