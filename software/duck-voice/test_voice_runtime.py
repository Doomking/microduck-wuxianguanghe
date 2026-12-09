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


class AvoidanceParamsTests(unittest.TestCase):
    """避障参数：环境变量 > 配置 avoidance 段 > 默认，真机调参不用改 Studio。"""
    def setUp(self):
        self.env = mock.patch.dict(vr.os.environ, {}, clear=True)
        self.env.start()
        self.addCleanup(self.env.stop)

    def test_defaults(self):
        rk, sk = vr.avoidance_params({})
        self.assertEqual(rk['layout']['front'], [27, 28, 35, 36])
        self.assertEqual(len(rk['layout']['ring']), 12)
        self.assertEqual((rk['near_mm'], rk['contrast_mm'], rk['blind_mm']), (350.0, 100.0, 100.0))
        self.assertEqual(rk['agree_mm'], vr.CENTER_AGREE_MM)   # 第2小±此值才算「两格同意」
        self.assertEqual(sk, {'confirm': 3, 'stale_s': 2.0, 'enabled': True})

    def test_reflex_accepts_params(self):
        rk, sk = vr.avoidance_params({'avoidance': {'near_mm': 420, 'contrast_mm': 60,
                                                    'blind_mm': 80, 'front_zones': '26,27,34,35',
                                                    'confirm_frames': 2, 'stale_s': 1.5,
                                                    'enable': False}})
        r = vr.AvoidanceReflex(**rk)
        sup = vr.AvoidanceSupervisor(None, lambda: ([], None), reflex=r, **sk)
        self.assertEqual((r.near_mm, r.contrast_mm, r.blind_mm), (420.0, 60.0, 80.0))
        self.assertEqual(r.layout['front'], [26, 27, 34, 35])
        self.assertEqual((sup.confirm, sup.stale_s, sup.enabled), (2, 1.5, False))

    def test_env_overrides_config(self):
        with mock.patch.dict(vr.os.environ, {'DUCK_AVOID_NEAR': '250', 'DUCK_AVOID_ENABLE': '0',
                                             'DUCK_AVOID_FRONT': '18,19,26,27'}):
            rk, sk = vr.avoidance_params({'avoidance': {'near_mm': 999, 'enable': True,
                                                        'front_zones': [27, 28, 35, 36]}})
        self.assertEqual(rk['near_mm'], 250.0)
        self.assertFalse(sk['enabled'])
        self.assertEqual(rk['layout']['front'], [18, 19, 26, 27])

    def test_bad_zone_list_falls_back(self):
        rk, _ = vr.avoidance_params({'avoidance': {'front_zones': [27, 99]}})   # 越界整表作废
        self.assertEqual(rk['layout']['front'], [27, 28, 35, 36])
        rk, _ = vr.avoidance_params({'avoidance': {'front_zones': '27, 28, 35, 36'}})
        self.assertEqual(rk['layout']['front'], [27, 28, 35, 36])
        with mock.patch.dict(vr.os.environ, {'DUCK_AVOID_NEAR': 'abc'}):        # 坏数不炸，回配置/默认
            rk, _ = vr.avoidance_params({'avoidance': {'near_mm': 500}})
        self.assertEqual(rk['near_mm'], 500.0)

    def test_agree_mm_tunable(self):
        """单格毛刺阈值必须能从配置/环境变量调，真机换环境不用改代码。"""
        rk, _ = vr.avoidance_params({'avoidance': {'agree_mm': 90}})
        self.assertEqual(vr.AvoidanceReflex(**rk).agree_mm, 90.0)
        with mock.patch.dict(vr.os.environ, {'DUCK_AVOID_AGREE': '200'}):
            rk, _ = vr.avoidance_params({'avoidance': {'agree_mm': 90}})
        self.assertEqual(rk['agree_mm'], 200.0)

    def test_missing_avoidance_section(self):
        self.assertEqual(vr.avoidance_params(None)[1]['enabled'], True)
        self.assertEqual(vr.avoidance_params({})[0]['contrast_mm'], 100.0)


class AvoidanceHeartbeatLogTests(unittest.TestCase):
    """心跳行必须自带「数据流到底接上没有」的证据（真机哑巴日志的回归防线）。"""

    class Sup:
        stops = 1
        ticks = 200
        last_debug = '中心415mm(区36 第5行第5列 [394, 415, 427, 464] 一致4格) 邻域中位408mm'

    def test_line_has_age_votes_counts(self):
        d = {'action': 'clear', 'frame_age_ms': 63, 'votes': (0, 5), 'stale': False}
        line = vr.avoidance_heartbeat_line(self.Sup(), d)
        for frag in ('避障心跳', 'clear', '帧龄63ms', '票0/5', '急停1次', 'tick200', '中心415mm'):
            self.assertIn(frag, line)

    def test_stale_shows_unknown_age(self):
        """一帧没到时打「帧龄未知」，别打 0ms 让人以为数据是新的。"""
        line = vr.avoidance_heartbeat_line(self.Sup(), {'action': 'clear', 'stale': True})
        self.assertIn('帧龄未知', line)
        self.assertIn('票-', line)

    @staticmethod
    def frame():
        z = [0] * 64
        for i in (27, 28, 35, 36):
            z[i] = 900
        for i in (18, 19, 20, 21, 26, 29, 34, 37, 42, 43, 44, 45):
            z[i] = 1000
        return z

    def test_tick_count_grows_while_state_quiet(self):
        """状态不跳变时 tick/票数仍在涨——这正是靠心跳才能看出来的差别。"""
        state = {'zones': []}
        sup = vr.AvoidanceSupervisor(None, lambda: (state['zones'], None),
                                     clock=lambda: 0.0, confirm=3)
        lines = []
        for _ in range(3):
            state['zones'] = self.frame()
            d = asyncio.run(sup.tick())
            lines.append(vr.avoidance_heartbeat_line(sup, d))
        self.assertEqual(sup.ticks, 3)
        self.assertIn('票0/3', lines[-1])
        self.assertEqual(len({ln.split('tick')[1] for ln in lines}), 3)   # 每行 tick 数不同


if __name__ == '__main__':
    unittest.main()
