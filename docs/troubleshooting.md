# 排障表（报错 → 原因 → 动作）

AI 遇错先查本表，再进源文档；新坑解决后加行。

| # | 症状 / 报错 | 原因 | 动作 | 源 |
|---|---|---|---|---|
| 1 | `bus transaction failed: ID 200 requires FT6 firmware (06 00 00 00 f2); flash FT6 before enabling IMU` | IMU 小板固件不是 FT6 协议 | 先烧 FT6 再启 IMU；诊断与更新见源文档 | `docs/仅接IMU的独立诊断与软件更新-20261030.md`、`调试记录.md` |
| 2 | sync_read 撞帧 / #20 丢帧 | ID 200 未排最后 | 已修（1d1ee0a）；复现查 `tools/servo-web/server.py` sync_read 顺序 | commit 1d1ee0a |
| 3 | 舵机「回成功但没执行」 | HD-1910 不认扭矩开关写 128 等协议差异 | 看 `logs/servo-web-日期.log` 原始收发；校准走 0x0B | `tools/servo-web/README.md` |
| 4 | `duck-xxxx.local` 打不开 | 不同 WiFi / mDNS 未解析 | 同 WiFi 重试；或直接用 IP；**不用配 hosts** | `docs/上手指南/SD卡烧录步骤.md` |
| 5 | 热点连上但配网页打不开 | 地址/连接顺序错 | `http://10.42.0.1:8000/`；手机保持热点连接直到配网完成 | 同上 |
| 6 | Studio 一直「启动中」 | 旧 fork 启动报告不清 | 查 robotd/镜像版本；假 robotd 用 `--commissioning-stuck-status` 复现 | `software/studio/README.md` |
| 7 | 串口打不开 / 被占 | servo-web、FD、robotd 抢串口 | 舵机页「交还主程序」；体检前关调试台；别手动 start robotd | `software/studio/README.md` |
| 8 | 校准差 ~180° | 方向 ± 反或舵盘装半圈 | 先核 ±（扭矩关掰一点看 3D 同向）再校 | `tools/servo-web/README.md` |
| 9 | 镜像 SHA256 不符 | 下载损坏或拿错文件 | 重下对应主板镜像并校验；不符的旧文件勿用 | README「按主板下载镜像」 |
| 10 | Studio 退出后舵机仍保持 | 设计如此（退出不卸力） | 舵机页接管总线后卸力；见 `servo-session.json` 提示条 | `software/studio/README.md` |
| 11 | 端到端语音完全不响应、云端只 `session updated` 无任何 `speech_started` | **ADC HPF Cut-off=Disabled**，咪头直流偏置（实测~12000）饱和输入级淹没人声；codec 复位/alsa-restore 会关回 HPF | 启用 ADC HPF（`amixer cset name='ADC HPF Cut-off' 1,1`）＋合适增益；duck-voice 启动已固化（`set_capture_gain`）。麦克风/云端/电池均正常时优先查此项 | `software/duck-voice/voice_runtime.py`、`踩坑记录.md` |
| 12 | 外接咪头能触发云端但**转写为空**、模型瞎聊不执行动作 | 外接 J2/J9 那路 40Hz 电气干扰（接地环路/电源纹波串入咪头线）损坏语音，webrtcdsp 降噪救不回 | 硬件查接地/屏蔽/咪头偏置滤波，或换 USB 麦/新咪头；**板载 Mic3R 清晰可用**。诊断：录音频频谱看 40Hz 谐波、空输入对照 | `调试记录.md`、`software/duck-voice/voice_denoise.py` |
| 13 | **动作指令偶尔失效**（对话正常，运动有时不执行） | 待查：①转写偶尔不清→模型没听懂运动意图改聊天；②VAD 提前断句截断指令；③模型偶尔不调工具；④守卫拒绝（模式/扭矩/手柄/避障） | 看日志 `用户说:`（转写是否完整正确）＋`tool:`（是否调用、accepted/reason）＋`function_call_arguments.done`（模型有没有调工具）定位是哪一环 | `software/duck-voice/voice_runtime.py`、`voice_tools.py` |
| 14 | 会话超时重开后采不到声、`arecord`/`gst-launch` 进程累积 | 采集线程跨会话泄漏，旧 arecord 独占麦克风后续会话打不开 | 已修：会话关闭 `stop_capture()` 终止 arecord/降噪＋线程退出（`voice_runtime.py`） | commit 见 `调试记录.md` |
| 15 | **前方明明没东西，鸭子却说有障碍、拒绝前进**（`tool:` 里 `avoided:true`） | ①`front` 取成了视场边缘列（第 1 列多为无效/斜射桌面，旧镜像还取第 7 列＝脸壳自遮挡恒 32~68mm）；②读侧只滤 <30mm，整列自遮挡漏进来；③执行器吃的是**滞后的** `last_decision`，一次误判永久锁死；④中心 4 格取 `min()`，被 VL53L5CX 单格串扰毛刺骗（空场 820 帧里 39 帧有一格凭空掉到 157~320mm，其余三格不动）；⑤「连续 N 帧同判」在断流分支上写成引用别名 → 决策再也不提交，日志像卡死 | 升级 duck-voice 后用 `tof_probe.py` 标定分区；判定改「中心 2×2 比邻域凸出 ≥contrast_mm」，代表值取**第 2 小**（两格同意才算，`DUCK_AVOID_AGREE`）；否决改 `decide_now()`，断流 >stale_s 放行；急停改**时间窗投票**；先看 `journalctl -u duck-voice | grep 避障心跳`：`帧龄未知`＝数据没接上（查 tofd 订阅），`帧龄 0ms 而票 0/N`＝流好着、判定没被毛刺骗；detail 里的四格 `[a,b,c,d]` 直接看出哪一格在跳；临时关掉 ``"avoidance": {"enable": false}` 或 `DUCK_AVOID_ENABLE=0` | `docs/ToF避障分区.md`、`调试记录.md` |
| 16 | 让鸭子「捡东西」时只弯腰、不张嘴 | `ground_pick` 策略是 14 维动作，跳过嘴舵机；所装 `robotd` 又没有按拾取相位驱动嘴，嘴只能保持原意图 | 先核对 `robotd` 是否含 `ground_pick_mouth`（`deployment-info` 应为 `replica-imu-verify-control.48`）；P0 已随 `2026.12.19` 安装，默认 `0.88/0.30`，配置设 `0.0` 可关闭（补丁与说明见 `software/firmware-overrides/robotd/ground-pick-mouth.md`）；安装后运行核验通过，站立实机时序/控制权/稳定性验收待做。这只修同步张嘴；要真正夹起物体需另装 HD-1910 `ground-grasp` 策略 | `docs/拾取不张嘴-调研与方案.md`、`software/firmware-overrides/robotd/ground-pick-mouth.md`、`docs/state.md` |
| 17 | 音量已 100%、Line mixer 已满载，真实千问回复仍明显偏小 | 千问 Tina 源语音约 −21.9 LUFS、峰值 −6.9 dBFS，能量集中在约 565 Hz；旧 +6 dB 按整块峰值缩放，峰值触顶后加增益几乎无效，小喇叭 1–4 kHz 又不足 | 先查 `volume.json` 未静音且 PCM 127 / Line DAC 118 / Line 9；再确认 `voice_runtime.py` 为 100 Hz 高通＋1.6k/3.2k presence EQ＋+10 dB＋软限幅的 `PlaybackDsp`。真机同位置回录应从约 −23.9 到 −18.3 LUFS；`DUCK_VOICE_PLAY_GAIN_DB=0` 可旁路诊断 | `调试记录.md`、`踩坑记录.md`、`software/duck-voice/voice_runtime.py` |
