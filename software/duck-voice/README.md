# duck-voice · 端到端实时语音桥

原生端到端语音（千问 Qwen-Omni-Realtime，音频进音频出，板侧不拼 ASR/TTS）＋语音控制全生命周期＋图像识别。
设计与决策见 [`docs/端到端语音方案.md`](../../docs/端到端语音方案.md)。

## 现状（阶段 1＋2＋3 核心，仿真验证）

- `duck_voice.py`：纯逻辑（`test_duck_voice.py`，14 项）——响应分流、固定短语映射、手柄活跃仲裁、WSS 协议消息、配置读取。
- `voice_tools.py`：**受控工具执行器**（`test_voice_tools.py`）——活跃手柄仲裁、模式/扭矩守卫、
  工具→robotd RPC、卸力回读确认、关机维护守卫、叫声与嘴巴张合、音量控制。
- `voice_client.py`：**WSS 客户端＋会话编排**——RealtimeClient（websockets）＋VoiceSession（建会话/执行工具/响应分流）。
- `mock_realtime.py`＋`test_voice_session.py`：**仿真台**——mock 千问 WSS＋假 robot，无真云端/真鸭子
  跑通「建会话→前进→固定短语并抑制模型音频」「对话→模型音频」「手柄活跃→让位」「卸力→回读＋固定短语」。
- `voice_avoid.py`：**本地避障反射**（`test_voice_avoid.py`，35 项）——ToF 中心 2×2 与邻域比**局部凸出**→停，
  中心代表值取**第 2 小**（至少两格同意，拒单格串扰毛刺），NPU `region=center` 补盲；命令否决走
  `decide_now()`（只看当下这一帧），后台急停用**时间窗投票**滞後（进/出各要 `confirm` 票，跳变发一次
  `robot.stop`），断流超 `stale_s` 一律放行；决策带 `帧龄/票数/stale`，日志每 5s 一条心跳。
  已接进执行器作**最高优先否决**（先于手柄仲裁）。
  分区/阈值/标定见 [`docs/ToF避障分区.md`](../../docs/ToF避障分区.md)。
- `voice_tof.py`＋`tof_probe.py`：订阅 tofd `tof.stream` 出 8×8 帧（`status`＋盲区过滤，`test_voice_tof.py` 8 项）；
  `tof_probe.py` 是真机分区标定探针——采基线后手放正前方，直接吐 `DUCK_AVOID_FRONT/RING`（`test_tof_probe.py` 6 项）。
- `duck-voice.service`：systemd 单元（集成后启用）。
- `voice_volume.py`：**语音音量**（`test_voice_volume.py`，15 项）——逻辑 0–100 映射到喇叭真正在的 **Line 链路**：
  `PCM 127`（数字级恒最大）＋`Line DAC 0–118`（0 dB @118）＋`Line Playback Volume 0–9`（+9 dB @9），
  绝不改麦克风 PGA；`set/up/down/mute/unmute`；状态原子写 `/var/lib/duck-voice/volume.json`
  （systemd `StateDirectory=duck-voice`），重启 `prepare()` 恢复；硬件/文件失败回滚。
  **0–100 的 100 就是硬件上限**（与开机脚本 `aic3104-init.sh` 的 127/118/9 一致）；真实千问 Tina 语音源响度低、能量集中在约 565 Hz，小喇叭上还要做播放端 DSP——`voice_runtime.py` 默认 100 Hz 高通＋1.6 kHz `+4 dB` / 3.2 kHz `+3 dB` presence EQ＋`+10 dB` 增益，72% ceiling 以上用 `tanh` 软限幅；流式回复跨 chunk 保留滤波状态，`DUCK_VOICE_PLAY_GAIN_DB=0` 时完全绕过，只作用于 duck-voice 语音。真机同位置回录：真实千问旧 +6 dB 为 `−23.9 LUFS`，新 DSP 为 `−18.3 LUFS`（约 `+5.6 LU`），True Peak `≤0 dBFS`、无硬削波。
  > 真机声学环路实测（2026-12-20）：喇叭功放挂 codec 的 LEFT_LOP/RIGHT_LOP，只有 Line 这路控件改变响度；
  > HP/HPCOM 那组全归零回录音量不变（6955→6960），Line 全归零掉约 48 dB（6955→13.5）。**之前只写 HP 的版本等于空拧**。
- 叫声与嘴巴：`duck_sound` 每次只响一次（`chirp` 叫一声 / `alarm` 喊一声），成功后后台 `robot.mouth` 通知张合、结束必合嘴，
  不触发模型语音；叫声上行静音窗口防回声自激。音量/叫声/常见口令有 `motion_intent.py` 本地兜底。

**合计 294 项测试，全部本机通过**（`test_voice_session.py` 要绑回环端口，受限沙箱里会报 `PermissionError`，真机/正常开发机可跑）。
仿真验「对不对」；真机/真云端验「好不好」。

## 集成点（阶段 2/3）

| 点 | 复用 | 说明 |
|---|---|---|
| 音频采集/播放 | `duck-echo AlsaAudio` | HAT aic3104；输入 16kHz、输出 24kHz 重采样 |
| 工具执行 | `studio/ai_tools.py` | 受控 schema＋守卫；活跃手柄仲裁（`pad_active`） |
| 唤醒词 | Vosk small-cn | 本地唤醒门，听到才上云 |
| 视觉 | mediad 抽帧＋GStreamer 转 JPEG | 临时 manual 回合：`input_image_buffer.append`（裸 base64，commit 后才 `response.create`） |
| 固定短语 | 预录 WAV | 复用 duck-echo 播放通路；非运行时 TTS |
| 避障 | ToF＋NPU | 本地反射，优先级最高；分区与阈值见 `docs/ToF避障分区.md` |

## 配置

Studio「设置 → 端到端语音」填 API 地址/Key/模型/系统 Prompt/音色/模式/唤醒词；
存 `/var/lib/microduck-studio/voice-realtime.json`（0600，密钥不进镜像）。服务读 `current_id` 连接。

## 测试

```sh
cd software/duck-voice && python3 -m unittest discover -s . -p 'test_*.py' -v
# 链路仿真需绑定本地 WebSocket 端口（沙箱外运行）。
```
