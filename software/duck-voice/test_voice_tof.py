"""ToF 读取器协议＋避障监督器决策存储，打桩验证。"""
import asyncio
import json
import unittest

import voice_tof as vt
from voice_avoid import AvoidanceSupervisor


class FakeReader:
    def __init__(self, lines):
        self.lines = list(lines); self.i = 0
    async def readline(self):
        if self.i >= len(self.lines):
            raise ConnectionError('eof')
        line = self.lines[self.i]; self.i += 1
        return (json.dumps(line) + '\n').encode()


class FakeWriter:
    def write(self, data): self.data = data
    async def drain(self): pass
    def close(self): pass


class TofFramesTests(unittest.IsolatedAsyncioTestCase):
    async def test_yields_distance_frames(self):
        lines = [{'jsonrpc': '2.0', 'id': 1, 'result': {'hz': 15}},
                 {'method': 'tof.frame', 'params': {'distance_mm': [100] * 64, 'status': [5] * 64}},
                 {'method': 'tof.frame', 'params': {'distance_mm': [200] * 48 + [3] * 16, 'status': [5] * 48 + [5] * 16}}]
        reader = FakeReader(lines); writer = FakeWriter()
        async def opener(addr, limit=None):
            return reader, writer
        gen = vt.tof_frames(open_conn=opener)
        self.assertEqual(await gen.__anext__(), [100] * 64)
        self.assertEqual(await gen.__anext__(), [200] * 48 + [0] * 16)  # <30mm 自遮挡置0
        self.assertIn(b'tof.stream', writer.data)  # 发了订阅请求
        await gen.aclose()


class SupervisorDecisionTests(unittest.IsolatedAsyncioTestCase):
    async def test_last_decision_stored_and_stop_on_obstacle(self):
        calls = []
        class Robot:
            async def call(self, m, p=None):
                calls.append(m); return {'accepted': True}
        zones = [40] * 64  # 正前方 <6cm 障碍（地面 40<600 不算落差）
        sup = AvoidanceSupervisor(Robot(), lambda: (zones, None), confirm=1)
        d = await sup.tick()
        self.assertNotEqual(d['action'], 'clear')
        self.assertEqual(sup.last_decision, d)
        self.assertIn('robot.stop', calls)  # 障碍主动停
        self.assertEqual(sup.stops, 1)

    async def test_clear_no_stop(self):
        calls = []
        class Robot:
            async def call(self, m, p=None):
                calls.append(m); return {'accepted': True}
        sup = AvoidanceSupervisor(Robot(), lambda: ([5000] * 48 + [400] * 16, None), confirm=1)  # 前区远、地面正常
        d = await sup.tick()
        self.assertEqual(d['action'], 'clear')
        self.assertNotIn('robot.stop', calls)


if __name__ == '__main__':
    unittest.main()
