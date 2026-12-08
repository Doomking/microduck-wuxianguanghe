"""本地避障反射：分区决策＋监督急停＋执行器否决，全部仿真验证。"""
import asyncio
import unittest

from voice_avoid import AvoidanceReflex, AvoidanceSupervisor, DEFAULT_LAYOUT


def zones_with(front=1000):
    """按默认分区造一组 64 区距离（mm）；front 填指定值，其余 1000。"""
    z = [1000] * 64
    for i in DEFAULT_LAYOUT['front']:
        z[i] = front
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
        self.assertEqual(self.r.decide(zones_with(front=500))['action'], 'clear')

    def test_front_blocked_stops(self):
        d = self.r.decide(zones_with(front=100))
        self.assertEqual(d['action'], 'stop')
        self.assertEqual(d['source'], 'tof')

    def test_default_threshold_6cm(self):
        r = AvoidanceReflex()  # 默认 near_mm=60（6cm）
        self.assertEqual(r.decide(zones_with(front=50))['action'], 'stop')   # 5cm 障碍
        self.assertEqual(r.decide(zones_with(front=100))['action'], 'clear')  # 10cm 不算

    def test_zero_invalid_ignored(self):
        self.assertEqual(self.r.decide(zones_with(front=0))['action'], 'clear')

    def test_npu_center_detection_stops(self):
        d = self.r.decide(zones_with(), detections=[{'region': 'center', 'confidence': 0.8}])
        self.assertEqual(d['action'], 'stop')
        self.assertEqual(d['source'], 'npu')

    def test_low_confidence_detection_ignored(self):
        d = self.r.decide(zones_with(front=50), detections=[{'region': 'center', 'confidence': 0.2}])
        self.assertEqual(d['action'], 'stop')  # 无 NPU 证据，ToF front 50<60 仍停


class SupervisorTests(unittest.TestCase):
    def test_stop_on_clear_to_obstacle_transition(self):
        robot = FakeRobot()
        state = {'zones': zones_with()}
        sup = AvoidanceSupervisor(robot, lambda: (state['zones'], []), confirm=1)
        run(sup.tick())  # clear
        self.assertEqual(robot.methods(), [])
        state['zones'] = zones_with(front=40)  # <6cm 正前方障碍
        d = run(sup.tick())  # 跳变 → stop
        self.assertEqual(d['action'], 'stop')
        self.assertEqual(robot.methods(), ['robot.stop'])
        run(sup.tick())  # 持续障碍不再刷屏
        self.assertEqual(robot.methods(), ['robot.stop'])
        self.assertEqual(sup.stops, 1)

    def test_no_stop_when_clear(self):
        robot = FakeRobot()
        sup = AvoidanceSupervisor(robot, lambda: (zones_with(), []), confirm=1)
        run(sup.tick())
        self.assertEqual(robot.methods(), [])


if __name__ == '__main__':
    unittest.main()
