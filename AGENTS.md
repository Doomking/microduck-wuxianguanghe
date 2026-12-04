# AGENTS.md — AI 操作手册

人只给意图，AI 端到端执行。先读本文件，按意图表进 playbook；执行前后更新 `docs/state.md`。

## 意图 → 入口

| 人说的话 | 入口 |
|---|---|
| 新鸭子 / 烧卡 / 写镜像 | `docs/playbooks/新鸭整机.md` 阶段 1；**先把 `docs/上手指南/SD卡烧录步骤.md` 的 7 步发给用户再执行** |
| 配网 / 连 WiFi | 同上 阶段 1 |
| 校准 / 标定 / 零位 / IMU 方向 | 同上 阶段 2 |
| 站 / 走 / 手柄 / 急停 / 验收 | 同上 阶段 3 |
| 训动作 / 训练 / 导出模型 | `software/training/README.md` · `software/training-studio/README.md` |
| 舵机调试 / 校准（单颗/调试台） / 体检 / 改 ID / 寄存器 | `tools/servo-web/README.md` · `tools/servo-web/远程排查交接.md` |
| 同步上游 / 发布镜像 / 换群码 | `docs/playbooks/维护与发布.md` |
| 报错 / 异常 / 怪现象 | `docs/troubleshooting.md` → 指向源文档 |

## 仓库地图

- 根：`README.md`（人看的首页）· `NOTICE.md`（署名/许可，不可删改）· `CONTEXT.md`（术语）· `PROGRESS.md`（历史研究）· `构建日志.md` / `调试记录.md` / `踩坑记录.md`（追加式流水）
- `docs/`：导航 `README.md`；机器可读索引 `index.json`（status=current/archive/log）；`上手指南/` 烧卡 7 步与 PDF；`playbooks/` AI 执行流程；`state.md` 鸭子当前状态；`troubleshooting.md` 排障表
- `hardware/`：电气与 `bus-map.json`（舵机 ID/关节/方向/IMU/读顺序）
- `software/studio/`：鸭子网页中控（对 robotd v40）；`image/` 镜像构建；`updater/` 签名升级；`training/`+`training-studio/` 训练；`duck-echo/` 语音；`orangepi-zero3w/`、`../radxa-cubie-a7z/` 其他主板适配
- `tools/servo-web/`：舵机调试台（假总线/体检/校准/改 ID）；`imu200/` IMU 协议检查；`rufus/`、`飞特/` 第三方原样
- `BOM/` 采购 · `assembly-drawings/` 渲染图 · `build-log/` 照片 · `scripts/` 分析脚本

## 命令入口（Makefile 为准）

- `make smoke`：改完代码自证（servo-web selftest+sim、training-studio unittest、studio 全测试若有 python3.13）
- `make servo-web PORT=/dev/cu.usbmodemXXX`：真总线调试台；不给 PORT 则 `--fake`
- `make studio-dev`：本机假 robotd + Studio（127.0.0.1:18080，需 python3.13）
- `make test-studio` / `make test-servo` / `make test-training-studio`
- 鸭子上的服务：robotd（主程序）/ Studio(:8000) / configd；本机不接鸭子用 `dev/fake_robotd.py`

## 红线（硬件与安全）

- 接线/插拔必关机；**IMU 必须首启前接好**。
- `sync_read` **ID 200 排最后**（防 #20 撞帧，commit 1d1ee0a）。
- 卸力只认回读确认；Studio 退出不卸力；交还总线走页面按钮，**别手动 `systemctl start robotd`**。
- HD-1910 不认扭矩开关写 128；位置校准走 0x0B；校准差 >30° 先核方向 ±（差 ~180° 多半是 ± 反或舵盘半圈）。
- 改舵机协议代码：先 `selftest.py` + `sim_bus.py` 过再上真机；真机校准备份在 `tools/servo-web/calib/` 可撤销。
- 急停验收没过，不许站/走。

## 约定

- 分支 `master`；remote `wuxianguanghe`=本仓、`fanhao375`=上游。同步=merge `fanhao375/master`；**社区段（群/关注我/无支持作者）保留本仓版本**。
- 提交中文 message，`docs:`/`feat:`/`fix:` 前缀；**用户说提交才提交**。
- 新结论性文档放 `docs/` 并登记 `index.json`；流水追加到三个日志；硬件/标定/固件状态变化更新 `docs/state.md`。
- 术语以 `CONTEXT.md` 为准（校准≠标定）。
- 许可：文档 CC BY-NC-SA、代码 Apache-2.0（见 NOTICE）；署名与来源不可移除。
