"""低电量语音提醒：电压过滤/中位/查表/30 秒确认/冷却/滞回/断流，全用快进时钟验证。"""
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

import voice_battery as vb


def bus_of(volts, fresh=True, n=15):
    """构造 robot.busStatus：n 颗舵机都报同一个电压（fresh 可整体/逐颗指定）。"""
    if isinstance(fresh, bool):
        fresh = [fresh] * n
    return {'native': {'joints': [{'volts': volts, 'feedback_fresh': f} for f in fresh]}}


class SocTableTests(unittest.TestCase):
    def test_pack_voltage_to_percent(self):
        self.assertEqual(vb.soc_from_pack(8.40), 100.0)
        self.assertAlmostEqual(vb.soc_from_pack(7.30), 19.0, places=2)
        self.assertAlmostEqual(vb.soc_from_pack(7.20), 12.0, places=2)
        self.assertAlmostEqual(vb.soc_from_pack(7.10), 8.0, places=2)
        self.assertAlmostEqual(vb.soc_from_pack(6.00), 0.0, places=2)

    def test_bad_values(self):
        for v in (None, 'x', True, float('nan'), float('inf')):
            self.assertIsNone(vb.soc_from_pack(v))

    def test_same_table_as_studio(self):
        # 两边口径必须一致，否则语音说 12% 而 Studio 显示 30%
        studio_dir = Path(__file__).resolve().parent.parent / 'studio'
        if not (studio_dir / 'studio' / 'battery.py').exists():
            self.skipTest('studio 不在旁边')
        sys.path.insert(0, str(studio_dir))
        try:
            from studio import battery as sb
        except Exception as e:  # noqa: BLE001
            self.skipTest('studio.battery 导不进来：%s' % e)
        finally:
            sys.path.pop(0)
        self.assertEqual(vb.OCV_TABLE, sb.OCV_TABLE)
        self.assertEqual(vb.CELLS, sb.CELLS)
        for v in (8.4, 7.6, 7.3, 7.2, 7.15, 7.0):
            self.assertAlmostEqual(vb.soc_from_pack(v), sb.soc_from_pack(v), places=6)


class TrimmedTests(unittest.TestCase):
    def test_trimmed_average_15(self):
        volts = [7.2] * 15
        volts[0] = 9.4   # 3 个高
        volts[1] = 9.3
        volts[2] = 9.2
        volts[12] = 3.1  # 3 个低
        volts[13] = 3.2
        volts[14] = 3.3
        v, n = vb.trimmed(volts)
        self.assertEqual(n, 15)
        self.assertAlmostEqual(v, 7.2, places=6)

    def test_filters_out_of_range_and_absent(self):
        volts = [7.2] * 10 + [None, 2.9, 9.6, 'x', True]
        v, n = vb.trimmed(volts)
        self.assertEqual(n, 10)
        self.assertAlmostEqual(v, 7.2, places=6)

    def test_fresh_required(self):
        fresh = [True] * 5 + [False] * 10
        v, n = vb.trimmed([7.2] * 15, fresh)
        self.assertEqual(n, 5)
        self.assertAlmostEqual(v, 7.2, places=6)
        v, n = vb.trimmed([7.2] * 15, [False] * 15)
        self.assertIsNone(v)
        self.assertEqual(n, 0)

    def test_fresh_string_true_is_not_fresh(self):
        bus = {'native': {'joints': [{'volts': 7.2, 'feedback_fresh': 'true'}] * 15}}
        volts, fresh = vb.robotd_volts(bus)
        self.assertFalse(any(fresh))
        v, n = vb.trimmed(volts, fresh)
        self.assertIsNone(v)

    def test_small_counts_use_median(self):
        # 5–8 颗取中位（不被单个异常值拉偏）
        v, n = vb.trimmed([7.2, 7.2, 7.2, 7.2, 9.4])
        self.assertEqual(n, 5)
        self.assertAlmostEqual(v, 7.2, places=6)
        v, n = vb.trimmed([7.2, 7.2, 7.2, 7.2])
        self.assertIsNone(v)
        self.assertEqual(n, 4)


class RobotdBusTests(unittest.TestCase):
    def test_reads_joints(self):
        volts, fresh = vb.robotd_volts(bus_of(7.2))
        self.assertEqual(len(volts), 15)
        self.assertTrue(all(f is True for f in fresh))
        self.assertEqual(volts[0], 7.2)

    def test_malformed_bus_is_none(self):
        for bus in (None, {}, {'native': None}, {'native': {}}, {'native': {'joints': []}},
                    {'native': {'joints': 'x'}}, 'nonsense'):
            self.assertEqual(vb.robotd_volts(bus), (None, None), repr(bus))


