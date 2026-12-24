#!/bin/sh
# install-duck-voice.sh — 方案 A：把端到端语音服务装到 replica 鸭子（免重烧）。
#
# 用法：sh install-duck-voice.sh <鸭子IP> [release公钥.pub] [--dry-run] [--start]
#   --dry-run  只打印将要做的事，不连鸭子、不改任何东西。
#   --start    装完立即启动（默认只 enable 开机自启；服务骨架需集成+配置后才真正可用）。
#
# 做三件事：
#   ① 把你的 release 公钥加进鸭子信任库（以后你签的更新包它都认）；
#   ② 装 duck-voice 运行文件到 /opt/duck-voice/（独立目录，不碰 updater 签名树）＋service 单元；
#   ③ daemon-reload ＋ enable（开机自启）。
#
# 注意：服务当前为骨架（音频/云端集成待接），装好后需在 Studio「设置→端到端语音」填配置，
#       并完成硬件/云端集成才能真正对话。本脚本只负责「信任＋安装」这道便利工序。
set -eu

HERE=$(cd "$(dirname "$0")" && pwd -P)
# 位置参数（IP、公钥）与开关（--dry-run/--start）分离解析，避免开关被当成 IP。
IP=""
PUBKEY=""
DRY=0
START=0
for arg in "$@"; do
    case "$arg" in
        --dry-run) DRY=1 ;;
        --start) START=1 ;;
        *) if [ -z "$IP" ]; then IP="$arg"; elif [ -z "$PUBKEY" ]; then PUBKEY="$arg"; fi ;;
    esac
done

[ -n "$IP" ] || { echo "用法：sh install-duck-voice.sh <鸭子IP> [release公钥.pub] [--dry-run] [--start]" >&2; exit 2; }

# 运行文件白名单（与 updater/package.py DUCK_VOICE 一致；不含测试/mock/README）。
MODULES="duck_voice.py voice_tools.py voice_client.py voice_confirm.py voice_battery.py voice_avoid.py voice_runtime.py voice_arbiter.py voice_denoise.py voice_gate.py voice_camera.py voice_tof.py voice_volume.py motion_intent.py tof_probe.py phrase_relaxed.wav phrase_shutdown.wav battery_low_15.wav battery_critical_10.wav"
REMOTE_DIR=/opt/duck-voice
UNIT_PATH=/etc/systemd/system/duck-voice.service

# 生成 service 单元内容（ExecStart 指向独立安装目录 /opt/duck-voice）。
unit_content() {
    cat <<'UNIT'
[Unit]
Description=Microduck end-to-end realtime voice bridge
Conflicts=duck-echo.service
After=sound.target microduck-studio.service aic3104-init.service
Wants=microduck-studio.service
[Service]
Type=simple
User=radxa
SupplementaryGroups=audio input robot
StateDirectory=duck-voice
StateDirectoryMode=0700
Environment=PYTHONUNBUFFERED=1
Environment=OPENBLAS_NUM_THREADS=1
Environment=OMP_NUM_THREADS=1
Environment=GST_REGISTRY=/var/lib/duck-voice/gst-registry.bin
ExecStart=/usr/bin/python3 /opt/duck-voice/duck_voice.py daemon --config /var/lib/microduck-studio/voice-realtime.json
Restart=on-failure
RestartSec=3
TimeoutStopSec=5
KillMode=control-group
Nice=10
MemoryMax=640M
NoNewPrivileges=true
ProtectSystem=strict
ProtectHome=true
PrivateTmp=true
RestrictAddressFamilies=AF_UNIX AF_INET AF_INET6
[Install]
WantedBy=multi-user.target
UNIT
}

# 仲裁器单元（root，按云连通性切换 duck-voice/duck-echo 占麦）。
arbiter_unit_content() {
    cat <<'UNIT'
[Unit]
Description=Microduck voice mic arbiter (cloud duck-voice vs offline duck-echo)
After=network.target microduck-studio.service aic3104-init.service
[Service]
Type=simple
User=root
Environment=PYTHONUNBUFFERED=1
ExecStart=/usr/bin/python3 /opt/duck-voice/voice_arbiter.py
Restart=on-failure
RestartSec=3
TimeoutStopSec=5
[Install]
WantedBy=multi-user.target
UNIT
}

say() { echo "[install-duck-voice] $*"; }

