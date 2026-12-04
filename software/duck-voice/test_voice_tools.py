"""受控工具执行器：仲裁/守卫/卸力回读/关机维护，全部对假 robot 验证。"""
import asyncio
import copy
import unittest

from voice_tools import ToolExecutor, torque_on

# 默认母线状态：运动模式、控制阶段、扭矩确认开、已回中、策略开。
BUS = {'mode': 'motion', 'phase': 'control', 'native': {'torque_state_confirmed': True},
       'homed': True, 'policy_enabled': True}


class FakeRobot:
    """可编程假 robot：记录调用、按方法返回；relax 可配置是否真把扭矩关掉。"""
    def __init__(self, bus=None, relax_effect=True):
        self.calls = []
        self.bus = copy.deepcopy(bus or BUS)  # 深拷贝：避免嵌套 native 字典污染模块级 BUS
        self.relax_effect = relax_effect
        self.responses = {}
        self.sitting = False

    async def call(self, method, params=None):
        self.calls.append((method, params or {}))
        if method == 'robot.busStatus':
            return dict(self.bus)
        if method == 'robot.policies':
            return {'sitting': self.sitting}
        if method == 'robot.relax':
            if self.relax_effect:
                self.bus.setdefault('native', {})['torque_state_confirmed'] = False
            return {'accepted': True}
        if method == 'robot.do' and (params or {}).get('skill') == 'sit_toggle':
            self.sitting = not self.sitting
            return {'accepted': True}
        return self.responses.get(method, {'accepted': True})

    def methods(self):
        return [m for m, _ in self.calls]


def run(coro):
    return asyncio.run(coro)


class ExecutorTests(unittest.TestCase):
    def test_idle_pad_motion_executes(self):
        # 手柄连着但 idle → 语音运动优先，正常执行。
        robot = FakeRobot()
        ex = ToolExecutor(robot, pad_state=lambda: ({}, {'lx': 0, 'ly': 0}, 0.0), clock=lambda: 100.0)
        r = run(ex.execute('duck_move', {'vx': 0.1}))
        self.assertTrue(r['accepted'])
        self.assertIn('robot.move', robot.methods())

    def test_active_pad_motion_yields(self):
        # 手柄正在操作（键按住）→ 运动让位，不发 robot.move。
        robot = FakeRobot()
        ex = ToolExecutor(robot, pad_state=lambda: ({'a': True}, {}, 100.0), clock=lambda: 100.0)
        r = run(ex.execute('duck_move', {'vx': 0.1}))
        self.assertFalse(r['accepted'])
        self.assertTrue(r['yielded'])
        self.assertNotIn('robot.move', robot.methods())

    def test_mode_guard_refuses(self):
        robot = FakeRobot(bus={**BUS, 'mode': 'commissioning'})
        ex = ToolExecutor(robot)
        r = run(ex.execute('duck_move', {'vx': 0.1}))
        self.assertFalse(r['accepted'])
        self.assertNotIn('robot.move', robot.methods())

    def test_torque_guard_refuses(self):
        robot = FakeRobot(bus={**BUS, 'native': {'torque_state_confirmed': False}})
        ex = ToolExecutor(robot)
        r = run(ex.execute('duck_stop', {}))
        self.assertFalse(r['accepted'])
        self.assertNotIn('robot.stop', robot.methods())

    def test_sound_bypasses_motion_guard(self):
        # 声音非运动工具：卸力着也能叫，不做扭矩守卫。
        robot = FakeRobot(bus={**BUS, 'native': {'torque_state_confirmed': False}})
        ex = ToolExecutor(robot)
        r = run(ex.execute('duck_sound', {'tag': 'chirp'}))
        self.assertTrue(r['accepted'])
        self.assertIn('robot.sound', robot.methods())

    def test_relax_readback_confirms(self):
        robot = FakeRobot(relax_effect=True)
        ex = ToolExecutor(robot, timeout=0.3, poll=0.02)
        r = run(ex.execute('duck_relax', {}))
        self.assertTrue(r['accepted'])
        self.assertTrue(r['relaxed'])
        self.assertIn('robot.relax', robot.methods())

    def test_relax_without_readback_refused(self):
        # 发了 relax 但扭矩没真关 → 回读失败 → 拒绝（红线）。
        robot = FakeRobot(relax_effect=False)
        ex = ToolExecutor(robot, timeout=0.2, poll=0.02)
        r = run(ex.execute('duck_relax', {}))
        self.assertFalse(r['accepted'])

    def test_shutdown_maintenance_blocks(self):
        robot = FakeRobot()
        ex = ToolExecutor(robot, maintenance=lambda: '正在更新软件，请更新完成后再操作')
        r = run(ex.execute('duck_shutdown', {}))
        self.assertFalse(r['accepted'])
        self.assertNotIn('robot.shutdown', robot.methods())

    def test_shutdown_ok(self):
        robot = FakeRobot()
        ex = ToolExecutor(robot, maintenance=lambda: None)
        r = run(ex.execute('duck_shutdown', {}))
        self.assertTrue(r['accepted'])
        self.assertIn('robot.shutdown', robot.methods())

    def test_avoidance_vetoes_motion(self):
        # 避障 stop → 否决运动，不发 robot.move（最高优先）。
        robot = FakeRobot()
        ex = ToolExecutor(robot, avoidance=lambda: {'action': 'stop', 'reason': '前方障碍'})
        r = run(ex.execute('duck_move', {'vx': 0.1}))
        self.assertFalse(r['accepted'])
        self.assertTrue(r['avoided'])
        self.assertNotIn('robot.move', robot.methods())

    def test_avoidance_clear_allows_motion(self):
        robot = FakeRobot()
        ex = ToolExecutor(robot, avoidance=lambda: {'action': 'clear'})
        r = run(ex.execute('duck_move', {'vx': 0.1}))
        self.assertTrue(r['accepted'])
        self.assertIn('robot.move', robot.methods())

    def test_avoidance_priority_over_idle_pad(self):
        # 即便手柄 idle（语音本可优先），避障仍否决。
        robot = FakeRobot()
        ex = ToolExecutor(robot, pad_state=lambda: ({}, {}, None),
                          avoidance=lambda: {'action': 'stop', 'reason': '前方落差'})
        r = run(ex.execute('duck_move', {'vx': 0.1}))
        self.assertFalse(r['accepted'])
        self.assertTrue(r['avoided'])

    def test_step_direction_velocity(self):
        robot = FakeRobot()
        ex = ToolExecutor(robot)
        run(ex.execute('duck_step', {'direction': 'forward'}))
        move = [p for m, p in robot.calls if m == 'robot.move'][0]
        self.assertGreater(move['vx'], 0)
        self.assertEqual(move['vy'], 0)

    def test_sit_toggle_and_readback(self):
        robot = FakeRobot()
        ex = ToolExecutor(robot, timeout=0.3, poll=0.02)
        r = run(ex.execute('duck_sit', {}))
        self.assertTrue(r['accepted'])
        self.assertIn('robot.do', robot.methods())


if __name__ == '__main__':
    unittest.main()
