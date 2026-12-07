"""麦克风仲裁器：迟滞防抖、切换顺序、首帧决策、配置解析，全部打桩验证。"""
import unittest
from unittest import mock

import voice_arbiter as va


def make_arbiter(probe_seq):
    """用探测序列驱动 decide；记录 manage 调用与 sleep。"""
    calls = []
    sleeps = []
    it = iter(probe_seq)
    arb = va.VoiceArbiter(probe=lambda: next(it), manage=lambda a, u: calls.append((a, u)),
                          sleep=lambda s: sleeps.append(s), interval=3.0, grace=0.5)
    return arb, calls, sleeps


class DecideTests(unittest.TestCase):
    def test_first_frame_online(self):
        arb, calls, _ = make_arbiter([True])
        self.assertEqual(arb.decide(True), 'online')
        arb.apply('online')
        self.assertEqual(calls, [('stop', 'duck-echo.service'), ('start', 'duck-voice.service')])

    def test_first_frame_offline(self):
        arb, calls, _ = make_arbiter([False])
        self.assertEqual(arb.decide(False), 'offline')
        arb.apply('offline')
        self.assertEqual(calls, [('stop', 'duck-voice.service'), ('start', 'duck-echo.service')])

    def test_online_to_offline_needs_threshold(self):
        arb = va.VoiceArbiter(probe=lambda: False, manage=lambda a, u: None)
        arb.decide(True)  # 首帧在线
        self.assertIsNone(arb.decide(False))  # 1 次失败不切
        self.assertIsNone(arb.decide(False))  # 2 次不切
        self.assertEqual(arb.decide(False), 'offline')  # 第 3 次才切

    def test_offline_to_online_needs_threshold(self):
        arb = va.VoiceArbiter(probe=lambda: True, manage=lambda a, u: None)
        arb.decide(False)  # 首帧离线
        self.assertIsNone(arb.decide(True))  # 1 次成功不切
        self.assertEqual(arb.decide(True), 'online')  # 第 2 次切

    def test_single_failure_no_flap(self):
        arb = va.VoiceArbiter(probe=lambda: True, manage=lambda a, u: None)
        arb.decide(True)
        self.assertIsNone(arb.decide(False))  # 抖一下
        self.assertIsNone(arb.decide(True))   # 恢复，仍在线，不切
        self.assertEqual(arb.state, 'online')

    def test_apply_grace_between_stop_and_start(self):
        arb, calls, sleeps = make_arbiter([True])
        arb.decide(True)
        arb.apply('online')
        self.assertEqual(sleeps, [0.5])  # stop 与 start 之间有 grace 释放麦
        self.assertEqual(calls[0][0], 'stop')
        self.assertEqual(calls[1][0], 'start')


class ConfigTests(unittest.TestCase):
    def test_cloud_host_from_current_connection(self):
        cfg = {'current_id': 'a', 'connections': [
            {'id': 'b', 'base_url': 'wss://other.example.com/api-ws/v1/realtime'},
            {'id': 'a', 'base_url': 'wss://llm-x.cn-beijing.maas.aliyuncs.com/api-ws/v1/realtime'}]}
        with mock.patch('builtins.open', mock.mock_open(read_data=__import__('json').dumps(cfg))):
            self.assertEqual(va.cloud_host(), 'llm-x.cn-beijing.maas.aliyuncs.com')

    def test_cloud_host_no_config(self):
        with mock.patch('builtins.open', side_effect=OSError):
            self.assertIsNone(va.cloud_host())

    def test_reachable_no_host(self):
        self.assertFalse(va.reachable(None))

    def test_reachable_success_and_failure(self):
        with mock.patch.object(va.socket, 'create_connection') as cc:
            cc.return_value.__enter__ = lambda s: s
            cc.return_value.__exit__ = lambda s, *a: False
            self.assertTrue(va.reachable('host'))
        with mock.patch.object(va.socket, 'create_connection', side_effect=OSError):
            self.assertFalse(va.reachable('host'))


if __name__ == '__main__':
    unittest.main()
