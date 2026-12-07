"""麦克风仲裁器（root 运行）：按云连通性在 duck-voice（在线端到端）与 duck-echo（离线口令）间切换。

为什么需要它：duck-voice/duck-echo 都以 radxa+NoNewPrivileges 运行，互相无权 systemctl；
麦克风又是独占资源。故由一个 root 仲裁统一决定谁占麦：
- 云端可达 → 停 duck-echo、起 duck-voice（增益 0dB，端到端云对话＋全运动）。
- 云端断开 → 停 duck-voice、起 duck-echo（离线 Vosk 口令，自管增益）。
带迟滞防抖（连续 N 次失败才判离线、连续 M 次成功才回在线），避免网络抖动来回切。
切换先停旧引擎再启新引擎，中间留 grace 让 arecord 真正释放麦克风。
"""
import json
import socket
import subprocess
import sys
import time
from urllib.parse import urlparse

CONFIG = '/var/lib/microduck-studio/voice-realtime.json'
ONLINE_UNIT = 'duck-voice.service'
OFFLINE_UNIT = 'duck-echo.service'


def cloud_host(config_path=CONFIG):
    """读 Studio 当前语音连接的 base_url 主机名（探测目标）；无配置返回 None。"""
    try:
        with open(config_path, encoding='utf-8') as f:
            state = json.load(f)
        conn = next((c for c in state.get('connections', []) if c.get('id') == state.get('current_id')), None)
        if not conn or not conn.get('base_url'):
            return None
        return urlparse(conn['base_url']).hostname
    except (OSError, ValueError, StopIteration):
        return None


def reachable(host, port=443, timeout=3.0):
    """TCP 连通性探测（云 WSS 走 443）：能建立连接即判在线。"""
    if not host:
        return False
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


class VoiceArbiter:
    """迟滞状态机＋切换执行。probe/manage/sleep 均可注入，便于单测。

    manage(state)：执行实际切换（systemctl）；state ∈ {'online','offline'}。
    """
    def __init__(self, probe, manage, sleep=time.sleep, interval=3.0,
                 fail_threshold=3, ok_threshold=2, grace=0.5):
        self.probe = probe
        self.manage = manage
        self.sleep = sleep
        self.interval = interval
        self.fail_threshold = fail_threshold
        self.ok_threshold = ok_threshold
        self.grace = grace
        self.state = None
        self.fails = 0
        self.oks = 0

    def decide(self, up):
        """喂一次探测结果，返回需要切换到的新状态（无需切换返回 None）。含迟滞与首帧立即决策。"""
        if up:
            self.oks += 1
            self.fails = 0
        else:
            self.fails += 1
            self.oks = 0
        if self.state is None:
            # 首帧：立即按当前连通性选边，不等阈值（开机尽快可用）。
            self.state = 'online' if up else 'offline'
            return self.state
        if self.state != 'online' and self.oks >= self.ok_threshold:
            self.state = 'online'
            return 'online'
        if self.state != 'offline' and self.fails >= self.fail_threshold:
            self.state = 'offline'
            return 'offline'
        return None

    def apply(self, state):
        """先停对侧引擎、留 grace 释放麦、再启本侧引擎（避免双开抢麦）。"""
        if state == 'online':
            stop, start = OFFLINE_UNIT, ONLINE_UNIT
        else:
            stop, start = ONLINE_UNIT, OFFLINE_UNIT
        self.manage('stop', stop)
        self.sleep(self.grace)
        self.manage('start', start)

    def run(self):
        while True:
            target = self.decide(self.probe())
            if target is not None:
                self.apply(target)
            self.sleep(self.interval)


def _systemctl(action, unit):
    subprocess.run(['systemctl', action, unit], stdout=subprocess.DEVNULL,
                   stderr=subprocess.DEVNULL, timeout=30, check=False)


def main():
    host = cloud_host()
    print(f'[voice-arbiter] 探测目标: {host}', flush=True)
    arbiter = VoiceArbiter(probe=lambda: reachable(host), manage=_systemctl)
    arbiter.run()


if __name__ == '__main__':
    main()
