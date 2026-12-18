"""喇叭音量控制：0–100 映射、持久化、静音/恢复、硬件与文件失败回滚、不碰麦克风。"""
import json
import tempfile
import unittest
from pathlib import Path

from voice_volume import (DEFAULT_LEVEL, HARD_MAX_LINE_DAC, HARD_MAX_LINE_GAIN, PCM_VOLUME_MAX,
                          PLAYBACK_CONTROLS, VolumeController, VolumeError, mapping)


class FakeRunner:
    """记录 amixer 命令；可指定某条控件失败或返回非 0。"""
    def __init__(self, fail_name=None, code=0):
        self.calls = []
        self.fail_name = fail_name
        self.code = code

    def __call__(self, cmd, **kwargs):
        self.calls.append(list(cmd))
        if self.fail_name and any(self.fail_name in part for part in cmd):
            if self.code:
                return self.code
            raise OSError('boom')
        return 0


def levels(calls):
    """取出每次 cset 的值（'90,90' → 90）。"""
    return [int(c[-1].split(',')[0]) for c in calls]


class MappingTests(unittest.TestCase):
    def test_mapping_scales_line_dac_and_line_gain(self):
        # 100 = 硬件上限（Line DAC 118 = 0 dB，末级 9 = +9 dB），0 = 全关。
        self.assertEqual(mapping(100), (HARD_MAX_LINE_DAC, HARD_MAX_LINE_GAIN))
        self.assertEqual(mapping(0), (0, 0))
        self.assertEqual(mapping(50), (59, 4))

    def test_mapping_clamps_out_of_range(self):
        self.assertEqual(mapping(-10), (0, 0))
        self.assertEqual(mapping(999), (HARD_MAX_LINE_DAC, HARD_MAX_LINE_GAIN))


class VolumeStateTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / 'volume.json'
        self.runner = FakeRunner()

    def tearDown(self):
        self.tmp.cleanup()

    def ctl(self, **kw):
        return VolumeController(state_path=str(self.path), runner=kw.pop('runner', self.runner), **kw)

    def test_missing_file_loads_default_without_creating_file(self):
        c = self.ctl()
        self.assertEqual(c.load(), {'version': 1, 'level': DEFAULT_LEVEL, 'muted': False,
                                    'before_mute': DEFAULT_LEVEL})
        self.assertFalse(self.path.exists())
        self.assertEqual(self.runner.calls, [])

    def test_set_persists_and_writes_only_the_speaker_path_controls(self):
        c = self.ctl()
        r = c.execute('set', 50)
        self.assertTrue(r['accepted'])
        self.assertEqual((r['level'], r['muted'], r['effective_level']), (50, False, 50))
        self.assertEqual(r['line_dac'], 59)
        self.assertEqual(r['line_gain'], 4)
        saved = json.loads(self.path.read_text())
        self.assertEqual(saved, {'version': 1, 'level': 50, 'muted': False, 'before_mute': 50})
        names = [cmd[4].split('=', 1)[1] for cmd in self.runner.calls]
        self.assertEqual(names, list(PLAYBACK_CONTROLS))
        self.assertEqual(levels(self.runner.calls), [PCM_VOLUME_MAX, 59, 4])
        # 真机声学实测：喇叭只在 Line 链路上，HP/HPCOM 那组不写（写了也不出声）。
        self.assertFalse(any('HP' in name for name in names))
        # 红线：麦克风采集增益（PGA Capture Volume）绝不能被音量操作碰到。
        self.assertFalse(any('Capture' in part for cmd in self.runner.calls for part in cmd))

    def test_restart_loads_and_applies_persisted_level(self):
        self.ctl().execute('set', 30)
        runner = FakeRunner()
        c2 = self.ctl(runner=runner)
        state = c2.prepare()  # 启动入口：读文件＋应用到硬件
        self.assertEqual(state['level'], 30)
        self.assertEqual(levels(runner.calls), [PCM_VOLUME_MAX, 35, 3])

    def test_mute_silences_output_and_unmute_restores(self):
        c = self.ctl()
        c.execute('set', 60)
        self.runner.calls.clear()
        r = c.mute()
        self.assertTrue(r['accepted'])
        self.assertTrue(r['muted'])
        self.assertEqual(r['effective_level'], 0)
        self.assertEqual(levels(self.runner.calls), [PCM_VOLUME_MAX, 0, 0])
        self.assertEqual(json.loads(self.path.read_text())['muted'], True)
        self.runner.calls.clear()
        r = c.unmute()
        self.assertTrue(r['accepted'])
        self.assertFalse(r['muted'])
        self.assertEqual(r['level'], 60)
        self.assertEqual(levels(self.runner.calls), [PCM_VOLUME_MAX, 71, 5])

    def test_up_down_step_and_clamp(self):
        c = self.ctl()
        c.execute('set', 95)
        self.assertEqual(c.execute('up')['level'], 100)
        self.assertEqual(c.execute('up')['level'], 100)
        c.execute('set', 5)
        self.assertEqual(c.execute('down')['level'], 0)
        self.assertEqual(c.execute('down')['level'], 0)

    def test_set_unmutes(self):
        c = self.ctl()
        c.mute()
        r = c.execute('set', 40)
        self.assertFalse(r['muted'])
        self.assertEqual(r['effective_level'], 40)

    def test_rejects_bad_level_without_touching_hardware(self):
        c = self.ctl()
        for bad in (-1, 101, '50', None, True, float('nan'), float('inf')):
            r = c.execute('set', bad)
            self.assertFalse(r['accepted'], bad)
        self.assertEqual(self.runner.calls, [])
        self.assertFalse(self.path.exists())

    def test_rejects_unknown_action(self):
        self.assertFalse(self.ctl().execute('louder')['accepted'])

    def test_corrupt_state_falls_back_without_overwriting(self):
        self.path.write_text('{bad json')
        c = self.ctl()
        self.assertEqual(c.load()['level'], DEFAULT_LEVEL)
        self.assertEqual(self.path.read_text(), '{bad json')  # 原文件不覆盖
        self.assertIsNotNone(c.load_error)

    def test_out_of_range_state_file_is_ignored(self):
        self.path.write_text(json.dumps({'version': 1, 'level': 999, 'muted': False, 'before_mute': 100}))
        self.assertEqual(self.ctl().load()['level'], DEFAULT_LEVEL)

    def test_hardware_failure_keeps_previous_state_and_file(self):
        c = self.ctl()
        c.execute('set', 50)
        before = self.path.read_text()
        c._runner = FakeRunner(fail_name='Line Playback Volume', code=1)
        r = c.execute('set', 20)
        self.assertFalse(r['accepted'])
        self.assertIn('Line Playback Volume', r['reason'])
        self.assertEqual(c.state()['level'], 50)
        self.assertEqual(self.path.read_text(), before)

    def test_persist_failure_rolls_back_hardware(self):
        c = self.ctl()
        c.execute('set', 50)
        # 状态文件写不进去（路径被目录占住）：硬件回滚到旧电平，内存/旧文件保持旧值。
        blocked = Path(self.tmp.name) / 'blocked.json'
        blocked.mkdir()
        c.state_path = str(blocked)
        self.runner.calls.clear()
        r = c.execute('set', 20)
        self.assertFalse(r['accepted'])
        self.assertEqual(c.state()['level'], 50)
        self.assertEqual(levels(self.runner.calls),
                         [PCM_VOLUME_MAX, 24, 2, PCM_VOLUME_MAX, 59, 4])  # 新值→回滚旧值

    def test_prepare_raises_on_hardware_failure(self):
        self.path.write_text(json.dumps({'version': 1, 'level': 40, 'muted': False, 'before_mute': 40}))
        c = self.ctl(runner=FakeRunner(fail_name='Line DAC Playback Volume', code=2))
        with self.assertRaises(VolumeError):
            c.prepare()


if __name__ == '__main__':
    unittest.main()
