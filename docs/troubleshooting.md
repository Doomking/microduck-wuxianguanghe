# 排障表（报错 → 原因 → 动作）

AI 遇错先查本表，再进源文档；新坑解决后加行。

| # | 症状 / 报错 | 原因 | 动作 | 源 |
|---|---|---|---|---|
| 1 | `bus transaction failed: ID 200 requires FT6 firmware (06 00 00 00 f2); flash FT6 before enabling IMU` | IMU 小板固件不是 FT6 协议 | 先烧 FT6 再启 IMU；无 ST-LINK 的烧录路径未定（待确认） | `docs/仅接IMU的独立诊断与软件更新-20261030.md`、`调试记录.md` |
| 2 | sync_read 撞帧 / #20 丢帧 | ID 200 未排最后 | 已修（1d1ee0a）；复现查 `tools/servo-web/server.py` sync_read 顺序 | commit 1d1ee0a |
| 3 | 舵机「回成功但没执行」 | HD-1910 不认扭矩开关写 128 等协议差异 | 看 `logs/servo-web-日期.log` 原始收发；校准走 0x0B | `tools/servo-web/README.md` |
| 4 | `duck-xxxx.local` 打不开 | 不同 WiFi / mDNS 未解析 | 同 WiFi 重试；或直接用 IP；**不用配 hosts** | `docs/上手指南/SD卡烧录步骤.md` |
| 5 | 热点连上但配网页打不开 | 地址/连接顺序错 | `http://10.42.0.1:8000/`；手机保持热点连接直到配网完成 | 同上 |
| 6 | Studio 一直「启动中」 | 旧 fork 启动报告不清 | 查 robotd/镜像版本；假 robotd 用 `--commissioning-stuck-status` 复现 | `software/studio/README.md` |
| 7 | 串口打不开 / 被占 | servo-web、FD、robotd 抢串口 | 舵机页「交还主程序」；体检前关调试台；别手动 start robotd | `software/studio/README.md` |
| 8 | 校准差 ~180° | 方向 ± 反或舵盘装半圈 | 先核 ±（扭矩关掰一点看 3D 同向）再校 | `tools/servo-web/README.md` |
| 9 | 镜像 SHA256 不符 | 下载损坏或拿错文件 | 重下对应主板镜像并校验；不符的旧文件勿用 | README「按主板下载镜像」 |
| 10 | Studio 退出后舵机仍保持 | 设计如此（退出不卸力） | 舵机页接管总线后卸力；见 `servo-session.json` 提示条 | `software/studio/README.md` |
