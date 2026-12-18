"""受控工具执行器：仲裁/守卫/卸力回读/关机维护＋上电全链路运动准备，全部对假 robot 验证。"""
import asyncio
import copy
import unittest

from voice_tools import (MOUTH_OPEN, SOUND_MUTE_GRACE_S, SOUND_PLAYBACK_S, SOUNDS,
                         ToolExecutor, tool_schemas, torque_on)

# 默认母线：运动模式、控制阶段、扭矩确认开、已回中、策略开（站立就绪态）。
BUS = {'mode': 'motion', 'phase': 'control', 'native': {'torque_state_confirmed': True},
       'homed': True, 'policy_enabled': True}
# 上电卸力态：扭矩关、未回中、策略关（ limp）。
LIMP_BUS = {'mode': 'motion', 'phase': 'control', 'native': {'torque_state_confirmed': False},
            'homed': False, 'policy_enabled': False}


async def nosleep(_):
    """测试用即时 sleep：避免速度脉冲/等待循环拖慢测试。"""
    pass


class FakeRobot:
    """可编程假 robot：记录调用、按方法返回；模拟 init/enable/setMode/sit_toggle 的状态转移。"""
    def __init__(self, bus=None, relax_effect=True, sitting=False, mode='walk', homed=True):
        self.calls = []
        self.bus = copy.deepcopy(bus or BUS)
        self.relax_effect = relax_effect
        self.responses = {}
        self.sitting = sitting
        self.mode = mode
        self.homed = homed
        self.slots = [{'slot': 'sitstand', 'path': 'sitstand.onnx'}]

    async def call(self, method, params=None):
        self.calls.append((method, params or {}))
        if method == 'robot.busStatus':
            return dict(self.bus)
        if method == 'robot.policies':
            return {'sitting': self.sitting, 'mode': self.mode, 'homed': self.homed, 'slots': self.slots}
        if method == 'robot.relax':
            if self.relax_effect:
                self.bus.setdefault('native', {})['torque_state_confirmed'] = False
                self.bus['policy_enabled'] = False
            return {'accepted': True}
        if method == 'robot.init':
            # 卸力→形成站姿：上劲＋回中（策略仍未启）。
            self.bus.setdefault('native', {})['torque_state_confirmed'] = True
            self.bus['homed'] = True
            self.homed = True
            return {'accepted': True}
        if method == 'robot.enable':
            self.bus['policy_enabled'] = bool((params or {}).get('on', True))
            return {'accepted': True}
        if method == 'robot.setMode':
            self.mode = (params or {}).get('mode', self.mode)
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
        robot = FakeRobot()
        ex = ToolExecutor(robot, pad_state=lambda: ({}, {'lx': 0, 'ly': 0}, 0.0), clock=lambda: 100.0, sleep=nosleep)
        r = run(ex.execute('duck_move', {'vx': 0.1}))
        self.assertTrue(r['accepted'])
        self.assertIn('robot.move', robot.methods())

    def test_active_pad_motion_yields(self):
        robot = FakeRobot()
        ex = ToolExecutor(robot, pad_state=lambda: ({'a': True}, {}, 100.0), clock=lambda: 100.0, sleep=nosleep)
        r = run(ex.execute('duck_move', {'vx': 0.1}))
        self.assertFalse(r['accepted'])
        self.assertTrue(r['yielded'])
        self.assertNotIn('robot.move', robot.methods())

    def test_mode_guard_refuses(self):
        robot = FakeRobot(bus={**BUS, 'mode': 'commissioning'})
        ex = ToolExecutor(robot, sleep=nosleep)
        r = run(ex.execute('duck_move', {'vx': 0.1}))
        self.assertFalse(r['accepted'])
        self.assertNotIn('robot.move', robot.methods())

    def test_torque_guard_refuses_stop(self):
        robot = FakeRobot(bus={**BUS, 'native': {'torque_state_confirmed': False}})
        ex = ToolExecutor(robot, sleep=nosleep)
        r = run(ex.execute('duck_stop', {}))
        self.assertFalse(r['accepted'])
        self.assertNotIn('robot.stop', robot.methods())

    def test_sound_bypasses_motion_guard(self):
        robot = FakeRobot(bus={**BUS, 'native': {'torque_state_confirmed': False}})
        ex = ToolExecutor(robot, sleep=nosleep)
        r = run(ex.execute('duck_sound', {'tag': 'chirp'}))
        self.assertTrue(r['accepted'])
        self.assertIn('robot.sound', robot.methods())

    def test_relax_readback_confirms(self):
        robot = FakeRobot(relax_effect=True)
        ex = ToolExecutor(robot, timeout=0.3, poll=0.02, sleep=nosleep)
        r = run(ex.execute('duck_relax', {}))
        self.assertTrue(r['accepted'])
        self.assertTrue(r['relaxed'])
        self.assertIn('robot.relax', robot.methods())

    def test_relax_without_readback_refused(self):
        robot = FakeRobot(relax_effect=False)
        ex = ToolExecutor(robot, timeout=0.2, poll=0.02, sleep=nosleep)
        r = run(ex.execute('duck_relax', {}))
        self.assertFalse(r['accepted'])

    def test_shutdown_maintenance_blocks(self):
        robot = FakeRobot()
        ex = ToolExecutor(robot, maintenance=lambda: '正在更新软件，请更新完成后再操作', sleep=nosleep)
        r = run(ex.execute('duck_shutdown', {}))
        self.assertFalse(r['accepted'])
        self.assertNotIn('robot.shutdown', robot.methods())

    def test_shutdown_ok(self):
        robot = FakeRobot()
        ex = ToolExecutor(robot, maintenance=lambda: None, sleep=nosleep)
        r = run(ex.execute('duck_shutdown', {}))
        self.assertTrue(r['accepted'])
        self.assertIn('robot.shutdown', robot.methods())

    def test_avoidance_vetoes_motion(self):
        robot = FakeRobot()
        ex = ToolExecutor(robot, avoidance=lambda: {'action': 'stop', 'reason': '前方障碍'}, sleep=nosleep)
        r = run(ex.execute('duck_move', {'vx': 0.1}))
        self.assertFalse(r['accepted'])
        self.assertTrue(r['avoided'])
        self.assertNotIn('robot.move', robot.methods())

    def test_avoidance_clear_allows_motion(self):
        robot = FakeRobot()
        ex = ToolExecutor(robot, avoidance=lambda: {'action': 'clear'}, sleep=nosleep)
        r = run(ex.execute('duck_move', {'vx': 0.1}))
        self.assertTrue(r['accepted'])
        self.assertIn('robot.move', robot.methods())

    def test_avoidance_does_not_veto_escape_moves(self):
        """怼墙时的脱困动作不能被前向 ToF 拦：后退、原地转（无前方传感器的信息量）。"""
        blocked = lambda: {'action': 'stop', 'reason': '前方障碍'}
        for name, args in (('duck_move', {'vx': -0.1}),
                           ('duck_step', {'direction': 'backward'}),
                           ('duck_spin', {'direction': 'left'})):
            robot = FakeRobot()
            ex = ToolExecutor(robot, avoidance=blocked, sleep=nosleep)
            r = run(ex.execute(name, args))
            self.assertTrue(r.get('accepted'), '%s %s 被前向避障误拦: %s' % (name, args, r))
            # 脉冲结束时的那发 robot.stop 是正常收尾，不是避障打断；这里只要求没被否决。
            self.assertFalse(r.get('avoided'))

    def test_avoidance_still_vetoes_forward_and_strafe(self):
        blocked = lambda: {'action': 'stop', 'reason': '前方障碍'}
        for name, args in (('duck_move', {'vx': 0.1}),
                           ('duck_move', {'vy': 0.1}),
                           ('duck_step', {'direction': 'forward'}),
                           ('duck_step', {'direction': 'left'}),
                           ('duck_start_walk', {})):
            robot = FakeRobot()
            ex = ToolExecutor(robot, avoidance=blocked, sleep=nosleep)
            r = run(ex.execute(name, args))
            self.assertFalse(r.get('accepted'), '%s 应当被否决' % name)
            self.assertTrue(r.get('avoided'))
            self.assertNotIn('robot.move', robot.methods())

    def test_avoidance_not_polled_during_backing_up(self):
        """后退的脉冲循环里也不该去问前向避障（否则中途照样会被打断）。"""
        asks = [0]

        def blocked():
            asks[0] += 1
            return {'action': 'stop', 'reason': '前方障碍'}

        robot = FakeRobot()
        ex = ToolExecutor(robot, avoidance=blocked, sleep=nosleep)
        r = run(ex.execute('duck_move', {'vx': -0.1, 'seconds': 3.0}))
        self.assertTrue(r.get('accepted'), r)
        self.assertEqual(asks[0], 0)
        self.assertIn('robot.move', robot.methods())

    def test_avoidance_priority_over_idle_pad(self):
        robot = FakeRobot()
        ex = ToolExecutor(robot, pad_state=lambda: ({}, {}, None),
                          avoidance=lambda: {'action': 'stop', 'reason': '前方落差'}, sleep=nosleep)
        r = run(ex.execute('duck_move', {'vx': 0.1}))
        self.assertFalse(r['accepted'])
        self.assertTrue(r['avoided'])

    def test_turn_vyaw_zeroes_forward_component(self):
        # 模型「向右转」误给 vx=0.15+vyaw=-0.6 → 纯转向：vx 清 0。
        robot = FakeRobot()
        ex = ToolExecutor(robot, sleep=nosleep)
        run(ex.execute('duck_move', {'vx': 0.15, 'vyaw': -0.6, 'seconds': 0.2}))
        move = [p for m, p in robot.calls if m == 'robot.move'][-1]
        self.assertEqual(move['vx'], 0)
        self.assertEqual(move['vyaw'], -0.6)

    def test_step_direction_velocity(self):
        robot = FakeRobot()
        ex = ToolExecutor(robot, sleep=nosleep)
        run(ex.execute('duck_step', {'direction': 'forward'}))
        move = [p for m, p in robot.calls if m == 'robot.move'][0]
        self.assertGreater(move['vx'], 0)
        self.assertEqual(move['vy'], 0)

    def test_sit_toggle_and_readback(self):
        robot = FakeRobot()
        ex = ToolExecutor(robot, timeout=0.3, poll=0.02, sleep=nosleep)
        r = run(ex.execute('duck_sit', {}))
        self.assertTrue(r['accepted'])
        self.assertIn('robot.do', robot.methods())



