# SD 卡烧录步骤（新鸭子首次开机）

**第 1 步：下载镜像**

- 下载 `microduck-replica-20261104.img.xz`（837 MB）+ `.sha256` 到 `～/Downloads/`，校验 SHA256。

**第 2 步：安装烧录软件**

- 从 [https://etcher.balena.io/](https://etcher.balena.io/) 下载 **balenaEtcher macOS 版**，装进「应用程序」。

**第 3 步：SD卡 连接到 Mac**

- SD 卡（≥8 GB，推荐 32 GB）→ 读卡器 → Mac。

**第 4 步：烧录**

- 打开 balenaEtcher → **Flash from file** → 选「下载」里的 `.img.xz`（不解压）→ **Select target** 选 SD 卡（核对容量）→ **Flash**。
- balenaEtcher 写完会自动**回读校验（Validating）**，等它跑完、显示成功再拔卡。
- 弹「需要格式化」点取消。

**第 5 步：装卡上电**

- 断电插卡进鸭子主控；IMU 和 15 颗舵机接好（**IMU 必须首启前接好**）。
- 上电等约 3 分钟，记下热点名。

**第 6 步：手机配网**

- 连热点 `Microduck-xxxx`，密码 `microduck`。
- 浏览器开 `http://10.42.0.1:8000/` → 选家里 WiFi、填密码 → 手机连回家里 WiFi。

**第 7 步：Mac 校准**

- 浏览器开 `http://duck-xxxx.local:8000/`（xxxx = 热点那 4 位，mDNS 自动解析，不用配 hosts）。
- 上手清单：舵机零位 → IMU 方向 → 写进主程序 → 配手柄 → 测急停 → 站走。

---

详细版见 [software/image/烧录和第一次使用.md](../../software/image/烧录和第一次使用.md)。