class BenchPresetTests(unittest.TestCase):
    def write(self, data):
        f = tempfile.NamedTemporaryFile('w', suffix='.json', delete=False, encoding='utf-8')
        json.dump(data, f)
        f.close()
        self.addCleanup(os.unlink, f.name)
        return f.name

    def test_bench_true(self):
        self.assertTrue(vb.preset_is_bench(self.write({'preset': 'bench'})))

    def test_battery_preset_false(self):
        self.assertFalse(vb.preset_is_bench(self.write({'preset': '2s'})))

    def test_missing_or_bad_file_false(self):
        self.assertFalse(vb.preset_is_bench('/nonexistent/battery-settings.json'))
        self.assertFalse(vb.preset_is_bench(self.write(['not', 'a', 'dict'])))


class WatcherTests(unittest.TestCase):
    def make(self, **kw):
        return vb.BatteryWatcher(**kw)

    def run_for(self, w, volts, start, end, step=1.0):
        """从 start 到 end 每秒喂同一电压，返回期间出现的提醒事件（没有 → None）。"""
        out = None
        t = start
        while t <= end + 1e-9:
            ev = w.tick(t, bus_of(volts))
            if ev and out is None:
                out = ev
            t += step
        return out

    def test_healthy_battery_is_quiet(self):
        w = self.make()
        self.assertIsNone(self.run_for(w, 7.40, 0, 120))
        self.assertEqual(w.state, 'ok')

    def test_low_alert_after_30s_hold(self):
        w = self.make()
        self.assertIsNone(self.run_for(w, 7.20, 0, 28))   # 12%：未满 30 秒不报
        ev = w.tick(30, bus_of(7.20))
        self.assertIsNotNone(ev)
        self.assertEqual(ev['level'], 'low')
        self.assertEqual(ev['phrase'], vb.PHRASE_LOW)
        self.assertEqual(ev['volts'], 7.2)
        self.assertEqual(ev['pct'], 12.0)

    def test_critical_at_startup_reports_only_critical(self):
        w = self.make()
        ev = self.run_for(w, 7.10, 0, 31)   # 8%
        self.assertEqual(ev['level'], 'critical')
        self.assertEqual(ev['phrase'], vb.PHRASE_CRITICAL)
        self.assertEqual(list(w._last_alert), ['critical'])

    def test_same_level_cooldown_5min(self):
        w = self.make()
        first = self.run_for(w, 7.20, 0, 30)
        self.assertIsNotNone(first)
        self.assertIsNone(self.run_for(w, 7.20, 31, 329))   # 5 分钟内不重复
        again = w.tick(330, bus_of(7.20))
        self.assertIsNotNone(again)
        self.assertEqual(again['level'], 'low')

    def test_critical_not_blocked_by_low_cooldown(self):
        w = self.make()
        self.assertIsNotNone(self.run_for(w, 7.20, 0, 30))   # 先报普通
        self.assertEqual(w.state, 'low')
        ev = self.run_for(w, 7.10, 31, 80)                   # 掉到 8%：普通冷却中也要升级报严重
        self.assertIsNotNone(ev)
        self.assertEqual(ev['level'], 'critical')
        self.assertEqual(w.state, 'critical')

    def test_recovery_needs_hysteresis_and_hold(self):
        w = self.make()
        self.run_for(w, 7.10, 0, 40)                         # 8%：严重已确认
        self.assertEqual(w.state, 'critical')
        # 7.17 → 10.8%：没过 13% 恢复线，仍是 critical
        self.run_for(w, 7.17, 41, 100)
        self.assertEqual(w.state, 'critical')
        # 7.26 → 16.2%：高于 13% 但不到 18% → 只降级为 low
        self.run_for(w, 7.26, 101, 160)
        self.assertEqual(w.state, 'low')
        # 7.30 → 19%：过了 18% 恢复线 → 30 秒后回到 ok
        self.run_for(w, 7.30, 161, 220)
        self.assertEqual(w.state, 'ok')

    def test_gap_resets_and_restarts_hold(self):
        w = self.make()                                  # 默认 GAP_S = 2 × POLL_S = 600 秒
        self.assertIsNone(w.tick(0, bus_of(7.10)))       # 候选开始，还差 30 秒确认
        self.assertEqual(w.pending, 'critical')
        self.assertIsNone(w.tick(30, None))              # 断一拍（30 秒）不算断流：候选还在
        self.assertEqual(w.pending, 'critical')
        self.assertIsNone(w.tick(610, None))             # 断流 610 秒 > 600 → 清空重来
        self.assertEqual(w.state, 'ok')
        self.assertIsNone(w.pending)
        self.assertIsNone(w.tick(700, bus_of(7.10)))     # 回来重新计 30 秒
        self.assertEqual(w.state, 'ok')
        ev = w.tick(730, bus_of(7.10))
        self.assertIsNotNone(ev)
        self.assertEqual(ev['level'], 'critical')

    def test_bad_data_is_quiet_and_counts_as_gap(self):
        w = self.make()
        self.run_for(w, 7.10, 0, 20)
        for t in range(21, 40):
            self.assertIsNone(w.tick(t, bus_of(7.10, fresh=False)))
        self.assertEqual(w.state, 'ok')

    def test_reset_keeps_cooldown_by_default(self):
        w = self.make()
        self.assertIsNotNone(self.run_for(w, 7.20, 0, 30))
        w.reset()
        self.assertIsNone(self.run_for(w, 7.20, 40, 90))   # 冷却还在
        w.reset(keep_cooldown=False)
        self.assertIsNotNone(self.run_for(w, 7.20, 100, 140))

    def test_last_readings_recorded(self):
        w = self.make()
        w.tick(0, bus_of(7.20))
        self.assertAlmostEqual(w.last_volts, 7.2, places=3)
        self.assertAlmostEqual(w.last_pct, 12.0, places=3)

    def test_none_bus_never_crashes(self):
        w = self.make()
        self.assertIsNone(w.tick(0, None))
        self.assertIsNone(w.tick(100, None))
        self.assertEqual(w.state, 'ok')


