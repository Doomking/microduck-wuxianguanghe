"""本地人声门控 VAD：只判有人声，打桩验证。"""
import struct
import unittest

from voice_gate import VoiceActivityGate


class FakeAudio:
    def __init__(self, chunks):
        self.chunks = list(chunks); self.closed = False
    def capture_stream(self):
        try:
            for c in self.chunks:
                yield c
        finally:
            self.closed = True


def tone(rms, samples=320):
    # 构造 RMS 接近 rms 的正弦波单声道 PCM（16000Hz 假设）
    import math
    amp = int(rms * math.sqrt(2))
    data = struct.pack('<%dh' % samples, *[int(amp * math.sin(2 * math.pi * 440 * i / 16000)) for i in range(samples)])
    return data


class GateTests(unittest.TestCase):
    """默认 warmup=5：前 5 块当作管线启动瞬态区，只用它们的最小值立基线。"""

    def test_no_speech_returns_false_and_closes(self):
        audio = FakeAudio([tone(50)] * 8)
        gate = VoiceActivityGate(ratio=3.0, min_rms=120, require=3)
        self.assertFalse(gate.listens_for_speech(audio))
        self.assertTrue(audio.closed)

    def test_speech_detected_after_require(self):
        # 5 块暖机（低噪声）建立基线，然后 3 块高声触发
        blocks = [tone(40)] * 6 + [tone(2000)] * 3
        audio = FakeAudio(blocks)
        gate = VoiceActivityGate(ratio=3.0, min_rms=120, require=3)
        self.assertTrue(gate.listens_for_speech(audio))

    def test_brief_loud_no_repeat_does_not_fire(self):
        # 单块高声不够 require，不触发
        blocks = [tone(40)] * 6 + [tone(2000)] + [tone(40)] * 3
        audio = FakeAudio(blocks)
        gate = VoiceActivityGate(ratio=3.0, min_rms=120, require=3)
        self.assertFalse(gate.listens_for_speech(audio))

    def test_loud_startup_transient_does_not_deafen_gate(self):
        # 2026-12-23 真机：管线启动首块瞬态 RMS ~600，若拿它当基线，阈值 1800，说话 RMS 400 过不了。
        # warmup 用前 5 块的最小值立基线 → 瞬态被丢弃，正常说话照样触发。
        blocks = [tone(600)] + [tone(50)] * 4 + [tone(400)] * 3
        audio = FakeAudio(blocks)
        gate = VoiceActivityGate(ratio=3.0, min_rms=120, require=3)
        self.assertTrue(gate.listens_for_speech(audio, 0))

    def test_should_stop_interrupts_stream_without_waiting_timeout(self):
        # 长时间监听（timeout=0）要能被 should_stop 每块打断（电量提醒排队时收流去播报）。
        audio = FakeAudio([tone(50)] * 50)
        calls = []
        def stop():
            calls.append(1)
            return len(calls) >= 3
        gate = VoiceActivityGate(ratio=3.0, min_rms=120, require=3)
        self.assertFalse(gate.listens_for_speech(audio, 0, stop))
        self.assertEqual(len(calls), 3)
        self.assertTrue(audio.closed)

    def test_timeout_still_returns_false(self):
        audio = FakeAudio([tone(50)] * 50)
        gate = VoiceActivityGate(ratio=3.0, min_rms=120, require=3)
        self.assertFalse(gate.listens_for_speech(audio, 0.000001))
        self.assertTrue(audio.closed)


if __name__ == '__main__':
    unittest.main()