class NotifyingRobot(FakeRobot):
    """带 notify（无回包通知）的假 robot，模拟真机 RobotClient。"""
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.notified = []

    async def notify(self, method, params=None):
        self.notified.append((method, params or {}))


class FakeVolume:
    def __init__(self, result=None, error=None):
        self.calls = []
        self.result = result or {'accepted': True, 'level': 50}
        self.error = error

    def execute(self, action, level=None):
        self.calls.append((action, level))
        if self.error:
            raise self.error
        return dict(self.result)


class SoundAndVolumeTests(unittest.TestCase):
    def test_sound_plays_once_and_mouth_moves_then_closes(self):
        robot = NotifyingRobot()
        ex = ToolExecutor(robot, sleep=nosleep)

        async def go():
            r = await ex.execute('duck_sound', {'tag': 'chirp'})
            await asyncio.gather(*list(ex._tasks))  # 等后台嘴巴任务跑完
            return r

        r = run(go())
        self.assertTrue(r['accepted'])
        self.assertEqual(r['tag'], 'chirp')
        self.assertAlmostEqual(r['mute_s'], SOUND_PLAYBACK_S['chirp'] + SOUND_MUTE_GRACE_S)
        self.assertEqual(robot.methods().count('robot.sound'), 1)
        # 嘴巴走通知（不回包），不污染需要回话的 RPC 调用。
        self.assertNotIn('robot.mouth', robot.methods())
        opens = [p['open'] for m, p in robot.notified if m == 'robot.mouth']
        self.assertTrue(any(v > 0 for v in opens))
        self.assertEqual(opens[-1], 0)  # 结束一定合嘴
        self.assertEqual(opens[0], MOUTH_OPEN['chirp'])

    def test_mouth_falls_back_to_call_without_notify(self):
        robot = FakeRobot()
        ex = ToolExecutor(robot, sleep=nosleep)

        async def go():
            r = await ex.execute('duck_sound', {'tag': 'alarm'})
            await asyncio.gather(*list(ex._tasks))
            return r

        r = run(go())
        self.assertTrue(r['accepted'])
        mouth = [p for m, p in robot.calls if m == 'robot.mouth']
        self.assertTrue(mouth)
        self.assertTrue(any(p.get('open', 0) > 0 for p in mouth))
        self.assertEqual(mouth[-1], {'open': 0})

    def test_sound_rejects_wheee_and_unknown(self):
        robot = FakeRobot()
        ex = ToolExecutor(robot, sleep=nosleep)
        for tag in ('wheee', 'nope', None, ''):
            r = run(ex.execute('duck_sound', {'tag': tag}))
            self.assertFalse(r['accepted'], tag)
        self.assertNotIn('robot.sound', robot.methods())
        self.assertEqual(ex._tasks, set())

    def test_sound_failure_does_not_move_mouth(self):
        robot = FakeRobot()
        robot.responses['robot.sound'] = {'accepted': False, 'reason': '声卡忙'}
        ex = ToolExecutor(robot, sleep=nosleep)
        r = run(ex.execute('duck_sound', {'tag': 'chirp'}))
        self.assertFalse(r['accepted'])
        self.assertEqual(ex._tasks, set())
        self.assertNotIn('robot.mouth', robot.methods())

    def test_new_sound_replaces_old_mouth_loop_and_closes(self):
        robot = NotifyingRobot()
        ex = ToolExecutor(robot, sleep=nosleep)

        async def go():
            await ex.execute('duck_sound', {'tag': 'alarm'})
            first = list(ex._tasks)
            await ex.execute('duck_sound', {'tag': 'chirp'})
            self.assertTrue(all(t.done() for t in first))  # 旧任务已停并合嘴
            await asyncio.gather(*list(ex._tasks))

        run(go())
        self.assertEqual(robot.methods().count('robot.sound'), 2)
        opens = [p['open'] for m, p in robot.notified if m == 'robot.mouth']
        self.assertEqual(opens[-1], 0)

    def test_volume_executes_and_bypasses_motion_guard(self):
        robot = FakeRobot(bus=LIMP_BUS)
        vol = FakeVolume({'accepted': True, 'action': 'set', 'level': 35})
        ex = ToolExecutor(robot, sleep=nosleep, volume=vol)
        r = run(ex.execute('duck_volume', {'action': 'set', 'level': 35}))
        self.assertTrue(r['accepted'])
        self.assertEqual(vol.calls, [('set', 35)])
        self.assertNotIn('robot.move', robot.methods())

    def test_volume_unconnected_or_error_reports_reason(self):
        ex = ToolExecutor(FakeRobot(), sleep=nosleep)
        r = run(ex.execute('duck_volume', {'action': 'up'}))
        self.assertFalse(r['accepted'])
        self.assertIn('未接入', r['reason'])
        ex2 = ToolExecutor(FakeRobot(), sleep=nosleep, volume=FakeVolume(error=RuntimeError('amixer down')))
        r2 = run(ex2.execute('duck_volume', {'action': 'mute'}))
        self.assertFalse(r2['accepted'])
        self.assertIn('amixer down', r2['reason'])


