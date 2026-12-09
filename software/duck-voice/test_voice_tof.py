"""ToF 读取器协议（status＋盲区过滤）与「读到的帧喂给避障监督器」的端到端打桩。"""
import asyncio
import json
import unittest

import voice_tof as vt
from voice_avoid import AvoidanceSupervisor
from test_voice_avoid import FRAME_B, frame  # 复用真机帧 B 与造帧器（同一分区语义）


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


def stream(frames, status=None):
    """造 tofd 的响应流：订阅元数据响应＋若干 tof.frame 通知。"""
    lines = [{'jsonrpc': '2.0', 'id': 1, 'result': {'hz': 15}}]
    for mm in frames:
        lines.append({'method': 'tof.frame',
                      'params': {'distance_mm': mm, 'status': (status or [5] * 64)}})
    return lines


class TofFramesTests(unittest.IsolatedAsyncioTestCase):
    async def read(self, lines, **kw):
        reader, writer = FakeReader(lines), FakeWriter()
        async def opener(addr, limit=None):
            return reader, writer
        out = []
        gen = vt.tof_frames(open_conn=opener, **kw)
        try:
            async for z in gen:
                out.append(z)
        except ConnectionError:
            pass
        return out, writer

    async def test_yields_distance_frames(self):
        out, writer = await self.read(stream([[800] * 64, [700] * 64]))
        self.assertEqual(out, [[800] * 64, [700] * 64])
        self.assertIn(b'tof.stream', writer.data)  # 发了订阅请求

    async def test_invalid_status_zeroed(self):
        status = [5] * 48 + [0] * 16   # 后 16 格无效测距
        out, _ = await self.read(stream([[600] * 64], status=status))
        self.assertEqual(out[0], [600] * 48 + [0] * 16)

    async def test_self_occlusion_below_blind_zeroed(self):
        """真机第 8 列上半恒 32/47/55/68mm（脸壳自遮挡）→ 默认 blind_mm=100 直接置 0。

        旧版硬编码 <30mm，这一整列全漏成「有效近距」，正是误报来源之一。
        """
        z = [700] * 64
        for idx, mm in ((7, 32), (15, 47), (23, 55), (31, 68), (32, 99)):
            z[idx] = mm
        out, _ = await self.read(stream([z]))
        self.assertEqual(out[0][7:32:8], [0, 0, 0, 0])
        self.assertEqual(out[0][32], 0)      # 99 <= 100 也算盲区
        self.assertEqual(out[0][33], 700)    # 其余不动

    async def test_blind_mm_is_configurable(self):
        out, _ = await self.read(stream([[120] * 64]), blind_mm=100)
        self.assertEqual(out[0], [120] * 64)
        out, _ = await self.read(stream([[120] * 64]), blind_mm=200)
        self.assertEqual(out[0], [0] * 64)

    async def test_status_9_also_valid(self):
        out, _ = await self.read(stream([[800] * 64], status=[9] * 64))
        self.assertEqual(out[0], [800] * 64)


class SupervisorDecisionTests(unittest.IsolatedAsyncioTestCase):
    class Robot:
        def __init__(self):
            self.calls = []
        async def call(self, m, p=None):
            self.calls.append(m); return {'accepted': True}

    async def test_obstacle_frame_stops(self):
        calls = SupervisorDecisionTests.Robot()
        sup = AvoidanceSupervisor(calls, lambda: (frame(center=150, ring=420), None), confirm=1)
        d = await sup.tick()
        self.assertNotEqual(d['action'], 'clear')
        self.assertEqual(sup.last_decision, d)
        self.assertIn('robot.stop', calls.calls)
        self.assertEqual(sup.stops, 1)

    async def test_real_empty_room_frame_is_clear(self):
        """帧 B（前方无物）喂给读侧过滤＋判定链路，最终必须 clear——这是本次修复的验收点。"""
        robot = SupervisorDecisionTests.Robot()
        sup = AvoidanceSupervisor(robot, lambda: (list(FRAME_B), None), confirm=1)
        d = await sup.tick()
        self.assertEqual(d['action'], 'clear')
        self.assertEqual(robot.calls, [])

    async def test_hand_in_front_after_clear_room(self):
        """空场放行 → 手伸到正前方（中心骤近、邻域不变）→ 立刻否决。"""
        state = {'zones': list(FRAME_B)}
        sup = AvoidanceSupervisor(SupervisorDecisionTests.Robot(), lambda: (state['zones'], None), confirm=1)
        self.assertEqual(sup.decide_now()['action'], 'clear')
        z = list(FRAME_B)
        for idx in (27, 28, 35, 36):
            z[idx] = 200
        state['zones'] = z
        d = sup.decide_now()
        self.assertEqual(d['action'], 'stop')
        self.assertIn('中心200mm', d['detail'])


class TofStallWatchdogTests(unittest.IsolatedAsyncioTestCase):
    """tofd 会静默遗忘订阅（真机 duck-a060 2026-12-09 坐实：老连接 0 帧、新连接 14.9Hz）。

    读侧必须自己发现「连接还在、字节不再来」，抛 ConnectionError 让上层重订阅，
    否则避障停在最后一帧的僵尸态，日志一路 clear，谁也看不出它瞎了。
    """

    async def collect(self, lines, block_after=None, **kw):
        class Reader:
            def __init__(self):
                self.lines, self.i = list(lines), 0
            async def readline(self):
                if block_after is not None and self.i >= block_after:
                    await asyncio.Event().wait()      # 之后一个字节都不来
                if self.i >= len(self.lines):
                    raise ConnectionError('eof')
                line = self.lines[self.i]
                self.i += 1
                return (json.dumps(line) + '\n').encode()
        reader, writer = Reader(), FakeWriter()
        async def opener(addr, limit=None):
            return reader, writer
        out = []
        try:
            async for z in vt.tof_frames(open_conn=opener, **kw):
                out.append(z)
        except ConnectionError as e:
            return out, str(e)
        return out, None

    async def test_silent_subscription_raises_connection_error(self):
        out, err = await self.collect(stream([[800] * 64]), block_after=2, stall_s=0.05)
        self.assertEqual(len(out), 1, '首帧应照常产出')
        self.assertIn('静默', err or '', '静默必须由看门狗报成连接异常，不能永远 await')

    async def test_silent_subscribe_reply_also_raises(self):
        """连订阅响应都没回（tofd 卡死）：同样不能把 tof_reader 挂死在 await 上。"""
        out, err = await self.collect([], block_after=0, stall_s=0.05)
        self.assertEqual(out, [])
        self.assertIn('静默', err or '')

    async def test_watchdog_does_not_fire_on_normal_stream(self):
        out, err = await self.collect(stream([[800] * 64]), stall_s=None)
        self.assertEqual(len(out), 1)
        self.assertIn('eof', err or '', '正常收尾仍是 EOF，不该被看门狗抢先')

    async def test_default_stall_is_three_seconds(self):
        self.assertEqual(vt.STALL_S, 3.0)

if __name__ == '__main__':
    unittest.main()
