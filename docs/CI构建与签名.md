# CI 构建与签名（无限光河）

状态：current。GitHub Actions 自动构建＋签名＋发布；普通 push 只跑测试，发布靠 tag/手动。

## 触发方式（不是每次 push 都发布）

| 动作 | workflow | 结果 |
|---|---|---|
| 任意 push / PR | `tests.yml` | 只跑 smoke 测试 |
| 打 tag `microduck-software-v<版本>` 或手动 | `build-software.yml` | 构建＋签名＋发布软件包到 Release |
| 打 tag `microduck-wuxianguanghe-image-<标签>` 或手动 | `build-image.yml` | 构建＋发布出厂镜像到 Release |

不需要构建的改动正常 push 即可，不会误发布。

## 一次性设置：签名密钥 secret

仓库 Settings → Secrets and variables → Actions → New repository secret，加三个：

| Secret | 内容 |
|---|---|
| `MINISIGN_PRIVATE_KEY` | `~/microduck-keys/release-wuxianguanghe.key` 文件全文 |
| `MINISIGN_PUBLIC_KEY` | `~/microduck-keys/release-wuxianguanghe.pub` 文件全文 |
| `MINISIGN_PASSWORD` | 私钥密码（钥匙串：`security find-generic-password -s microduck-wuxianguanghe-minisign -w`） |

CI 用 `MINISIGN_PASSWORD` 经 expect 喂给 minisign（密码走环境变量，不进命令行/日志）。
`build_package.py` 已支持带密码私钥（`_sign_file`，见 `tests/test_signing.py`）。

## 发布软件包

```sh
git tag microduck-software-v2026.12.5 && git push wuxianguanghe microduck-software-v2026.12.5
```
或在 Actions 页手动跑 `Build signed software package`（填版本）。产物发到你仓库的 GitHub Release。
**前提**：发布用的提交须在默认分支（master）上——先把功能分支合并到 master 再打 tag。

## 发布镜像

手动跑 `Build factory image`，填五个下载地址：底图 `.img.xz`、`payload.tgz`、签名软件包 `.software-update.tar`、
`updaterd` 引擎二进制、语音资源打包。公钥从 `MINISIGN_PUBLIC_KEY` secret 注入，bake 进镜像信任库
（`SOFTWARE_UPDATE_PUBLIC_KEY` → apply-rootfs → bootstrap），你的镜像认你签的包。

镜像构建前提：底图（社区 R1 经 tools/radxa 转换）、payload（从调好的鸭子 capture-payload.sh 拉）、
引擎与语音资源（可从上游 Release 获取）。CI 在 ubuntu-24.04 用 qemu-user-static 跑 AArch64。

## 密钥保管

私钥＋密码是信任根：备份进密码管理器/加密处，**绝不进 git**。CI secret 不是备份替代品。
换电脑：还原私钥文件＋密码即可；走 CI 则与本地电脑解耦。详见密钥生成记录。

## 本地手动构建（不用 CI 时）

```sh
# 软件包（Linux/WSL，py3.11+，minisign/zstd/expect）
cd software/updater
MINISIGN_PASSWORD=<密码> python3.11 build_package.py --repo ../.. --ref <提交> --version <版本> \
  --output ~/pkg-out --signing-key ~/microduck-keys/release-wuxianguanghe.key \
  --public-key ~/microduck-keys/release-wuxianguanghe.pub
# 镜像（root）
sudo SOFTWARE_UPDATE_PUBLIC_KEY=<公钥> ... sh software/image/build-image.sh 底图 payload.tgz software/studio ~/out
```
