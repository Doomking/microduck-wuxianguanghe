# duck-voice · 端到端实时语音桥

原生端到端语音（千问 Qwen-Omni-Realtime，音频进音频出，板侧不拼 ASR/TTS）＋语音控制全生命周期＋图像识别。
设计与决策见 [`docs/端到端语音方案.md`](../../docs/端到端语音方案.md)。

## 现状（阶段 1＋2＋3 核心，仿真验证）

- `duck_voice.py`：纯逻辑（`test_duck_voice.py`，14 项）——响应分流、固定短语映射、手柄活跃仲裁、WSS 协议消息、配置读取。
- `voice_tools.py`：**受控工具执行器**（`test_voice_tools.py`，11 项）——活跃手柄仲裁、模式/扭矩守卫、
  工具→robotd RPC、卸力回读确认、关机维护守卫。
- `voice_client.py`：**WSS 客户端＋会话编排**——RealtimeClient（websockets）＋VoiceSession（建会话/执行工具/响应分流）。
- `mock_realtime.py`＋`test_voice_session.py`：**仿真台**（5 项）——mock 千问 WSS＋假 robot，无真云端/真鸭子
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

**合计 141 项测试，132 项本机通过**（`test_voice_session.py` 9 项要绑回环端口，受限沙箱里会报 `PermissionError`，真机/正常开发机可跑）。
仿真验「对不对」；真机/真云端验「好不好」。

## 集成点（阶段 2/3）

| 点 | 复用 | 说明 |
|---|---|---|
| 音频采集/播放 | `duck-echo AlsaAudio` | HAT aic3104；输入 16kHz、输出 24kHz 重采样 |
| 工具执行 | `studio/ai_tools.py` | 受控 schema＋守卫；活跃手柄仲裁（`pad_active`） |
| 唤醒词 | Vosk small-cn | 本地唤醒门，听到才上云 |
| 视觉 | mediad 抽帧 | `conversation.item.create`（input_image） |
| 固定短语 | 预录 WAV | 复用 duck-echo 播放通路；非运行时 TTS |
| 避障 | ToF＋NPU | 本地反射，优先级最高；分区与阈值见 `docs/ToF避障分区.md` |

## 配置

Studio「设置 → 端到端语音」填 API 地址/Key/模型/系统 Prompt/音色/模式/唤醒词；
存 `/var/lib/microduck-studio/voice-realtime.json`（0600，密钥不进镜像）。服务读 `current_id` 连接。

## 测试

```sh
cd software/duck-voice && python3 -m unittest test_duck_voice test_voice_tools test_voice_avoid test_voice_session -v
# 链路仿真需绑定本地 WebSocket 端口（沙箱外运行）。
```
