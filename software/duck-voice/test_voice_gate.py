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
    def test_no_speech_returns_false_and_closes(self):
        audio = FakeAudio([tone(50)] * 5)
        gate = VoiceActivityGate(ratio=3.0, min_rms=120, require=3)
        self.assertFalse(gate.listens_for_speech(audio))
        self.assertTrue(audio.closed)

    def test_speech_detected_after_require(self):
        # 低噪声块建立基线，然后 3 块高声触发
        blocks = [tone(40)] * 3 + [tone(2000)] * 3
        audio = FakeAudio(blocks)
        gate = VoiceActivityGate(ratio=3.0, min_rms=120, require=3)
        self.assertTrue(gate.listens_for_speech(audio))

    def test_brief_loud_no_repeat_does_not_fire(self):
        # 单块高声不够 require，不触发
        blocks = [tone(40)] * 3 + [tone(2000)] + [tone(40)] * 3
        audio = FakeAudio(blocks)
        gate = VoiceActivityGate(ratio=3.0, min_rms=120, require=3)
        self.assertFalse(gate.listens_for_speech(audio))


if __name__ == '__main__':
    unittest.main()