if [ "$DRY" = 1 ]; then
    say "干跑：目标鸭子 $IP"
    say "  将 scp 运行文件：$MODULES → $IP:$REMOTE_DIR/"
    say "  将安装 service 单元 → $IP:$UNIT_PATH"
    if [ -n "$PUBKEY" ]; then
        say "  将加公钥 $PUBKEY → $IP:/etc/robot/trusted_keys/release-wuxianguanghe.pub"
        say "                    及 /etc/microduck-updater/trusted_keys/release-wuxianguanghe.pub"
    else
        say "  （未给公钥：跳过信任库步骤；你的签名包将不被信任）"
    fi
    say "  将 daemon-reload ＋ 装仲裁器单元 ＋ unmask duck-echo ＋ disable duck-voice ＋ enable microduck-voice-arbiter$([ "$START" = 1 ] && echo ' ＋ start 仲裁器')"
    say "干跑结束，未做任何改动。"
    exit 0
fi

# 真实安装：先打包运行文件＋单元＋公钥，scp 到鸭子，再 SSH 执行安装。
command -v ssh >/dev/null 2>&1 || { echo "缺少 ssh" >&2; exit 1; }
STAGE=$(mktemp -d)
trap 'rm -rf "$STAGE"' EXIT
for m in $MODULES; do
    [ -f "$HERE/$m" ] || { echo "缺少运行文件：$HERE/$m" >&2; exit 1; }
    cp "$HERE/$m" "$STAGE/$m"
done
unit_content > "$STAGE/duck-voice.service"
arbiter_unit_content > "$STAGE/microduck-voice-arbiter.service"
if [ -n "$PUBKEY" ]; then
    [ -f "$PUBKEY" ] || { echo "公钥文件不存在：$PUBKEY" >&2; exit 1; }
    cp "$PUBKEY" "$STAGE/release-wuxianguanghe.pub"
fi

say "打包并上传到 $IP …"
tar -czf "$STAGE/payload.tgz" -C "$STAGE" $MODULES duck-voice.service microduck-voice-arbiter.service $([ -n "$PUBKEY" ] && echo release-wuxianguanghe.pub)
scp -q "$STAGE/payload.tgz" "radxa@$IP:/tmp/duck-voice-install.tgz"

say "在 $IP 上安装 …"
# 两段式：先把安装脚本传到鸭子，再开一个带 tty 的登录会话执行。
# 副本鸭出厂「只认钥匙、sudo 要密码」：旧的 `sh -s` 走 heredoc 占住 stdin，
# sudo 没法弹密码提示（提示会和脚本正文抢同一个 tty）；拆开后正文走文件、
# 密码走终端，免密设备也完全不受影响。
ssh "radxa@$IP" "cat > /tmp/duck-voice-install.sh" <<'REMOTE'
set -eu
cd /tmp
mkdir -p /tmp/duck-voice-install
tar -xzf /tmp/duck-voice-install.tgz -C /tmp/duck-voice-install
sudo install -d -o root -g root -m 0755 /opt/duck-voice
for m in duck_voice.py voice_tools.py voice_client.py voice_confirm.py voice_battery.py voice_avoid.py voice_runtime.py voice_arbiter.py voice_denoise.py voice_gate.py voice_camera.py voice_tof.py voice_volume.py motion_intent.py tof_probe.py phrase_relaxed.wav phrase_shutdown.wav battery_low_15.wav battery_critical_10.wav; do
    sudo install -o root -g root -m 0644 "/tmp/duck-voice-install/$m" "/opt/duck-voice/$m"
done
sudo install -o root -g root -m 0644 /tmp/duck-voice-install/duck-voice.service /etc/systemd/system/duck-voice.service
sudo install -o root -g root -m 0644 /tmp/duck-voice-install/microduck-voice-arbiter.service /etc/systemd/system/microduck-voice-arbiter.service
if [ -f /tmp/duck-voice-install/release-wuxianguanghe.pub ]; then
    for d in /etc/robot/trusted_keys /etc/microduck-updater/trusted_keys; do
        sudo install -d -o root -g root -m 0755 "$d"
        sudo install -o root -g root -m 0644 /tmp/duck-voice-install/release-wuxianguanghe.pub "$d/release-wuxianguanghe.pub"
    done
fi
sudo systemctl daemon-reload
sudo systemctl unmask duck-echo 2>/dev/null || true
sudo systemctl disable duck-voice 2>/dev/null || true
sudo systemctl enable microduck-voice-arbiter
[ "$START" = 1 ] && sudo systemctl start microduck-voice-arbiter || true
rm -rf /tmp/duck-voice-install /tmp/duck-voice-install.tgz
echo "安装完成。"
REMOTE
ssh -tt "radxa@$IP" "START=$START sh /tmp/duck-voice-install.sh; rc=\$?; rm -f /tmp/duck-voice-install.sh; exit \$rc"
say "完成。去 Studio「设置→端到端语音」填配置；服务需集成+配置后才真正可用。"
