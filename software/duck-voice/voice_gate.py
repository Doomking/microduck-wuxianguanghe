"""本地人声门控（VAD）：只判断「有没有人声」，不识别内容。

有人声才开云端会话；没人声不连接云端、不上行 → 省云端额度。只做能量检测＋自适应噪声基线，
不依赖 Vosk 小模型，比唤醒词稳定。持续噪声（风扇等）会被当背景校准，不误当人声。
"""
import math
import struct
import time
from collections import deque


class VoiceActivityGate:
    """energy VAD：连续 require 块 RMS 超过自适应阈值 → 判有人声。

    ratio：阈值 = max(噪声基线*ratio, min_rms)；min_rms 绝对下限。
    warmup：采集管线刚启动的头几块带响瞬态（实测 RMS 400–1000，之后 0.6 s 内衰减到 ~50），
            先攒 warmup 块用最小值立噪声基线，别让瞬态把阈值顶到 1000+ 把正常说话（RMS ~400）盖掉。
    """
    def __init__(self, ratio=3.0, min_rms=120, require=3, floor_window=6, warmup=5):
        self.ratio = ratio
        self.min_rms = min_rms
        self.require = require
        self.floor_window = floor_window
        self.warmup = warmup

    def listens_for_speech(self, audio, timeout=0, should_stop=None):
        """听人声；timeout=0 表示一直听。should_stop 每块（≈128 ms）查一次，返回 True 就收流退出。

        调用方要能在长时间监听中插播提醒：必须靠 should_stop 打断同一条采集流，**不能**用短
        超时反复重开 arecord/gst 管线——重开会把噪声基线重置到启动瞬态、阈值飙到 1000–2000，
        正常说话永远过不了（2026-12-23 语音不响应事故）。
        """
        deadline = time.monotonic() + timeout if timeout else None
        gen = audio.capture_stream()
        floor = None
        recent = deque(maxlen=self.floor_window)
        count = 0
        warm = []
        try:
            for mono in gen:
                if should_stop is not None and should_stop():
                    return False
                n = len(mono) // 2
                if n == 0:
                    continue
                samples = struct.unpack('<%dh' % n, mono)
                rms = int(math.sqrt(sum(x * x for x in samples) / n))
                if len(warm) < self.warmup:
                    warm.append(rms)
                    if len(warm) == self.warmup:
                        floor = max(1, min(warm))
                        recent.extend([floor] * self.floor_window)
                    continue
                if floor is None:
                    floor = rms
                if rms < floor:
                    floor = max(1, int(0.9 * floor + 0.1 * rms))  # 快速跟踪噪声下降
                else:
                    floor = max(1, int(floor * 0.995))  # 噪声上升缓慢，避免人声拉高基线
                recent.append(floor)
                baseline = max(min(recent), 1)
                threshold = max(int(baseline * self.ratio), self.min_rms)
                if rms > threshold:
                    count += 1
                    if count >= self.require:
                        return True
                else:
                    count = 0
                if deadline is not None and time.monotonic() > deadline:
                    return False
            return False
        finally:
            gen.close()
