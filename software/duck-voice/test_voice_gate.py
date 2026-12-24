"""本地人声门控 VAD：只判有人声，打桩验证。"""
import struct
import unittest

from voice_gate import PCM_BYTES_PER_S, VoiceActivityGate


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

    def test_idle_noise_does_not_drift_threshold_down_to_false_wake(self):
        # 2026-12-22 真机：旧 floor 用 int(floor*0.995) 每块至少截掉 1，空闲几十秒基线就漏到 1 →
        # 阈值只剩 min_rms=120，房间噪声毛刺（实测 RMS 峰值 172、p99 121）三连击就误唤醒。
        # 现在 floor 是浮点且夹在 min_rms/ratio 之上：长时间空闲后噪声毛刺仍不该触发。
        blocks = [tone(50)] * 400 + [tone(130)] * 3
        audio = FakeAudio(blocks)
        gate = VoiceActivityGate()   # 默认 min_rms=150
        self.assertFalse(gate.listens_for_speech(audio))

    def test_speech_still_detected_after_long_idle(self):
        blocks = [tone(50)] * 400 + [tone(400)] * 3
        audio = FakeAudio(blocks)
        gate = VoiceActivityGate()
        self.assertTrue(gate.listens_for_speech(audio))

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



class HandoffTests(unittest.TestCase):
    """2026-12-22：唤醒时不能关流，要连同触发前的预录交给会话。

    旧流程听到人声→关流→建云端会话（握手＋session.update＋重开 arecord/降噪 约 3 秒），
    触发唤醒的那句话已经说完，云端只收到静音 → 回复一次以后再问就不回。
    """

    def test_wake_keeps_stream_open_and_carries_pre_roll(self):
        blocks = [tone(40)] * 6 + [tone(2000)] * 3 + [tone(100)] * 4
        audio = FakeAudio(blocks)
        gate = VoiceActivityGate(ratio=3.0, min_rms=120, require=3)
        h = gate.wait_for_speech(audio)
        self.assertIsNotNone(h)
        self.assertFalse(audio.closed)            # 流还开着，交给会话接着读
        self.assertEqual(h.pre[-1], blocks[8])    # 预录最后一块是触发块
        self.assertEqual(list(h.stream), blocks[9:])  # 会话继续读同一条流
        self.assertTrue(audio.closed)             # 流自然读完才关

    def test_zero_pre_roll_keeps_no_history(self):
        blocks = [tone(40)] * 6 + [tone(2000)] * 3 + [tone(100)]
        audio = FakeAudio(blocks)
        gate = VoiceActivityGate(ratio=3.0, min_rms=120, require=3, pre_roll_s=0.0)
        h = gate.wait_for_speech(audio)
        self.assertIsNotNone(h)
        self.assertEqual(h.pre, [])
        h.close()
        self.assertTrue(audio.closed)             # 放弃交接要关流，别留 arecord 占麦

    def test_pre_roll_only_keeps_recent_seconds(self):
        blocks = [tone(40)] * 6 + [tone(2000)] * 3
        audio = FakeAudio(blocks)
        budget_s = 2 * len(blocks[0]) / float(PCM_BYTES_PER_S)   # 只够 2 块
        gate = VoiceActivityGate(ratio=3.0, min_rms=120, require=3, pre_roll_s=budget_s)
        h = gate.wait_for_speech(audio)
        self.assertIsNotNone(h)
        self.assertEqual(list(h.pre), blocks[-2:])
        h.close()

    def test_no_speech_returns_none_and_closes(self):
        audio = FakeAudio([tone(40)] * 12)
        gate = VoiceActivityGate(ratio=3.0, min_rms=120, require=3)
        self.assertIsNone(gate.wait_for_speech(audio))
        self.assertTrue(audio.closed)


if __name__ == '__main__':
    unittest.main()