class SlowCadenceTests(unittest.TestCase):
    """稳态 5 分钟一拍（别 1 Hz 读总线）：疑似低电量才 30 秒复查、30 秒确认。"""

    def test_steady_state_wait_is_5min_and_quiet(self):
        w = vb.BatteryWatcher()
        self.assertEqual(vb.POLL_S, 300.0)
        self.assertEqual(vb.CONFIRM_S, 30.0)
        self.assertEqual(w.next_wait_s(), vb.POLL_S)
        for t in (0, 300, 600, 900):
            self.assertIsNone(w.tick(t, bus_of(7.40)))   # 55%：安静
            self.assertEqual(w.next_wait_s(), vb.POLL_S)

    def test_low_sample_triggers_30s_recheck_then_confirms(self):
        w = vb.BatteryWatcher()
        self.assertIsNone(w.tick(0, bus_of(7.40)))
        self.assertIsNone(w.tick(1200, bus_of(7.20)))    # 12%：只是候选，不立刻报
        self.assertEqual(w.pending, 'low')
        self.assertEqual(w.next_wait_s(), vb.CONFIRM_S)
        ev = w.tick(1230, bus_of(7.20))                  # 30 秒后还低 → 确认并播报
        self.assertIsNotNone(ev)
        self.assertEqual(ev['level'], 'low')
        self.assertEqual(ev['phrase'], vb.PHRASE_LOW)
        self.assertEqual(w.state, 'low')
        self.assertEqual(w.next_wait_s(), vb.POLL_S)     # 确认完回到 5 分钟一拍
        ev2 = w.tick(1530, bus_of(7.20))                 # 下一拍（5 分钟后）冷却也到了 → 再提醒
        self.assertIsNotNone(ev2)
        self.assertEqual(ev2['level'], 'low')

    def test_transient_sag_between_polls_does_not_alert(self):
        w = vb.BatteryWatcher()
        self.assertIsNone(w.tick(0, bus_of(7.40)))
        self.assertIsNone(w.tick(300, bus_of(7.20)))     # 走路这拍压降到 12%
        self.assertEqual(w.pending, 'low')
        self.assertIsNone(w.tick(330, bus_of(7.80)))     # 30 秒后回到 55% → 不算数
        self.assertIsNone(w.pending)
        self.assertEqual(w.state, 'ok')
        self.assertEqual(w.next_wait_s(), vb.POLL_S)

    def test_critical_escalates_after_30s_recheck(self):
        w = vb.BatteryWatcher()
        self.assertIsNone(w.tick(0, bus_of(7.20)))
        self.assertIsNotNone(w.tick(30, bus_of(7.20)))   # low 确认
        self.assertEqual(w.state, 'low')
        self.assertIsNone(w.tick(200, bus_of(7.10)))     # 8%：候选严重；普通还在冷却里
        self.assertEqual(w.pending, 'critical')
        self.assertEqual(w.next_wait_s(), vb.CONFIRM_S)
        ev = w.tick(230, bus_of(7.10))                   # 30 秒后仍 8% → 升级报严重
        self.assertIsNotNone(ev)
        self.assertEqual(ev['level'], 'critical')
        self.assertEqual(w.state, 'critical')


if __name__ == '__main__':
    unittest.main()
