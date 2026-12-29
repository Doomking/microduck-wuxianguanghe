# Microduck 复刻

**简体中文** · [English](README.en.md) · [Русский](README.ru.md)

本分支已加入 [Studio 英文与俄文界面](software/studio/docs/i18n.zh.md)，默认中文，可在「设置 → 界面语言」切换。已发布的 [2026.12.9](https://github.com/fanhao375/microduck-replica/releases/tag/microduck-software-v2026.12.9) 尚不包含这个开关。

> **Fork 说明**：本仓库（`microduck-wuxianguanghe`）是 [fanhao375/microduck-replica](https://github.com/fanhao375/microduck-replica) 的个人 fork，已同步至上游最新 `17bdf1c`（2026-12-27）。

基于 [Pollen Robotics Microduck](https://pollen-robotics.com/microduck/) 的第三方整机复刻项目。**飞特 HD-1910 + Radxa ZERO 3W 主线已完成整机复刻并通过实机验证**，提供采购、打印、装配、标定、控制和训练资料。[查看实机动作](#鸭子现在的样子) · [当前完成范围](#现在做到哪了)。

**[下载《MicroDuck 安装指导书》PDF](https://github.com/fanhao375/microduck-replica/raw/refs/heads/master/docs/MicroDuck-Installation-Guide.pdf)**（机械行者 · 2026-12-14 · 24 页，约 28 MB） · [观看保姆级教程](#-保姆级视频教程)

## 按主板下载镜像

先看主板丝印，再下载对应镜像。**Radxa ZERO 3W（瑞莎）** 和 **Orange Pi Zero 3W（香橙派 A733）** 名称相近，各用各的 SD 卡镜像。

| 主板 | 镜像下载 | 首次使用 |
|---|---|---|
| **Radxa ZERO 3W** | [ZERO 3W · 20261104 镜像](https://github.com/fanhao375/microduck-replica/releases/tag/microduck-replica-image-20261104) · [旧版正式镜像](https://github.com/fanhao375/microduck-replica/releases/tag/microduck-replica-image-20261027) | [ZERO 3W 烧录与配网](software/image/烧录和第一次使用.md) · [Radxa 无线驱动与验证](software/image/radxa-zero3w/README.md) |
| **Radxa Cubie A7Z** | [下载 A7Z RC1 社区候选版（.img.xz）](https://github.com/qianruiluo/microduck-replica-a7z/releases/download/a7z-duck-image-20261212-rc1/a7z-duck-image-20261212-rc1.img.xz) · [SHA-256](https://github.com/qianruiluo/microduck-replica-a7z/releases/download/a7z-duck-image-20261212-rc1/a7z-duck-image-20261212-rc1.img.xz.sha256) | [RC1 烧录与配网](radxa-cubie-a7z/image/README.md) · [作者发布说明](https://github.com/qianruiluo/microduck-replica-a7z/releases/tag/a7z-duck-image-20261212-rc1) |
| **Orange Pi Zero 3W（香橙派 A733）** | [香橙派 R2 预览镜像](https://github.com/Liangjin5437/microduck-replica/releases/tag/orangepi-zero3w-20261112-r2) | [首次开机与 Studio 设密](software/orangepi-zero3w/image/README.md) · 主控默认只读，实板 SD 卡首启待验证。 |
| **SigmaStar（星宸）板卡** | 适配筹备中，暂未发布镜像 | [适配协作分支](https://github.com/fanhao375/microduck-replica/tree/community/sigmastar) · 具体板型、烧录和首次启动说明待补充。 |

**瑞莎 ZERO 3W 新卡**下载上表的 1104 镜像，开机即可使用发布页标明的正式软件。**已有 1104 卡**在 Studio → 设置 → 软件更新 检查并安装新版。最初的 1104 卡若从未准备过在线更新，先运行一次准备工具并重启。[原卡首次准备说明](https://github.com/fanhao375/microduck-replica/blob/microduck-software-v2026.11.20/software/updater/stock1104/README.md)

**瑞莎 ZERO 3W 旧卡查不到版本、更新按钮一直灰色**　预装 2026.12.20 的 1104 镜像已修复 [#74](https://github.com/fanhao375/microduck-replica/issues/74)。旧卡仅升级 Studio 仍可能保留旧的独立更新服务。请先看[适用范围和恢复步骤](software/updater/repair1104/README.md)及[验收记录](docs/1104-旧卡更新修复验收.md)。当前提供源码供备份卡验证，尚未正式发放离线 ZIP。

**飞特 HD-1910 版本已完成整机实机验证：站立、行走、前滚翻后起身均已跑通。** 主线使用 **15 颗飞特 HD-1910 舵机**，提供可烧录的**复刻镜像**和 **Microduck Studio 网页中控**，通过手机或电脑浏览器完成配网、标定和遥控。

**首次上手流程已在实机跑通：** 烧录镜像 → 热点配网 → 舵机与 IMU 标定 → 配手柄、测试急停 → 站立行走。[查看实机验证记录](docs/历史更新.md#最近更新)

**接线图（3D，可旋转，逐步高亮）：** [在线查看](https://fanhao375.github.io/microduck-replica/wiring3d/)。电池 → 香蕉板 → HUB → 腿 / 头 / IMU，摄像头、ToF、扬声器、HAT 各接口，按步骤看清每根线接哪里。

**动作库（动作广场）：** [在线查看](https://fanhao375.github.io/microduck-replica/motion-plaza/)。鸭子能做的 10 个动作，每个都有仿真预览、来源和许可，能直接下载动作包；在 Studio 的「动作」页导入，点播放就做、还能绑到手柄键上。

## 鸭子现在的样子

**实机动作展示**：倒立、跳跃、前滚翻与起身、桌面行走。倒立与跳跃于 2026-12-07 补充展示。

<table>
<tr>
<th align="center" width="280">倒立</th>
<th align="center" width="280">跳跃</th>
<th align="center" width="280">前滚翻与起身</th>
<th align="center" width="280">桌面行走</th>
</tr>
<tr>
<td align="center" valign="middle" width="280"><a href="assets/demos/2026-12-07-handstand.mp4"><img src="assets/demos/2026-12-07-handstand.gif" alt="飞特版鸭子头部着地倒立，双脚抬起保持平衡" width="260"></a></td>
<td align="center" valign="middle" width="280"><a href="assets/demos/2026-12-07-jumping.mp4"><img src="assets/demos/2026-12-07-jumping.gif" alt="飞特版鸭子在垫子上起跳并落地" width="260"></a></td>
<td align="center" valign="middle" width="280"><a href="assets/demos/2026-10-24-roll-and-rise.mp4"><img src="assets/demos/2026-10-24-roll-and-rise.gif" alt="实机完成前滚翻后重新站起" width="260"></a></td>
<td align="center" valign="middle" width="280"><a href="assets/demos/2026-10-24-walking.mp4"><img src="assets/demos/2026-10-24-walking.gif" alt="飞特版鸭子在桌面上迈步行走" width="260"></a></td>
</tr>
<tr>
<td align="center" nowrap><a href="assets/demos/2026-12-07-handstand.mp4">点击查看完整视频（MP4，约 6 秒）</a></td>
<td align="center" nowrap><a href="assets/demos/2026-12-07-jumping.mp4">点击查看完整视频（MP4，约 6 秒）</a></td>
<td align="center" nowrap><a href="assets/demos/2026-10-24-roll-and-rise.mp4">点击查看完整视频（MP4，约 8 秒）</a></td>
<td align="center" nowrap><a href="assets/demos/2026-10-24-walking.mp4">点击查看完整视频（MP4，约 6 秒）</a></td>
</tr>
</table>

左右滑动查看更多动作。动图为无声预览，点击动图或 MP4 链接查看完整画面和声音。

**[按主板下载镜像](#按主板下载镜像)** · **[首次使用指南（PDF / 网页）](docs/上手指南/README.md)** · **[CAD 与打印件（飞特轮滑件 11-19 更新）](https://github.com/fanhao375/microduck-replica-cad#下载)** · **[保姆级教程](#-保姆级视频教程)** · **[BOM 采购清单](BOM/README.md)** · **[硬件工程](hardware/README.md)**

---

### 适用版本

- **飞特 HD-1910 + Radxa Zero 3W**：使用本仓复刻镜像和 Studio 网页中控。
- **飞特 HD-1910 + Radxa Cubie A7Z** 推荐使用[社区候选版 RC1](https://github.com/qianruiluo/microduck-replica-a7z/releases/tag/a7z-duck-image-20261212-rc1)。
- **香橙派 Orange Pi Zero 3W（A733）**：社区移植提供热点配网和 Studio，运动能力待实板验证。[适配源码与说明](software/orangepi-zero3w/README.md)
- **Dynamixel XL330**：提供对应 CAD 与装配资料，需使用匹配的运行软件。

[选择打印件与采购清单](#打印件与采购清单) · [查看舵机详细对比](docs/执行器选型.md)

---

## 交流群

有人在做同样的事，凑了个微信群一起讨论复刻进度、踩过的坑、元件采购。

下面是**Microduck 技术交流群**的二维码（微信群满 200 人后无法扫码加入）。

<div align="center">
  <img src="assets/wechat-group-microduck-tech-20261210.jpg" alt="Microduck 技术交流群微信二维码" width="280">
  <br>
  <sub><b>Microduck 技术交流群 · 二维码在 2026-12-17 前有效</b>（微信群码 7 天自动失效）<br>
  过期了请开个 <a href="https://github.com/Doomking/microduck-wuxianguanghe/issues">issue</a> 说一声，我会换上新的</sub>
</div>

---

## 关注我

本仓库由 **无限光河** 维护，复刻进度与踩坑记录会发在下面这些平台，扫码关注：

<table>
<thead>
<tr><th>B 站</th><th>小红书</th><th>抖音</th></tr>
</thead>
<tbody>
<tr>
<td align="center" valign="middle" width="210"><a href="https://space.bilibili.com/3546592221071946"><img src="assets/social/bilibili-wuxianguanghe.jpg" alt="B 站：无限光河" width="200"></a><br><sub><b>无限光河</b><br>UID 3546592221071946</sub></td>
<td align="center" valign="middle" width="210"><img src="assets/social/xiaohongshu-wuxianguanghe.jpg" alt="小红书：无限光河" width="200"><br><sub><b>无限光河</b><br>小红书号 27217067205</sub></td>
<td align="center" valign="middle" width="210"><img src="assets/social/douyin-wuxianguanghe.jpg" alt="抖音：无限光河" width="200"><br><sub><b>@无限光河</b><br>抖音号 doomking95</sub></td>
</tr>
</tbody>
</table>

---

## 📺 保姆级视频教程

**[B 站合集《机器鸭教程》](https://space.bilibili.com/3546592221071946/lists/9772562?type=season)** —— 本仓库维护者 **无限光河** 自己录的保姆级教程，手上的零件和屏幕里的调试台一一对应，一集一个环节。截至 2026-12-29 已更新 18 集（录制账号的二维码见上文[关注我](#关注我)）：

<table>
<thead>
<tr><th>集</th><th>内容</th><th nowrap>时长</th><th>观看</th></tr>
</thead>
<tbody>
<tr>
<td nowrap><a href="https://www.bilibili.com/video/BV1HMCJzDEx4/">第 1 集</a></td>
<td width="420"><a href="https://www.bilibili.com/video/BV1HMCJzDEx4/">舵机设置</a>：15 颗舵机贴标签，URT-2 调试板接电脑，由 AI 完成改 ID 与写保护。右腿、左腿、颈头嘴三组逐一设置，最后全网扫描确认，15 颗全部搞定只用了 1 分 21 秒。不想用 AI 也能在调试台手动设置。</td>
<td nowrap>2:06</td>
<td nowrap><a href="https://www.bilibili.com/video/BV1HMCJzDEx4/">B 站</a></td>
</tr>
<tr>
<td nowrap><a href="https://www.bilibili.com/video/BV16mC4zTEAp/">第 2 集</a></td>
<td width="420"><a href="https://www.bilibili.com/video/BV16mC4zTEAp/">组装脚踝</a>：整个组装里最难、也最容易弄坏结构件的一步。左右脚踝从轴承安装、小腿连接，到舵机压入、脚部固定，最后套上 TPU 鞋套；全程要反复用开水软化打印件，千万别硬推。舵机编号别记反：右脚 14 号、左脚 24 号，螺丝也不能用太长。</td>
<td nowrap>3:09</td>
<td nowrap><a href="https://www.bilibili.com/video/BV16mC4zTEAp/">B 站</a></td>
</tr>
<tr>
<td nowrap><a href="https://www.bilibili.com/video/BV156ywzfEng/">第 3 集</a></td>
<td width="420"><a href="https://www.bilibili.com/video/BV156ywzfEng/">组装腿部</a>：接着脚踝往上装，大腿舵机安装、小腿连接、大小轴承和连接杆固定一路走完。本集再装 4 颗腿部舵机（左右腿各 2 颗），编号不通用；L 型铝合金件的方向辨别、舵机走线、M2×5 与 M2×6 螺丝各用在哪里都点到了。最容易出错的是左右腿的对称关系和轴承安装。</td>
<td nowrap>3:44</td>
<td nowrap><a href="https://www.bilibili.com/video/BV156ywzfEng/">B 站</a></td>
</tr>
<tr>
<td nowrap><a href="https://www.bilibili.com/video/BV1eeC2zUEiz/">第 4 集</a></td>
<td width="420"><a href="https://www.bilibili.com/video/BV1eeC2zUEiz/">组装髋部</a>：4 颗舵机、铝合金支架、旋转结构件和轴承，把左右两条腿连成一个整体。左右舵机编号不能装反，轴承要正确入位；结构件上的凸起如果太紧，可以适当打磨。这一集做完，腿部 10 颗舵机（右腿 10–14、左腿 20–24）全部装完，下肢框架基本成形。</td>
<td nowrap>2:44</td>
<td nowrap><a href="https://www.bilibili.com/video/BV1eeC2zUEiz/">B 站</a></td>
</tr>
<tr>
<td nowrap><a href="https://www.bilibili.com/video/BV1THCRzfELd/">第 5 集</a></td>
<td width="420"><a href="https://www.bilibili.com/video/BV1THCRzfELd/">腿部接线</a>：8 根舵机连接线，把两条腿上的舵机按编号依次串联——右腿 14→10、左腿 24→20，顺序别接反；结构件上有两处穿孔一定要把线穿过去，否则舵机转动时会牵扯线材造成卡顿。全程不用工具、不拧螺丝，是整套装机里最轻松的一步。两条腿接完，下肢的线就到位了。</td>
<td nowrap>1:37</td>
<td nowrap><a href="https://www.bilibili.com/video/BV1THCRzfELd/">B 站</a></td>
</tr>
<tr>
<td nowrap><a href="https://www.bilibili.com/video/BV1CPUTzYE7E/">第 6 集</a></td>
<td width="420"><a href="https://www.bilibili.com/video/BV1CPUTzYE7E/">安装 IMU</a>：姿态传感器固定到电池仓结构件上，分接线、对准位置、螺丝固定三步，全程不到一分钟。<strong>连接线一定要朝上</strong>，装位在电池仓下半部分、两个螺柱下方；用舵机自带的小螺丝固定，别拧太紧，否则 3D 打印件容易滑牙。这一步也是硬件红线之一——IMU 必须在首次开机前接好。</td>
<td nowrap>0:54</td>
<td nowrap><a href="https://www.bilibili.com/video/BV1CPUTzYE7E/">B 站</a></td>
</tr>
<tr>
<td nowrap><a href="https://www.bilibili.com/video/BV16qmmzuEJu/">第 7 集</a></td>
<td width="420"><a href="https://www.bilibili.com/video/BV16qmmzuEJu/">组装电池仓和分线板</a>：躯干合拢，分五步——装分线板和电池触点、连接舵机与 IMU、安装电池仓、合上髋部外壳、装腿部外壳；上一集装好 IMU 的电池仓，在这一集和髋部连成一体。<strong>分线板建议用平头螺丝固定</strong>，否则顶起来会影响后面颈部的安装；前方线束要整理好，别妨碍颈部舵机转动。这一集做完，供电和总线都到位了。</td>
<td nowrap>4:06</td>
<td nowrap><a href="https://www.bilibili.com/video/BV16qmmzuEJu/">B 站</a></td>
</tr>
<tr>
<td nowrap><a href="https://www.bilibili.com/video/BV1r9mZzME14/">第 8 集</a></td>
<td width="420"><a href="https://www.bilibili.com/video/BV1r9mZzME14/">组装颈部</a>：用 30 号、31 号两颗舵机拼出颈部，再与髋部连接。三个易错点：两颗舵机的<strong>主舵盘朝向</strong>、颈部与左腿的相对位置，以及舵机和线束之间的活动间隙；装完用手把颈部活动一遍，确认分线板螺丝和连接线都不干涉。这一集做完，颈部与躯干连成一体了。</td>
<td nowrap>2:47</td>
<td nowrap><a href="https://www.bilibili.com/video/BV1r9mZzME14/">B 站</a></td>
</tr>
<tr>
<td nowrap><a href="https://www.bilibili.com/video/BV1VRUYzsEKK/">第 9 集</a></td>
<td width="420"><a href="https://www.bilibili.com/video/BV1VRUYzsEKK/">组装头部</a>：分四步——装 32 号和 33 号舵机、装 34 号舵机和固定板、装嘴部、把头部和颈部连起来。几个细节：<strong>舵机装之前先拆掉副舵盘</strong>，大、小轴承都要装到位，<strong>34 号舵机的主舵盘朝向外侧</strong>，线束要提前接好并预留穿线空间。这一集做完，15 颗舵机（腿 10 颗 + 颈头嘴 30–34）全部装完，机器鸭的头部成形了。</td>
<td nowrap>4:04</td>
<td nowrap><a href="https://www.bilibili.com/video/BV1VRUYzsEKK/">B 站</a></td>
</tr>
<tr>
<td nowrap><a href="https://www.bilibili.com/video/BV1rCUxzUEG9/">第 10 集</a></td>
<td width="420"><a href="https://www.bilibili.com/video/BV1rCUxzUEG9/">舵机零位校准</a>：15 颗舵机全部接好之后的关键一步——零位校准。连上 URT-2 调试板、摆好校准姿态，进调试页面完成校准，最后做站姿测试；校准成功后实体机器鸭和页面里的 3D 模型姿态完全一致，移动实物模型也会同步跟随。<strong>校准完成后舵机已经开启扭矩，要关扭矩时先扶住机器鸭</strong>，否则突然失去支撑会摔落。</td>
<td nowrap>3:23</td>
<td nowrap><a href="https://www.bilibili.com/video/BV1rCUxzUEG9/">B 站</a></td>
</tr>
<tr>
<td nowrap><a href="https://www.bilibili.com/video/BV1JhSczyEhP/">第 11 集</a></td>
<td width="420"><a href="https://www.bilibili.com/video/BV1JhSczyEhP/">安装 TOF</a>：完成 TOF 测距模块的安装准备和焊接——先确认模块在脸部结构件上的安装方向，再核对 HAT 扩展板与 TOF 两侧的引脚线序，最后逐根焊好四根连接线。模块型号 <strong>VL53L5CX</strong>。<strong>HAT 侧和 TOF 侧的引脚排列并不相同，要对照丝印逐根核对，尤其别把 SDA 和 SCL 接反</strong>；TOF 板上的 INT 和 LPn 两个焊盘本次不用焊。</td>
<td nowrap>2:24</td>
<td nowrap><a href="https://www.bilibili.com/video/BV1JhSczyEhP/">B 站</a></td>
</tr>
<tr>
<td nowrap><a href="https://www.bilibili.com/video/BV1LNUkzSEKa/">第 12 集</a></td>
<td width="420"><a href="https://www.bilibili.com/video/BV1LNUkzSEKa/">安装摄像头</a>：给机器鸭装视觉模组，涉及摄像头、主控板和 FPC 排线三个部件，分四步：确认三者安装方向、接摄像头端排线、接主控板端排线、把摄像头装入脸部结构件并把主控板固定到背面（USB-A 和 HDMI 朝外）。<strong>FPC 排线有正反面，两端接口的触点方向要核对清楚</strong>；摄像头端注意金手指朝向、黑色补强板别装反，主控板端要平直插到底再扣紧卡扣。</td>
<td nowrap>1:14</td>
<td nowrap><a href="https://www.bilibili.com/video/BV1LNUkzSEKa/">B 站</a></td>
</tr>
<tr>
<td nowrap><a href="https://www.bilibili.com/video/BV1HTUDznE6F/">第 13 集</a></td>
<td width="420"><a href="https://www.bilibili.com/video/BV1HTUDznE6F/">安装散热</a>：装散热系统，包括导热垫、铝制散热片和涡轮风扇，分四步：导热垫分别贴在主控芯片和内存芯片上、散热片底板完全覆盖导热垫且鳍片朝上、小风扇固定到散热片卡槽并连接 HAT 板、最后装上 HAT 板整理风扇线和摄像头排线。<strong>导热垫上下两面的保护膜都要撕掉</strong>，这是整个安装里最容易漏掉的细节。</td>
<td nowrap>1:20</td>
<td nowrap><a href="https://www.bilibili.com/video/BV1HTUDznE6F/">B 站</a></td>
</tr>
<tr>
<td nowrap><a href="https://www.bilibili.com/video/BV14NSbzKEeG/">第 14 集</a></td>
<td width="420"><a href="https://www.bilibili.com/video/BV14NSbzKEeG/">组装主控</a>：组装核心控制单元，把 TOF、摄像头、Radxa Zero 3W 主控板、散热系统和 HAT 板一层层组合起来，共六步：固定 TOF、固定摄像头、固定主控板、贴导热垫并装散热片、装风扇并固定组件、对齐排针并固定 HAT 板。容易出错的地方：TOF 的上下和前后方向、两块导热垫两面的保护膜、以及<strong>装 HAT 板前务必确认整排排针对齐</strong>，避免错位。这一集做完，主控、视觉感知和散热组件全部整合完成。</td>
<td nowrap>2:46</td>
<td nowrap><a href="https://www.bilibili.com/video/BV14NSbzKEeG/">B 站</a></td>
</tr>
<tr>
<td nowrap><a href="https://www.bilibili.com/video/BV1z2SuziECF/">第 15 集</a></td>
<td width="420"><a href="https://www.bilibili.com/video/BV1z2SuziECF/">组装麦克风和扬声器</a>：给机器鸭装上“耳朵”和“嘴巴”：两个麦克风和一个扬声器接入 HAT 板，同时完成 TOF 和散热风扇的线束连接。四步——核对扬声器和麦克风并剪掉原装插头剥线、接扬声器、接两只麦克风、再接入 TOF 和风扇线束。<strong>扬声器红线在左、黑线在右；两只麦克风的接线方向与扬声器相反</strong>，正负极别接错。这一集做完，HAT 板上的音频组件和相关线束全部装完。</td>
<td nowrap>1:48</td>
<td nowrap><a href="https://www.bilibili.com/video/BV1z2SuziECF/">B 站</a></td>
</tr>
<tr>
<td nowrap><a href="https://www.bilibili.com/video/BV1LuSEzXEcN/">第 16 集</a></td>
<td width="420"><a href="https://www.bilibili.com/video/BV1LuSEzXEcN/">组装主控与舵机</a>：整只机器鸭最后一个连线环节：把主控 HAT 板和舵机总线接起来。核对舵机转接线、更换端子外壳并按原来的顺序把三根线重新装好、连接 HAT 板并整理内部线束。<strong>调试板和 HAT 板使用的舵机转接线插头并不通用</strong>，安装前要仔细核对，避免插错。这一集做完，硬件组装和全部接线就此完成。</td>
<td nowrap>0:49</td>
<td nowrap><a href="https://www.bilibili.com/video/BV1LuSEzXEcN/">B 站</a></td>
</tr>
<tr>
<td nowrap><a href="https://www.bilibili.com/video/BV18G2jzwEVb/">第 17 集</a></td>
<td width="420"><a href="https://www.bilibili.com/video/BV18G2jzwEVb/">系统镜像写入 SD 卡</a>：硬件组装完成，把 MicroDuck 系统镜像写进 SD 卡，让机器鸭真正跑起来。从下载镜像、安装 balenaEtcher，到选择镜像、核对磁盘、烧录和校验，完整走一遍操作流程。四个注意点：<strong>烧录前先备份 SD 卡数据，写入会清空卡里原有内容</strong>；<code>.img.xz</code> 压缩镜像不需要解压，直接选择即可；烧录过程中不要拔出 SD 卡，等写入和校验全部跑完；看到绿色勾和「烧录成功」后再拔读卡器。这一集做完镜像就已就绪，下一集首次上电并给机器鸭连接 Wi-Fi。</td>
<td nowrap>1:36</td>
<td nowrap><a href="https://www.bilibili.com/video/BV18G2jzwEVb/">B 站</a></td>
</tr>
<tr>
<td nowrap><a href="https://www.bilibili.com/video/BV13i2MzCEMQ/">第 18 集</a></td>
<td width="420"><a href="https://www.bilibili.com/video/BV13i2MzCEMQ/">上电配网</a>：系统镜像写好之后，机器鸭的首次上电与 Wi-Fi 配网。从断电状态下插入 SD 卡、确认舵机与 IMU 接线无误、接通 7.4V 电源，到连上 Microduck 开头的热点（默认密码 <code>microduck</code>）、访问 <code>http://10.42.0.1:8000</code> 选择家里的 Wi-Fi，再到 Studio 控制台检查电池、舵机、IMU、摄像头和 TOF 状态，完整走一遍首次启动。要点：<strong>不要带电插拔 SD 卡</strong>，接电源前先确认舵机和 IMU 接线；出厂首次使用还要完成 IMU 粗校、舵机中位校准和主程序写入；外出演示前记得设置登录密码，避免附近的人直接连接热点控制机器鸭。</td>
<td nowrap>1:53</td>
<td nowrap><a href="https://www.bilibili.com/video/BV13i2MzCEMQ/">B 站</a></td>
</tr>
<tr>
<td nowrap>下一集</td>
<td>舵机标定与调试——让机器鸭迈出自己的第一步。</td>
<td nowrap>待更新</td>
<td>—</td>
</tr>
</tbody>
</table>

### 打印件与采购清单

先按舵机版本选择打印资料，再准备对应的外购件。

| 资料 | 适用版本 | 入口 |
|---|---|---|
| **打印件与 CAD** | **飞特 HD-1910** | [进入飞特版专区](https://github.com/fanhao375/microduck-replica-cad#飞特-hd-1910-打印资料)：打印工程、CAD 源文件和更新说明 |
| **打印件与 CAD** | **Dynamixel XL330** | [进入 XL330 版专区](https://github.com/fanhao375/microduck-replica-cad#dynamixel-xl330-打印资料)：对应版本的 CAD 源文件与打印说明 |
| **装配采购清单** | **飞特 HD-1910** | **[在线预览](BOM/README.md)** · **[下载 Excel](BOM/装配BOM-机械行者Robo-2026-11-02-带采购链接.xlsx)**：机械行者Robo整理，2026-11-02 版（12-07 同步），33 项打印件、23 项外购件，含规格和采购链接 |

两种舵机的配合件不能混用。打印文件的具体版本和更新日期在 CAD 仓库对应专区维护；这份采购清单按飞特方案整理，XL330 的舵机及配套电控需另行核对。

**接线怎么接：** **[3D 接线图在线预览](https://fanhao375.github.io/microduck-replica/wiring3d/)**（点下图也可以打开）。可旋转、缩放，按步骤高亮每一根线（电池 → 香蕉板 → HUB → 腿 / 头 / IMU，摄像头、ToF、扬声器、HAT 各接口）。

预览地址：<https://fanhao375.github.io/microduck-replica/wiring3d/>

<div align="center">
  <a href="https://fanhao375.github.io/microduck-replica/wiring3d/"><img src="docs/wiring3d/preview.png" alt="Microduck 3D 接线图" width="420"></a>
</div>

---

## 现在做到哪了

**当前状态（2026-12-07 核对）：飞特 HD-1910 + Radxa ZERO 3W 整机复刻已完成，首次上手与实机运动链路已跑通。** 本页已有行走、前滚翻起身、倒立和跳跃的[实拍视频](#鸭子现在的样子)。新组装的第三只鸭子于 2026-10-21 晚完成烧卡、配网、标定、配手柄、急停到站立行走的完整流程，见[实机记录](docs/历史更新.md#最近更新)。

**复刻成果包括**整机机械与接线资料、装配 BOM、可烧录镜像、Studio 网页中控及手柄控制。运行时和模型的上游来源与许可见[署名说明](NOTICE.md)。自训策略、其他主板移植和新增可选功能按各自页面记录验证范围；这些是后续开发项目。

[历史更新](docs/历史更新.md)和[早期研究记录](PROGRESS.md)保留当时的故障与待办，旧日期的“未完成”描述仅代表当时版本。各次软件、镜像及硬件修订的验收结果仍需查看对应记录。

---

## 💻 软件 · 复刻镜像与 Microduck Studio

<!-- 首页各保留一行当前软件和烧卡镜像，完整版本说明按日期倒序写入历史更新。 -->

| 日期       | ZERO 3W 版本                                                                                                      | 用途                                                                                                                                                                                                                                                                                                                                                                                                                                                                       |
| ---------- | ----------------------------------------------------------------------------------------------------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| 2026-12-03 | [正式软件 2026.12.3](https://github.com/fanhao375/microduck-replica/releases/tag/microduck-software-v2026.12.3)   | 已有卡在 Studio 里检查更新。新增追激光：鸭子的头和腿跟着地上的红色激光点走，需要摄像头，并在「设置 → 配套驱动更新」里另装新版主程序、手柄和摄像头程序（可选，装完可恢复旧的，**没有在真鸭子上验证过**）。不装新驱动照常使用。还停在 2026.11.27 到 2026.12.1 的卡，先按 [2026.12.2 的说明](https://github.com/fanhao375/microduck-replica/releases/tag/microduck-software-v2026.12.2) 手动处理一次。[动作广场](https://fanhao375.github.io/microduck-replica/motion-plaza/) |
| 2026-11-04 | [烧卡镜像 20261104](https://github.com/fanhao375/microduck-replica/releases/tag/microduck-replica-image-20261104) | 给新 SD 卡安装系统。发布页列出当前预装的软件版本和镜像校验值。[烧录说明](docs/更新说明-20261104.md)                                                                                                                                                                                                                                                                                                                                                                        |

<details>
<summary>展开旧版软件记录</summary>

- **2026-10-31** · [嘴巴 34 与偏航 32 图示修订](docs/软件修订-20261031-r1.md) · [手柄重新映射、摄像头放大与 SSH 指引](docs/功能软件升级-20261030.md)
- **2026-10-30** · [只接 IMU 时的独立诊断](docs/仅接IMU的独立诊断与软件更新-20261030.md)

[查看完整更新历史、下载链接和验证范围](docs/历史更新.md#软件与镜像发布)

</details>

<p align="center"><a href="software/studio/README.md"><img src="assets/studio-overview-20261025-demo.jpg" alt="Microduck Studio 当前界面演示，设备读数为模拟数据" width="920"></a><br><sub>Studio 界面演示，设备读数为模拟数据</sub></p>

**[按主板下载镜像](#按主板下载镜像)** · **[首次使用指南](docs/上手指南/README.md)** · **[Studio 说明](software/studio/README.md)**

镜像免费，仅供个人非商业复刻；各部分许可见发布页。摄像头默认测试源，真实摄像头和 ToF 的验证范围见本版说明。

---

## 🕺 动作库 · 动作广场

鸭子能做的动作都放在 **[动作广场](https://fanhao375.github.io/microduck-replica/motion-plaza/)**：每个动作有仿真预览、关键帧、来源和许可，能直接下载动作包。现在收录 10 个：出厂的前滚翻、踢左脚、踢右脚、捡东西、坐下 / 站起，加上走路、深蹲、群友投稿的抖一抖，以及 2026.12.8 软件自带的倒立和跳跃；还在训练的动作也列在「在路上」里。

<p align="center"><a href="https://fanhao375.github.io/microduck-replica/motion-plaza/"><img src="assets/motion-plaza-20261125.webp" alt="Microduck 动作广场：首页和全部动作，自动横滑" width="920"></a><br><sub>首页和「全部动作」自动轮换，点图进入动作广场</sub></p>

下载的动作包在鸭子上的 **Studio →「动作」页** 导入（2026.11.25 及以后的软件）：点播放让鸭子做一次，点键帽把它绑到手柄键上。自己训练的动作也能投稿，流程见动作广场的「投稿」。

**[打开动作广场](https://fanhao375.github.io/microduck-replica/motion-plaza/)** · [全部动作](https://fanhao375.github.io/microduck-replica/motion-plaza/#all) · [Studio 动作页说明](https://github.com/fanhao375/microduck-replica/blob/microduck-software-v2026.11.25/software/studio/MODEL_IMPORT.md)

---

## 🔧 机械 · 一站式打印与装配

**机械行者Robo持续维护飞特 HD-1910 与 Dynamixel XL330 两套资料。** 模型、打印工程和更新说明集中在 CAD 仓库，按自己的舵机版本选择。

| 需要什么                             | 入口                                                                                                                                                                                                                                                                                                                                                                                                                          |
| ------------------------------------ | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| **飞特 HD-1910 轮滑件 · 2026-11-19** | 机械行者Robo 更新了打印工程。两侧共用同款滑轮支架，打印 2 个。4 个合体轮胎排在第 6 盘，用 TPU 打印。[下载 Bambu Studio 3MF](https://raw.githubusercontent.com/fanhao375/microduck-replica-cad/2dd453f467af0469afb10a042f3cc02accc59bf3/%E6%89%93%E5%8D%B0/microduck-%E9%A3%9E%E7%89%B9%E7%89%88-BambuStudio2026-11-19.3mf) · [MakerWorld 飞特版主页](https://makerworld.com.cn/zh/models/2963569-microduck#profileId-3478428) |
| **模型与打印资料** | **[飞特 HD-1910 专区](https://github.com/fanhao375/microduck-replica-cad#飞特-hd-1910-打印资料)** · **[XL330 专区](https://github.com/fanhao375/microduck-replica-cad#dynamixel-xl330-打印资料)** |
| **装配教程** | **[装配说明书 PDF](https://github.com/fanhao375/microduck-replica-cad/blob/master/安装说明书/microduck装配安装说明书.pdf)** · **[分集视频](#-保姆级视频教程)**；两版按对应结构件装配 |
| **采购清单** | **[BOM 在线预览](BOM/README.md)** · **[下载 Excel](BOM/装配BOM-机械行者Robo-2026-11-02-带采购链接.xlsx)**：2026-11-02 飞特版（12-07 同步），XL330 的舵机及配套电控需另行核对 |

[CAD 仓库与最新发布](https://github.com/fanhao375/microduck-replica-cad/releases) · [构建记录](构建日志.md)

---

## 🔌 电气 · 五块电路板

本仓提供总线 IMU 板、舵机总线 HUB 和电池接口板的工程资料；主控采用瑞莎 **Radxa ZERO 3W**，扩展板使用 Pollen Robotics 官方开源的 **RPI Robot HAT**。

<table>
<tr>
<th>总线 IMU 板</th>
<th>舵机总线 HUB</th>
<th>电池接口板</th>
<th>瑞莎主控<br>Radxa ZERO 3W</th>
<th>官方 HAT<br>RPI Robot HAT</th>
</tr>
<tr>
<td align="center" valign="middle" width="170"><a href="assets/hw/imu-to-dxl-1v0a-3d.png"><img src="assets/hw/imu-to-dxl-1v0a-3d.png" alt="总线 IMU 板 3D 设计预览" width="160"></a></td>
<td align="center" valign="middle" width="170"><a href="assets/hw/wire-hub-1v0a-3d.png"><img src="assets/hw/wire-hub-1v0a-3d.png" alt="舵机总线 HUB 3D 设计预览" width="160"></a></td>
<td align="center" valign="middle" width="170"><a href="assets/hw/pogo-pin-1v0a-3d.png"><img src="assets/hw/pogo-pin-1v0a-3d.png" alt="电池接口板 3D 设计预览" width="160"></a></td>
<td align="center" valign="middle" width="170"><a href="assets/hw/radxa-zero3w-official.webp"><img src="assets/hw/radxa-zero3w-official.webp" alt="瑞莎官方 ZERO 3W 板卡图" width="160"></a></td>
<td align="center" valign="middle" width="170"><a href="assets/hw/rpi-robot-hat-official.png"><img src="assets/hw/rpi-robot-hat-official.png" alt="Pollen Robotics 官方 RPI Robot HAT 设计图" width="160"></a></td>
</tr>
<tr>
<td align="center" valign="top"><a href="assets/hw/imu-to-dxl-1v0a-pcb.png">PCB 预览</a><br><a href="hardware/新版/imu_to_dxl_1V0A/">工程文件</a></td>
<td align="center" valign="top"><a href="assets/hw/wire-hub-1v0a-pcb.png">PCB 预览</a><br><a href="hardware/新版/wire_hub_1V0A/">工程文件</a></td>
<td align="center" valign="top"><a href="assets/hw/pogo-pin-1v0a-pcb.png">PCB 预览</a><br><a href="hardware/新版/POGO_PIN_1V0A/">工程文件</a></td>
<td align="center" valign="top"><a href="https://item.taobao.com/item.htm?id=763812025816">购买（淘宝）</a><br><a href="https://docs.radxa.com/en/zero/zero3">官方资料</a> · <a href="https://docs.radxa.com/en/zero/zero3/download#hardware-design">设计文件</a></td>
<td align="center" valign="top"><a href="https://github.com/pollen-robotics/elec_RPI_Robot_HAT">KiCad 工程</a><br><a href="https://github.com/pollen-robotics/elec_RPI_Robot_HAT/tree/main/production">生产打样文件</a></td>
</tr>
</table>

前三张为自制板的 3D 设计预览，后两张瑞莎与 HAT 配图来自官方资料。点击图片可查看原图，[图片来源](assets/hw/official-board-images.md)。瑞莎设计资料含原理图、2D 尺寸与 3D 模型；三块自制板的嘉立创 EDA 工程、STEP 和实测进度见各工程说明。

[全部硬件工程](hardware/README.md) · [三块板的说明](hardware/新版/README.md) · [总线 IMU 固件](hardware/imu_to_dxl/README.md)

---

## 🧠 算法 · 飞特官方 BAM

[**飞特官方 HD-1910 BAM**](https://gitee.com/ftservo/ftservo-bam) 提供舵机动力学模型与辨识参数，供仿真训练参考。本仓提供开源[训练工程](software/training/README.md)与[网页训练工作台](software/training-studio/README.md)，具体模型配置与参数来源见[参数说明](docs/HD-1910-M6参数来源.md)。

---

## 🖥️ 开源训练平台 · Microduck Training Studio

我们还做了 **Microduck Training Studio**：在电脑上通过网页创建训练实验、查看曲线、暂停与继续、评估检查点并导出 ONNX 模型。训练工作台与鸭子上的 Studio 是两个独立服务。

<p align="center"><a href="software/training-studio/README.md"><img src="assets/training-studio-20261025-demo.jpg" alt="Microduck Training Studio 实际界面：三维模型、训练控制与合成演示曲线" width="920"></a><br><sub>训练平台演示界面：3D 为模型预览，曲线为合成演示数据</sub></p>

已完成真实 GPU 短试跑、评估回放和模型导出的链路验证；长训练与自训策略的真机验证仍待完成。

**[训练平台与使用说明](software/training-studio/README.md)** · **[动作实验室指南](software/training-studio/web/custom-actions.md)** · **[训练工程](software/training/README.md)** · [验证记录](software/training-studio/docs/verification.md)

---

## 🧰 工具 · 烧卡、调试与资料

常用软件和开发工具集中在[工具导航](tools/README.md)，按要做的事选择即可。

| 要做什么             | 工具与入口                                                                                                                                                        |
| -------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| 烧录镜像             | **[Rufus 便携版 EXE](tools/rufus/rufus-4.15p.exe)** · [烧卡说明](tools/rufus/README.md)                                                                           |
| 串口与舵机调试       | **[飞特 FD 与串口助手](tools/飞特/README.md)** · [3D 网页调试台](tools/servo-web/README.md)                                                                       |
| 查飞特资料、接入 SDK | **[官方手册、型号规格书与 SDK](docs/飞特资料/README.md)**，标明官网版本和离线副本日期                                                                             |
| 测舵机、分析问题     | [HD1910M 测试工具](tools/FeeTech_HD1910M_Servo/README.md) · [STS3215 测试工具](tools/sts3215Servo_testtool/README.md) · [步态分析](tools/gait-analysis/README.md) |

---

## 🦆 鸭友贡献

这个仓库不是一个人写的。合并进来的代码、实测验证过的结论，都记在这儿。

| 谁                                               | 贡献了什么                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                   |
| ------------------------------------------------ | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| [@yoyojacky](https://github.com/yoyojacky)       | **Rust 版飞特舵机测试工具**（[PR #27](https://github.com/fanhao375/microduck-replica/pull/27)，已合并）。自己实现的最小 STS/SCS 协议（帧打包、校验和、ping、读写寄存器、状态解析），命令行可以扫描总线（带进度条）、读状态、转到指定位置、单颗测试和批量测试，输出位置偏差、峰值电流、峰值负载、电压温度并判定 PASS/FAIL。台架验收一条命令出汇总表 → [`tools/sts3215Servo_testtool/`](tools/sts3215Servo_testtool/)                                                                                                                                                                                                          |
| [@Abo1ish](https://github.com/Abo1ish)           | **IMU 小板固件 + 调试台姿态显示**（[PR #32](https://github.com/fanhao375/microduck-replica/pull/32)，已合并）。给官方没开源的那块 imu_to_dxl 写了 STM32G031 固件底子，在实板上验证过，带主机端测试和一份写清楚边界的 [`VALIDATION.md`](hardware/imu_to_dxl/firmware/VALIDATION.md) → [`hardware/imu_to_dxl/firmware/`](hardware/imu_to_dxl/firmware/)；再用 J-Link 把 IMU 姿态实时读出来并进了网页调试台，3D 鸭子的躯干跟着真板子转（`--imu-jlink`，没板子也能用 `--imu-demo` 先看效果）→ [`tools/servo-web/`](tools/servo-web/)                                                                                             |
| [@yansis2026](https://github.com/yansis2026)     | **手机版中控与离线语音**（[PR #52](https://github.com/fanhao375/microduck-replica/pull/52)，已合并）。在 `/m` 提供手机手柄、模型管理和摄像头画面。手机麦克风通过 HTTPS 把语音送到鸭子，由板载 Vosk 识别，连鸭子热点就能离线使用。贡献者在自己的鸭子上跑通了这套流程，合并版已通过软件回归，待实机复测。见[手机与离线使用指南](software/studio/deploy/OFFLINE.md)。                                                                                                                                                                                                                                                           |
| [@Liangjin5437](https://github.com/Liangjin5437) | **两款主板适配**。为 Cubie A7Z 适配飞特 HD-1910 和总线 IMU，提供热点配网、UART 分组读取、Studio、温控和镜像工具（[#54](https://github.com/fanhao375/microduck-replica/pull/54)），并在自己的 A7Z 上验证了 [IMX219 的 4:3 画面](radxa-cubie-a7z/control/camera/README.md)（[#58](https://github.com/fanhao375/microduck-replica/pull/58)）。为[香橙派 Zero 3W（A733）](software/orangepi-zero3w/README.md)提供预装 Studio、首次网页设密和只读主控（[#55](https://github.com/fanhao375/microduck-replica/pull/55)）。                                                                                                          |
| [@wwwgrass](https://github.com/wwwgrass)         | **Studio 语音、标定与设备维护**。为鸭子加上[豆包语音回复和浏览器试听（#61）](https://github.com/fanhao375/microduck-replica/pull/61)、[手机 AI 对话、头嘴联动和摄像头识图（#62）](https://github.com/fanhao375/microduck-replica/pull/62)。支持在配套驱动下[保持 HOME 站姿验证并保存 IMU 安装方向（#63）](https://github.com/fanhao375/microduck-replica/pull/63)，也能从 Studio [备份和恢复配置、安全关机、下载手机证书（#64）](https://github.com/fanhao375/microduck-replica/pull/64)。另贡献了[IMX219 夜间曝光补丁（#65）](https://github.com/fanhao375/microduck-replica/pull/65)，已完成编译验证，暗光画质待实机验证。 |
| 微信群的鸭友                                     | **Radxa Zero 3W V1.12J 的启动方案**。这批板子（WiFi 换成 AIC8800DS2）光换瑞莎引导还是起不来，他实测出设备树也得换成瑞莎 B1 的：**B1 引导 + B1 DTB + Armbian 6.1.115 内核 + Trixie 系统**，跑通了 → 写进了[踩坑记录](踩坑记录.md#软件)和[镜像使用说明](tools/radxa/镜像使用说明.md#6-如果你的板子不是这一批)                                                                                                                                                                                                                                                                                                                  |

---

## 鸭友的项目

有些鸭友是自己单独开仓库做的，不在这个仓库里，但跟鸭子直接相关、做得好的，放这儿推一下：

| 项目                                                                                                                                         | 作者                                                 | 做什么的                                                                                                                                                                                                                                                                                                                                                                                                                                                  |
| -------------------------------------------------------------------------------------------------------------------------------------------- | ---------------------------------------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| [microduck-color-studio](https://github.com/LathamZ/microduck-color-studio)（[在线试用](https://lathamz.github.io/microduck-color-studio/)） | [@LathamZ](https://github.com/LathamZ)               | **鸭子的 3D 配色工作室，打印前先在网页里把颜色定好。** 70 个零件逐件上色，选材质（PLA / 哑光 / PETG / 金属 / 碳纤 / TPU）和灯光看效果；填上自己手里有哪些耗材，它按库存推荐配色（只用已有 / 补一色 / 丙烯点缀）。还能导入自己的 3MF（比如飞特版），导出**带颜色的多盘 3MF** 和按件拆好的 STL，拓竹 P1S / A1 mini / H2D 有预设。中英文界面，手机上也能看                                                                                                   |
| [MICDUCK_FTHD1901_REBUILD](https://github.com/fengj4780-sudo/MICDUCK_FTHD1901_REBUILD)                                                       | [@fengj4780-sudo](https://github.com/fengj4780-sudo) | **飞特版结构改进 + 可选 CNC 加强件。** 在我们的[可编辑 SolidWorks 图纸](https://github.com/fanhao375/microduck-replica-cad)基础上接着改：适配飞特舵机（他仓库里写作 HD1901，零件文件用的是 HD-1910-C001），加强了薄弱件，修了装配干涉和几个破损的模型。腿部 **5 个零件可以换成 CNC 件**让受力更合理（还在打样测试，他估算 5 件含运费约 45 元）；不做 CNC 直接打印也行，强度也比原版好。附一键打印的 3MF（拓竹 H2D、0.4 mm、5 盘）和改好的 SolidWorks 图纸 |
| [Microduck-kissqy](https://github.com/kissqy/Microduck-kissqy)                                                                               | [@kissqy](https://github.com/kissqy)                 | **飞特 HD1910 的训练流程与控制实现参考。** 提供训练中控、训练环境准备与任务管理说明、ONNX 模型导出，以及机器人中控、固件和演示视频；算法部分的具体训练流程推荐参考这个项目                                                                                                                                                                                                                                                                                |

做了跟鸭子有关的项目（工具、教程、改装、策略……），开 issue 贴个链接，我们加进来。

想加进来：直接开 [issue](https://github.com/fanhao375/microduck-replica/issues) 或提 PR。
硬件、固件、算法、文档、实测数据都算 —— **实测数据尤其欢迎**，这个仓库的规矩是结论如实记录，无论正反。

---

## 资料导航

路径相对于本仓库根目录；机械 CAD 在独立仓库维护。

| 项目           | 仓库位置                                                                                                             | 说明与入口                                                                                         |
| -------------- | -------------------------------------------------------------------------------------------------------------------- | -------------------------------------------------------------------------------------------------- |
| 使用与装配     | [CAD 仓库](https://github.com/fanhao375/microduck-replica-cad) · [BOM/](BOM/README.md)                               | [首次使用指南](docs/上手指南/README.md) · [采购清单](BOM/README.md) · [装配视频](#-保姆级视频教程)   |
| 软件与镜像     | [software/](software/README.md)                                                                                      | [Studio 中控](software/studio/README.md) · [镜像构建](software/image/README.md)                    |
| 训练平台与工程 | [software/training-studio/](software/training-studio/README.md)<br>[software/training/](software/training/README.md) | 网页训练工作台、仿真环境与模型导出                                                                 |
| 电气与固件     | [hardware/](hardware/README.md)                                                                                      | [电路板工程](hardware/README.md) · [IMU 固件](hardware/imu_to_dxl/README.md)                       |
| 调试与分析工具 | [tools/](tools/README.md)                                                                                            | [工具导航](tools/README.md) · 烧卡、串口调试、飞特资料和分析脚本                                   |
| 文档与记录     | [docs/](docs/README.md)                                                                                              | [完整文档导航](docs/README.md) · [踩坑](踩坑记录.md) · [调试](调试记录.md) · [构建](构建日志.md)   |
| 历史与社区     | [docs/](docs/README.md#深入研究与归档)                                                                               | [官方更新跟踪](docs/官方更新跟踪.md) · [历史更新](docs/历史更新.md) · [社区贡献](docs/社区贡献.md) |

---

## 许可与来源

代码、仿真素材和镜像内模型分别适用各自许可，详见[许可与署名](NOTICE.md)及[模型使用条款](software/image/overlay/usr/share/doc/microduck/模型说明.txt)。**复刻镜像仅供个人非商业复刻，不得随收费产品分发。**

本项目与 Pollen Robotics 无隶属关系，未获其背书。
