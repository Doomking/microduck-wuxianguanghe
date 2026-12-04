"""本地避障反射：分区决策＋监督急停＋执行器否决，全部仿真验证。"""
import asyncio
import unittest

from voice_avoid import AvoidanceReflex, AvoidanceSupervisor, DEFAULT_LAYOUT


def zones_with(left=1000, center=1000, right=1000, ground=200):
    """按默认分区造一组 64 区距离（mm），各区填指定值。"""
    z = [1000] * 64
    for region, val in (('left', left), ('center', center), ('right', right), ('ground', ground)):
        for i in DEFAULT_LAYOUT[region]:
            z[i] = val
    return z


class FakeRobot:
    def __init__(self):
        self.calls = []

    async def call(self, method, params=None):
        self.calls.append((method, params or {}))
        return {'accepted': True}

    def methods(self):
        return [m for m, _ in self.calls]


def run(coro):
    return asyncio.run(coro)


class DecisionTests(unittest.TestCase):
    def setUp(self):
        self.r = AvoidanceReflex(near_mm=300, cliff_mm=600)

    def test_clear_when_far(self):
        self.assertEqual(self.r.decide(zones_with())['action'], 'clear')

    def test_center_blocked_steers_to_clearer_side(self):
        # 前中近、左空旷 → 向左避。
        d = self.r.decide(zones_with(center=100, left=1000, right=1000))
        self.assertEqual(d['action'], 'steer_left')
        # 前中近、右更空旷 → 向右避。
        d2 = self.r.decide(zones_with(center=100, left=400, right=1000))
        self.assertEqual(d2['action'], 'steer_right')

    def test_center_blocked_both_sides_near_stops(self):
        d = self.r.decide(zones_with(center=100, left=100, right=100))
        self.assertEqual(d['action'], 'stop')

    def test_cliff_stops(self):
        d = self.r.decide(zones_with(ground=900))
        self.assertEqual(d['action'], 'stop')
        self.assertEqual(d['source'], 'tof')

    def test_single_side_obstacle_steers_away(self):
        self.assertEqual(self.r.decide(zones_with(left=100))['action'], 'steer_right')
        self.assertEqual(self.r.decide(zones_with(right=100))['action'], 'steer_left')

    def test_npu_center_detection_stops(self):
        d = self.r.decide(zones_with(), detections=[{'region': 'center', 'confidence': 0.8}])
        self.assertEqual(d['action'], 'stop')
        self.assertEqual(d['source'], 'npu')

    def test_low_confidence_detection_ignored(self):
        d = self.r.decide(zones_with(), detections=[{'region': 'center', 'confidence': 0.2}])
        self.assertEqual(d['action'], 'clear')

    def test_zero_invalid_ignored(self):
        # 0/无回波不算障碍（忽略），避免误停。
        self.assertEqual(self.r.decide(zones_with(center=0))['action'], 'clear')


class SupervisorTests(unittest.TestCase):
    def test_stop_on_clear_to_obstacle_transition(self):
        robot = FakeRobot()
        state = {'zones': zones_with()}
        sup = AvoidanceSupervisor(robot, lambda: (state['zones'], []))
        run(sup.tick())  # clear
        self.assertEqual(robot.methods(), [])
        state['zones'] = zones_with(center=100, left=100, right=100)
        d = run(sup.tick())  # 跳变 → stop
        self.assertEqual(d['action'], 'stop')
        self.assertEqual(robot.methods(), ['robot.stop'])
        run(sup.tick())  # 持续障碍不再刷屏
        self.assertEqual(robot.methods(), ['robot.stop'])
        self.assertEqual(sup.stops, 1)

    def test_no_stop_when_clear(self):
        robot = FakeRobot()
        sup = AvoidanceSupervisor(robot, lambda: (zones_with(), []))
        run(sup.tick())
        self.assertEqual(robot.methods(), [])


if __name__ == '__main__':
    unittest.main()
