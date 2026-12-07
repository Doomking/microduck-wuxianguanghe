"""voice_runtime 真机组件单测：PGA 增益设置（防削顶）＋RobotClient 异步 RPC 接口。

不依赖真声卡/robotd：subprocess 与 socket 均打桩。半双工回声抑制在 session_once 内，
由真机集成验证（仿真台架见 test_voice_session）。
"""
import asyncio
import unittest
from unittest import mock

import voice_runtime as vr


class CaptureGainTests(unittest.TestCase):
    def test_sets_pga_to_clean_level(self):
        # 默认 0dB：调用 amixer 把 PGA Capture Volume 设 0,0，避免 duck-echo 拉高增益削顶。
        with mock.patch.object(vr.subprocess, 'run') as run:
            vr.set_capture_gain()
            args = run.call_args[0][0]
            self.assertEqual(args[:4], ['amixer', '-c', 'aic3104', 'cset'])
            self.assertIn('name=PGA Capture Volume', args)
            self.assertEqual(args[-1], '0,0')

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


if __name__ == '__main__':
    unittest.main()
