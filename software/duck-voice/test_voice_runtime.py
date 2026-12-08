"""voice_runtime 真机组件单测：PGA 增益设置（防削顶）＋RobotClient 异步 RPC 接口。

不依赖真声卡/robotd：subprocess 与 socket 均打桩。半双工回声抑制在 session_once 内，
由真机集成验证（仿真台架见 test_voice_session）。
"""
import asyncio
import unittest
from unittest import mock

import json
import voice_runtime as vr


class CaptureGainTests(unittest.TestCase):
    def test_enables_hpf_and_sets_gain(self):
        # 核心：启用 ADC HPF 去直流（根因修复）＋默认增益 60。两次 amixer 调用。
        with mock.patch.object(vr.subprocess, 'run') as run:
            vr.set_capture_gain()
            calls = [c[0][0] for c in run.call_args_list]
            hpf = next(a for a in calls if 'name=ADC HPF Cut-off' in a)
            self.assertEqual(hpf[-1], '1,1')  # 0.0045xFs，滤直流
            gain = next(a for a in calls if 'name=PGA Capture Volume' in a)
            self.assertEqual(gain[-1], '60,60')

    def test_custom_gain_value(self):
        with mock.patch.object(vr.subprocess, 'run') as run:
            vr.set_capture_gain(6)
            self.assertEqual(run.call_args[0][0][-1], '6,6')

    def test_swallows_missing_soundcard(self):
        # 无声卡/控件时不抛异常（不致命）。
        with mock.patch.object(vr.subprocess, 'run', side_effect=OSError('no card')):
            vr.set_capture_gain()  # 不应抛出


class PlaybackVolumeTests(unittest.TestCase):
    def test_sets_four_output_controls(self):
        # 启动设 HP/HPCOM 的 DAC 与末级音量共 4 个控件，舒适电平（持久化防被改）。
        with mock.patch.object(vr.subprocess, 'run') as run:
            vr.set_playback_volume(dac=90, hp=4)
            self.assertEqual(run.call_count, 4)
            names = [c[0][0][4] for c in run.call_args_list]
            self.assertIn('name=HP DAC Playback Volume', names)
            self.assertIn('name=HP Playback Volume', names)
            self.assertEqual(run.call_args_list[0][0][0][-1], '90,90')

    def test_swallows_missing_control(self):
        with mock.patch.object(vr.subprocess, 'run', side_effect=OSError('no ctl')):
            vr.set_playback_volume()  # 不应抛出


class RobotClientAsyncTests(unittest.TestCase):
    def test_call_is_async_and_returns_result(self):
        # ToolExecutor 约定 robot.call 为 async；验证返回 result 字段且可 await。
        client = vr.RobotClient(sock='/nonexistent.sock')
        with mock.patch.object(client, '_call_sync', return_value={'ok': True}) as m:
            result = asyncio.run(client.call('robot.busStatus', {}))
            self.assertEqual(result, {'ok': True})
            m.assert_called_once_with('robot.busStatus', {})


class FakeRec:
    """假 Vosk 识别器：按脚本返回 (是否端点, 文本)。"""
    def __init__(self, results):
        self.results = list(results); self.i = 0; self.endpoint = False; self.text = ''
    def AcceptWaveform(self, mono):
        if self.i < len(self.results):
            self.endpoint, self.text = self.results[self.i]; self.i += 1
        else:
            self.endpoint, self.text = False, ''
        return self.endpoint
    def Result(self):
        return json.dumps({'text': self.text if self.endpoint else ''})
    def PartialResult(self):
        return json.dumps({'partial': self.text if not self.endpoint else ''})


class FakeAudio:
    def __init__(self, chunks):
        self.chunks = chunks; self.closed = False
    def capture_stream(self):
        try:
            for c in self.chunks:
                yield c
        finally:
            self.closed = True


class WakeTests(unittest.TestCase):
    def test_wake_match(self):
        self.assertTrue(vr.wake_match('鸭 鸭', '鸭鸭'))
        self.assertTrue(vr.wake_match('你好鸭鸭', '鸭鸭'))
        self.assertFalse(vr.wake_match('你好', '鸭鸭'))
        self.assertFalse(vr.wake_match('', '鸭鸭'))
        self.assertFalse(vr.wake_match('鸭鸭', ''))

    def test_wake_grammar_limits_vocab(self):
        g = json.loads(vr.wake_grammar('鸭鸭'))
        self.assertEqual(g, ['鸭鸭', '[unk]'])

    def test_wake_detected_partial_and_releases_mic(self):
        audio = FakeAudio([b'x', b'y'])
        gate = vr.WakeGate('鸭鸭', rec=FakeRec([(False, '鸭鸭')]))
        self.assertTrue(gate.listens_for_wake(audio))
        self.assertTrue(audio.closed)  # 释放麦克风

    def test_wake_detected_endpoint(self):
        audio = FakeAudio([b'x'])
        gate = vr.WakeGate('鸭鸭', rec=FakeRec([(True, '鸭鸭')]))
        self.assertTrue(gate.listens_for_wake(audio))

    def test_wake_timeout_returns_false(self):
        audio = FakeAudio([b'x'] * 100)
        gate = vr.WakeGate('鸭鸭', rec=FakeRec([(False, '别的')]))
        self.assertFalse(gate.listens_for_wake(audio, timeout=0))
        self.assertTrue(audio.closed)


if __name__ == '__main__':
    unittest.main()
