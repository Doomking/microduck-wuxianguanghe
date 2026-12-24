"""本地人声门控（VAD）：只判断「有没有人声」，不识别内容。

有人声才开云端会话；没人声不连接云端、不上行 → 省云端额度。只做能量检测＋自适应噪声基线，
不依赖 Vosk 小模型，比唤醒词稳定。持续噪声（风扇等）会被当背景校准，不误当人声。
"""
import math
import struct
import time
from collections import deque

# 16 kHz / 16-bit 单声道 PCM：1 秒 = 32000 字节。预录按字节算，跟块大小（原始 64 ms / 降噪 128 ms）无关。
PCM_BYTES_PER_S = 16000 * 2
DEFAULT_PRE_ROLL_S = 1.0


class WakeHandoff:
    """一次唤醒的语音交接：触发前预录块（pre）＋**仍然打开**的采集流（stream）。

    2026-12-22 事故：VAD 一触发就把采集流关掉，之后才建云端会话（WSS 握手＋session.update＋
    重新起 arecord/降噪 共约 3 秒），触发唤醒的那句话已经说完；云端只收到静音，没有
    speech_started / 转写 / 回复，30 秒空闲关闭后又重演 → 表现为「回复一次就再也不回了」。
    修法：触发时不关流，把流和预录一起交给会话——握手期间继续读同一条流，建好后先补发预录
    和这期间攒下的语音，再转实时。
    """
    def __init__(self, stream, pre=()):
        self.stream = stream
        self.pre = list(pre)

    def close(self):
        """放弃这次交接（不开会话 / 会话结束）：关掉流，别留着 arecord 占麦。"""
        stream, self.stream = self.stream, None
        if stream is not None:
            try:
                stream.close()
            except Exception:
                pass


class VoiceActivityGate:
    """energy VAD：连续 require 块 RMS 超过自适应阈值 → 判有人声。

    ratio：阈值 = max(噪声基线*ratio, min_rms)；min_rms 绝对下限。
    warmup：采集管线刚启动的头几块带响瞬态（实测 RMS 400–1000，之后 0.6 s 内衰减到 ~50），
            先攒 warmup 块用最小值立噪声基线，别让瞬态把阈值顶到 1000+ 把正常说话（RMS ~400）盖掉。
    floor 用浮点、不向下漏到 0：旧代码 `int(floor*0.995)` 每块至少截掉 1，空闲几十秒就把基线
    漏到 1 → 阈值只剩 min_rms=120 → 空闲噪声毛刺（真机 RMS 峰值 172、p99 121）三点连击就误唤醒
    （2026-12-22 空闲每分钟空开会话）。现在 floor 只降不升（上升极慢跟踪环境噪声），并夹在
    min_rms/ratio 之上，空闲阈值稳定在 ~150–270，正常说话（RMS ~400）照样过。
    """
    def __init__(self, ratio=3.0, min_rms=150, require=3, floor_window=6, warmup=5,
                 pre_roll_s=DEFAULT_PRE_ROLL_S):
        self.ratio = ratio
        self.min_rms = min_rms
        self.floor_min = max(1.0, min_rms / ratio)  # 阈值已被 min_rms 兜底，floor 再低没意义
        self.require = require
        self.floor_window = floor_window
        self.warmup = warmup
        self.pre_roll_s = pre_roll_s

    def wait_for_speech(self, audio, timeout=0, should_stop=None):
        """听人声；听到 → WakeHandoff（流不关＋触发前预录），没听到 → None。

        timeout=0 表示一直听。should_stop 每块（≈128 ms）查一次，返回 True 就收流退出。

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
        pre = deque()
        pre_bytes = 0
        pre_budget = max(0, int(self.pre_roll_s * PCM_BYTES_PER_S))
        try:
            for mono in gen:
                if should_stop is not None and should_stop():
                    return None
                pre.append(mono)
                pre_bytes += len(mono)
                while pre and pre_bytes > pre_budget:   # 只留触发前 pre_roll_s 秒
                    pre_bytes -= len(pre.popleft())
                n = len(mono) // 2
                if n == 0:
                    continue
                samples = struct.unpack('<%dh' % n, mono)
                rms = int(math.sqrt(sum(x * x for x in samples) / n))
                if len(warm) < self.warmup:
                    warm.append(rms)
                    if len(warm) == self.warmup:
                        floor = float(max(self.floor_min, min(warm)))
                        recent.extend([floor] * self.floor_window)
                    continue
                if floor is None:
                    floor = float(max(self.floor_min, rms))
                if rms < floor:
                    floor = max(self.floor_min, 0.9 * floor + 0.1 * rms)   # 快速跟踪噪声下降
                else:
                    floor = max(self.floor_min, 0.999 * floor + 0.001 * rms)  # 极慢上升，避免人声拉高基线
                recent.append(floor)
                baseline = max(min(recent), self.floor_min)
                threshold = max(baseline * self.ratio, self.min_rms)
                if rms > threshold:
                    count += 1
                    if count >= self.require:
                        handoff = WakeHandoff(gen, pre)
                        gen = None      # 流交给会话继续读，别在 finally 里关掉
                        return handoff
                else:
                    count = 0
                if deadline is not None and time.monotonic() > deadline:
                    return None
            return None
        finally:
            if gen is not None:
                gen.close()

    def listens_for_speech(self, audio, timeout=0, should_stop=None):
        """旧接口：听到人声返回 True（并关流）。要走交接的调用方用 wait_for_speech。"""
        handoff = self.wait_for_speech(audio, timeout, should_stop)
        if handoff is None:
            return False
        handoff.close()
        return True
