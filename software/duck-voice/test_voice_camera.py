"""画面识别：mediad 取帧协议、executor duck_camera、handle_event 图像发送，全打桩。"""
import asyncio
import json
import unittest
from unittest import mock

import voice_camera as vc
from voice_tools import ToolExecutor
from voice_client import VoiceSession
from test_voice_tools import FakeRobot

PNG = vc.PNG_HEAD + b'\x00' * 32 + vc.PNG_TAIL


async def _nosleep(_):
    pass


class FakeWS:
    def __init__(self, incoming):
        self.incoming = list(incoming); self.i = 0; self.sent = []
    async def recv(self):
        m = self.incoming[self.i]; self.i += 1; return json.dumps(m)
    async def send(self, data):
        self.sent.append(json.loads(data))
    async def __aenter__(self):
        return self
    async def __aexit__(self, *a):
        return False


def _ws_factory(incoming):
    ws = FakeWS(incoming)
    return lambda url, **kw: ws, ws


class CaptureTests(unittest.IsolatedAsyncioTestCase):
    async def test_capture_protocol_and_png(self):
        incoming = [{'type': 'welcome'},
                    {'type': 'list', 'producers': [{'id': 'cam0', 'meta': {'kind': 'microduck', 'release': 'r', 'api_version': '1'}}]},
                    {'type': 'sessionStarted', 'sessionId': 's1'}]
        factory, ws = _ws_factory(incoming)
        with mock.patch.object(vc, '_http_frame', return_value=PNG), \
             mock.patch.object(vc, '_already_active', return_value=True), \
             mock.patch.object(vc.asyncio, 'sleep', new=_nosleep):
            url = await vc.capture_frame(ws_connect=factory)
        self.assertTrue(url.startswith('data:image/png;base64,'))
        self.assertEqual(ws.sent[0], {'type': 'list'})
        self.assertEqual(ws.sent[1], {'type': 'startSession', 'peerId': 'cam0'})

    async def test_capture_refused_session(self):
        factory, _ = _ws_factory([{'type': 'error'}])
        with mock.patch.object(vc.asyncio, 'sleep', new=_nosleep):
            with self.assertRaises(ValueError):
                await vc.capture_frame(ws_connect=factory)


class ExecutorCameraTests(unittest.TestCase):
    def test_duck_camera_returns_image(self):
        async def cam():
            return 'data:image/png;base64,AAAA'
        ex = ToolExecutor(FakeRobot(), camera=cam)
        r = asyncio.run(ex.execute('duck_camera', {}))
        self.assertTrue(r['accepted'])
        self.assertEqual(r['image'], 'data:image/png;base64,AAAA')

    def test_duck_camera_no_camera_refused(self):
        ex = ToolExecutor(FakeRobot())
        r = asyncio.run(ex.execute('duck_camera', {}))
        self.assertFalse(r['accepted'])

    def test_duck_camera_failure_refused(self):
        async def cam():
            raise RuntimeError('mediad down')
        ex = ToolExecutor(FakeRobot(), camera=cam)
        r = asyncio.run(ex.execute('duck_camera', {}))
        self.assertFalse(r['accepted'])
        self.assertIn('mediad down', r['reason'])


class HandleImageTests(unittest.IsolatedAsyncioTestCase):
    async def test_camera_image_sent_as_input_image(self):
        sent = []
        class FakeClient:
            async def send(self, ev):
                sent.append(ev)
        async def cam():
            return 'data:image/png;base64,AAAA'
        ex = ToolExecutor(FakeRobot(), camera=cam)
        vs = VoiceSession(FakeClient(), ex, {'fixed_phrase': True}, lambda x: None, lambda x: None)
        ev = {'type': 'response.function_call_arguments.done', 'name': 'duck_camera',
              'call_id': 'c1', 'arguments': '{}'}
        action = await vs.handle_event(ev)
        types = [e['type'] for e in sent]
        # 当前帧必须作为本轮的 conversation item 送进去；buffer.append 会串到下一轮（认错人的根因）
        self.assertNotIn('input_image_buffer.append', types)
        self.assertIn('conversation.item.create', types)
        img_ev = next(e for e in sent if e['type'] == 'conversation.item.create'
                      and e['item'].get('content'))
        content = img_ev['item']['content']
        self.assertEqual(img_ev['item']['role'], 'user')
        self.assertEqual(content[0]['type'], 'input_text')
        self.assertEqual(content[1]['type'], 'input_image')
        self.assertEqual(content[1]['image_url'], 'data:image/png;base64,AAAA')  # 保留完整 data URL
        self.assertIn('response.create', types)
        # 图像 item 必须在 response.create 之前，否则这一轮又看不到新帧
        self.assertLess(types.index('conversation.item.create'), types.index('response.create'))

    async def test_raw_base64_gets_jpeg_prefix(self):
        sent = []
        class FakeClient:
            async def send(self, ev):
                sent.append(ev)
        async def cam():
            return 'AAAA'  # 裸 b64，无 data URL 前缀
        ex = ToolExecutor(FakeRobot(), camera=cam)
        vs = VoiceSession(FakeClient(), ex, {'fixed_phrase': True}, lambda x: None, lambda x: None)
        ev = {'type': 'response.function_call_arguments.done', 'name': 'duck_camera',
              'call_id': 'c2', 'arguments': '{}'}
        await vs.handle_event(ev)
        img_ev = next(e for e in sent if e['type'] == 'conversation.item.create' and e['item'].get('content'))
        self.assertEqual(img_ev['item']['content'][1]['image_url'], 'data:image/jpeg;base64,AAAA')


if __name__ == '__main__':
    unittest.main()
