# robotd 拾取相位嘴部补丁（P0）

适用于使用现有 14 维 `ground_pick` 策略、由 `robotd` 控制嘴舵机的飞特 HD-1910 鸭子。补丁把上游 [`ec406c9`](https://github.com/pollen-robotics/microduck/commit/ec406c901cebb216b2b0d9d46e4912d8d4b2ad36)（`robotd plays the ground pick's trained beak`）的控制权方案应用到 `control.48` 源线：拾取运行时由 `robotd` 按控制器自己的拾取相位驱动嘴张开、闭合，而不是靠语音或手柄在按键时刻发指令。

这是 **P0，只解决“弯腰拾取时会张嘴”**。旧 `ground_pick` 模型仍是 61→14 动作合同，动作向量不含嘴，也没有物体或夹持奖励；装了本补丁不等于具备把东西咬起来的能力。真正的夹取属于 P1，需要先训练并验收 HD-1910 `ground-grasp` 策略。方案比较与验收边界见 [拾取不张嘴调研与方案](../../../docs/拾取不张嘴-调研与方案.md)。

## 当前部署状态（2026-12-17）

- **已部署到新鸭 `duck-a060`**（Radxa ZERO 3W / HD-1910 ×15 / 总线 IMU），随软件发布 `2026.12.19` 安装。
- 运行二进制：`/opt/robot/feetech-ft5-r5/robotd`，大小 **7,159,928 字节**，SHA-256 `dab6d4fba4b6e146a667b52be72fa05b0b521dceab542b97c84dd8bf9cb0fff2`。
- `robotd deployment-info` 输出：
  ```json
  {"build":"replica-imu-verify-control.48","model_api":2,"official_version":"0.15.1"}
  ```
- 构建方式：在 `control.48` 源线（`eecac1878136d3188370a5f6460b7d0521cf845d`，firmware 目录）应用本补丁后交叉编译；不是早先在 `27d7921` 上做的 control.43 验证构建。
- **默认开启**：配置里不写 `ground_pick_mouth` 时，`ground_pick` 默认张到 `0.88`（约 26°），在相位 `0.30`（1.20 s）开始闭合、1.44 s 闭完；`ground_pick_mouth = 0.0` 可关闭，回到旧嘴部意图行为。
- 同步修复：`2026.12.19` 里的 `studio/deploy/native_update.py` 发起 `hello` RPC 时补上 `{'api_version': IPC_API}`（原无参调用会被要求版本字段的 `robotd` 拒绝，导致 native 更新卡在恢复阶段）。
- 安装后运行核验（已通过）：`robotd`、`padd`、`duck-echo` 均 active；`deployment-info` 与上表一致；`robot.health` 显示 15 关节新鲜反馈、IMU ready、总线 0 错误、嘴部温度 38 °C；`robot.busStatus` 显示 `torque_state_confirmed=false`、`policy_enabled=false`（卸力）。
- **尚未做真机拾取验收**：还没有在站立状态下触发 `ground_pick` 做时序/稳定性/中间停止等验收，也没有验证语音/手柄抢占；因此当前结论仅为“已安装运行、拾取时会张嘴的代码已就位”，**不登记为验收通过或抓取成功**。

## 改动内容

新增两个 `[policy]` 配置（本 P0 版本默认开启）：

| 配置 | 类型 | 默认 | 含义 |
| --- | --- | ---: | --- |
| `ground_pick_mouth` | 可选浮点（`robot.mouth` 单位，0..1） | `0.88` | 拾取期间张到的开度；`0.0` 关闭相位调度、让嘴回到意图控制 |
| `ground_pick_mouth_close` | 浮点（拾取周期比例） | `0.30` | 从该相位开始闭合 |

相位调度使用控制器真实 `ground_pick` 相位（默认每周 4 秒）：

- `0.02–0.10`：从闭（`0.0`）线性张开到 `ground_pick_mouth`；即 0.08–0.40 秒。
- 到 `ground_pick_mouth_close`（默认 `0.30`，即 1.20 秒）后，在 `0.06` 相位（0.24 秒，到 1.44 秒）内线性闭合到 `0.0`。
- 之后直到技能结束保持闭合；默认 4 秒周期在 2.8 秒（`ground_pick_end_phase`）交还。

控制权规则：

- 仅在 `driving` 且 `ground_pick` 正在运行时，用相位开度替代 `snapshot.mouth`。
- 配置设为 `0.0`、未在拾取、技能被拒、停止、取消或交接后，都回到 `snapshot.mouth`；不会遗留常张嘴。
- `theremin` 和 `chorale` 仍保持更高优先级。
- 保留 R17 原有 `mouth_ready` 门控（已归位但未驱动的鸭子仍可使用正常嘴部意图）；相位嘴只在 `driving` 子条件里接管，不改变非拾取时的嘴部行为。

补丁修改 6 个文件（相对 firmware 根目录）：

- `deploy/robotd.toml`（注释示例）
- `robotd-params/src/lib.rs`
- `robotd-params/src/registry.rs`
- `robotd/src/control.rs`
- `robotd/src/main.rs`
- `robotd/src/unfiltered_skill_tests.rs`

补丁文件 `ground-pick-mouth.patch`：**19,802 字节**，SHA-256 `a6cedde8bd1899c2b608ab14ecc75b57a9ce00629a0284b474a0ef00a904f1ad`（相对 `control.48` 源码 `eecac1878136d3188370a5f6460b7d0521cf845d`）。

## 应用与撤销

在 `control.48` 源树根目录（git 仓库根）执行：

```sh
set -eu
patch_file="/path/to/ground-pick-mouth.patch"
git apply --directory=microduck-hd1910/firmware --check "$patch_file"
git apply --directory=microduck-hd1910/firmware "$patch_file"
git diff --check
```

撤销源码改动：

```sh
git apply --directory=microduck-hd1910/firmware --reverse --check "$patch_file"
git apply --directory=microduck-hd1910/firmware --reverse "$patch_file"
```

补丁路径以 firmware 根目录为基准；在子目录里直接 `git apply` 会提示 `Skipped patch`，所以在 git 仓库根用 `--directory` 前缀。若已部署，回滚走签名升级流程或恢复上一版控制程序；运行时也可把 `ground_pick_mouth` 设为 `0.0` 关闭相位调度。

## 验证记录

2026-12-17：

- 在 `control.48` 源线（`eecac187…`）上应用 6 文件补丁并完成 AArch64 release 构建，产出 7,159,928 字节的 `robotd`（SHA-256 `dab6d4…`），随 `2026.12.19` 签名软件包发布。
- 该包修复了 `native_update.py` 的 `hello` 调用（补 `{'api_version': IPC_API}`），并用修复后的 `microduck-helper` 完成 `robotd` native 安装事务（`active=false`、`phase=completed`、运行核验通过）。
- 安装后核验：`/opt/robot/feetech-ft5-r5/robotd` 摘要为 `dab6d4…`；`deployment-info` 为 `replica-imu-verify-control.48` / model_api 2 / official_version 0.15.1；`robotd`、`padd`、`duck-echo` active；15 关节反馈新鲜、IMU ready、卸力、总线无持续错误；二进制含 `ground_pick_mouth` / `ground_pick_mouth_close` 配置键。
- 历史记录：早先在公开基线 `27d7921`（control.43）上也做过完整移植与验证构建（`robotd-params` 112 测试、`control::tests` 7 通过、`unfiltered_skill_tests` 3 通过），并导出过默认关闭的验证补丁；本次以 `control.48` 默认开启版本为准，替换了补丁文件。
- 未做：站立实机拾取时序/稳定性验收、语音/手柄抢占验收、极限位电流温度检查、P1 抓取训练。

## 目标配置与真机验收

本 P0 版本默认已开启，不需要改 `/etc/robot/feetech-ft5/robotd.toml`。若要临时关闭：

```toml
[policy]
ground_pick_mouth = 0.0
```

如需微调（只有实拍证明需要时才改）：

```toml
[policy]
ground_pick_mouth = 0.88        # 约 26°，robot.mouth 单位
ground_pick_mouth_close = 0.30  # 4 秒周期的 1.20 秒开始闭合，1.44 秒闭完
```

旧 `ground_pick` 模型约在 1.4–1.7 秒到最低区域，起点用上面这组值。实拍若发现嘴尖提前碰地或闭合明显早于最低点，优先用视频和 `robot.state` 相位核对，只调整 `ground_pick_mouth_close`；若碰地或影响平衡，先降低 `ground_pick_mouth`。闭合挡块只是位置目标，不是夹持力闭环，真抓取前必须检查堵转、电流与温度。

验收至少覆盖（**软垫保护下，先确认急停和卸力**）：

1. **时序：** 站立开始拾取，嘴在约 0.08–0.40 秒张开、1.20–1.44 秒闭合，起身后保持闭合；用 60 fps 视频与 `robot.state` 相位对齐。
2. **控制权：** 连续拾取、拾取中停止、从坐姿发起被拒、拾取后立刻语音张嘴、手柄扳机张嘴，均不抢错控制权，也不遗留常张嘴。
3. **稳定性：** 空场连续 20 次无跌倒、无明显颈部撞地、无舵机堵转或快速升温；与升级前站姿和扶正比较。
4. **极限位：** 在全开与闭合物体的位置检查嘴舵机电流、温度和外壳间隙。
5. **边界：** 以上只证明“拾取时会张嘴”，不登记为“抓取成功”。真正夹取按 P1 单独推进。