class BootSequenceTests(unittest.TestCase):
    """上电全链路：卸力态语音「站起来」→ init 站起 → 启策略；再「前进」自动准备后走。"""

    def test_stand_from_limp_initializes_and_enables_policy(self):
        robot = FakeRobot(bus=LIMP_BUS, homed=False)
        ex = ToolExecutor(robot, sleep=nosleep)
        r = run(ex.execute('duck_stand', {}))
        self.assertTrue(r['accepted'], r)
        self.assertIn('robot.init', robot.methods())        # 卸力→形成站姿
        self.assertIn('robot.enable', robot.methods())      # 站起后启策略
        self.assertTrue(robot.bus['policy_enabled'])

    def test_move_from_limp_auto_prepares_then_walks(self):
        # 上电卸力态直接说「前进」：自动站起→切 walk→启策略→move→stop。
        robot = FakeRobot(bus=LIMP_BUS, homed=False)
        ex = ToolExecutor(robot, sleep=nosleep)
        r = run(ex.execute('duck_move', {'vx': 0.1, 'seconds': 0.3}))
        self.assertTrue(r['accepted'], r)
        ms = robot.methods()
        self.assertIn('robot.init', ms)
        self.assertIn('robot.enable', ms)
        self.assertIn('robot.move', ms)
        self.assertEqual(ms[-1], 'robot.stop')              # 脉冲结束自动停

    def test_start_walk_enables_policy(self):
        robot = FakeRobot(bus=LIMP_BUS, homed=False)
        ex = ToolExecutor(robot, sleep=nosleep)
        r = run(ex.execute('duck_start_walk', {}))
        self.assertTrue(r['accepted'], r)
        self.assertTrue(r.get('walking'))
        self.assertIn('robot.enable', robot.methods())
        self.assertNotIn('robot.move', robot.methods())     # 开始走不发速度

    def test_move_switches_to_walk_mode(self):
        # 当前是 roller 模式 → 准备阶段切回 walk 再走。
        robot = FakeRobot(mode='roller')
        ex = ToolExecutor(robot, sleep=nosleep)
        r = run(ex.execute('duck_move', {'vx': 0.1, 'seconds': 0.2}))
        self.assertTrue(r['accepted'], r)
        setmode = [p for m, p in robot.calls if m == 'robot.setMode']
        self.assertEqual(setmode, [{'mode': 'walk'}])
        self.assertEqual(robot.mode, 'walk')

    def test_move_when_sitting_stands_first(self):
        robot = FakeRobot(sitting=True)
        ex = ToolExecutor(robot, sleep=nosleep)
        r = run(ex.execute('duck_move', {'vx': 0.1, 'seconds': 0.2}))
        self.assertTrue(r['accepted'], r)
        self.assertIn('robot.do', robot.methods())          # sit_toggle 站起
        self.assertFalse(robot.sitting)
        self.assertIn('robot.move', robot.methods())

    def test_stand_already_standing_no_init(self):
        robot = FakeRobot()  # 已站立就绪
        ex = ToolExecutor(robot, sleep=nosleep)
        r = run(ex.execute('duck_stand', {}))
        self.assertTrue(r['accepted'])
        self.assertFalse(r.get('changed'))
        self.assertNotIn('robot.init', robot.methods())

    def test_skill_requires_driving(self):
        # 卸力态做技能 → 拒绝（须站好上劲策略跑）。
        robot = FakeRobot(bus=LIMP_BUS, homed=False)
        ex = ToolExecutor(robot, sleep=nosleep)
        r = run(ex.execute('duck_skill', {'skill': 'roulade'}))
        self.assertFalse(r['accepted'])
        self.assertNotIn('robot.do', robot.methods())


class ToolSchemaTests(unittest.TestCase):
    def test_schemas_cover_motion_chain(self):
        # 上电全链路工具齐备：站/启策略/走/步/转/停/卸力/关机。
        names = {t['name'] for t in tool_schemas()}
        for need in ('duck_stand', 'duck_start_walk', 'duck_move', 'duck_step',
                     'duck_spin', 'duck_stop', 'duck_relax', 'duck_shutdown'):
            self.assertIn(need, names)

    def test_schema_shape_and_move_params(self):
        for t in tool_schemas():
            self.assertEqual(t['type'], 'function')
            self.assertIn('name', t)
            self.assertIn('description', t)
            self.assertEqual(t['parameters']['type'], 'object')
        move = next(t for t in tool_schemas() if t['name'] == 'duck_move')
        self.assertEqual(move['parameters']['required'], ['vx'])  # 只需 vx，其余有默认值
        self.assertEqual(move['parameters']['properties']['vx']['maximum'], 0.15)
        self.assertEqual(move['parameters']['properties']['seconds']['maximum'], 10)  # 持续动作可更长

    def test_sound_and_volume_schemas(self):
        schemas = {t['name']: t for t in tool_schemas()}
        sound = schemas['duck_sound']['parameters']['properties']['tag']
        self.assertEqual(sound['enum'], SOUNDS)
        self.assertNotIn('wheee', sound['enum'])
        self.assertIn('叫一声', schemas['duck_sound']['description'])
        vol = schemas['duck_volume']['parameters']
        self.assertEqual(vol['required'], ['action'])
        self.assertEqual(vol['properties']['action']['enum'],
                         ['set', 'up', 'down', 'mute', 'unmute'])
        self.assertEqual(vol['properties']['level']['minimum'], 0)
        self.assertEqual(vol['properties']['level']['maximum'], 100)


if __name__ == '__main__':
    unittest.main()
