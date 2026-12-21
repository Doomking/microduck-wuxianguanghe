"""画面识别：mediad 取帧协议、executor duck_camera、handle_event 图像发送，全打桩。"""
import asyncio
import base64
import json
import struct
import unittest
from unittest import mock

import voice_camera as vc
from voice_tools import ToolExecutor
from voice_client import VoiceSession
from test_voice_tools import FakeRobot

PNG = vc.PNG_HEAD + b'\x00' * 32 + vc.PNG_TAIL
JPEG = vc.JPEG_HEAD + b'\x00' * 32 + vc.JPEG_TAIL
PNG_720 = vc.PNG_HEAD + struct.pack('>II', 720, 1280) + b'\x00' * 20 + vc.PNG_TAIL  # 带真实宽高的 IHDR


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
    async def test_capture_protocol_and_jpeg(self):
        incoming = [{'type': 'welcome'},
                    {'type': 'list', 'producers': [{'id': 'cam0', 'meta': {'kind': 'microduck', 'release': 'r', 'api_version': '1'}}]},
                    {'type': 'sessionStarted', 'sessionId': 's1'}]
        factory, ws = _ws_factory(incoming)
        with mock.patch.object(vc, '_http_frame', return_value=PNG), \
             mock.patch.object(vc, 'to_jpeg', return_value=JPEG), \
             mock.patch.object(vc, '_already_active', return_value=True), \
             mock.patch.object(vc.asyncio, 'sleep', new=_nosleep):
            url = await vc.capture_frame(ws_connect=factory)
        self.assertTrue(url.startswith('data:image/jpeg;base64,'))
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
            return 'data:image/jpeg;base64,AAAA'
        ex = ToolExecutor(FakeRobot(), camera=cam)
        r = asyncio.run(ex.execute('duck_camera', {}))
        self.assertTrue(r['accepted'])
        self.assertEqual(r['image'], 'data:image/jpeg;base64,AAAA')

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
    """摄像头帧走「临时 manual + input_image_buffer.append」的时序（真机协议已验）。"""
    async def _session(self, image='data:image/jpeg;base64,AAAA'):
        sent = []

        class FakeClient:
            async def send(self, ev):
                sent.append(ev)

        async def cam():
            return image

        ex = ToolExecutor(FakeRobot(), camera=cam)
        config = {'fixed_phrase': True, 'mode': 'vad', 'voice': 'Tina'}
        vs = VoiceSession(FakeClient(), ex, config, lambda x: None, lambda x: None)
        return vs, sent

    async def _tool_call(self, vs, call_id='c1'):
        return await vs.handle_event({'type': 'response.function_call_arguments.done',
                                      'name': 'duck_camera', 'call_id': call_id, 'arguments': '{}'})

    async def test_tool_call_arms_camera_turn_only(self):
        vs, sent = await self._session()
        await self._tool_call(vs)
        # 只回工具结果（不把 base64 塞进上下文）；图等工具调用那一轮说完再送。
        self.assertEqual([e['type'] for e in sent], ['conversation.item.create'])
        self.assertEqual(sent[0]['item']['type'], 'function_call_output')
        self.assertEqual(json.loads(sent[0]['item']['output']), {'accepted': True})
        self.assertTrue(vs.capture_pause)
        self.assertEqual(vs.camera_stage, 'armed')
        self.assertNotIn('response.create', [e['type'] for e in sent])

    async def test_camera_turn_manual_commit_sequence(self):
        vs, sent = await self._session()
        await self._tool_call(vs)
        sent.clear()
        # 工具调用那一轮的 response.done → 起临时 manual 回合
        await vs.handle_event({'type': 'response.done', 'response': {'status': 'completed'}})
        self.assertEqual([e['type'] for e in sent],
                         ['session.update', 'input_audio_buffer.append',
                          'input_image_buffer.append', 'input_audio_buffer.commit'])
        self.assertIsNone(sent[0]['session']['turn_detection'])  # 临时 manual，提交由板侧控制
        self.assertTrue(sent[0]['session']['instructions'])      # 其它字段照常下发
        self.assertGreater(len(base64.b64decode(sent[1]['audio'])), 0)  # 静音，避免空 buffer 被拒
        self.assertEqual(sent[2]['image'], 'AAAA')                # 只收裸 base64，不带 data URL 前缀
        self.assertNotIn('data:', sent[2]['image'])
        self.assertNotIn('conversation.item.create', [e['type'] for e in sent])  # 旧路子服务端拒图
        # 还没 committed：不能提前 response.create
        self.assertNotIn('response.create', [e['type'] for e in sent])
        self.assertEqual(vs.camera_stage, 'committing')
        self.assertTrue(vs.capture_pause)

    async def test_response_create_after_committed_then_vad_restored(self):
        vs, sent = await self._session()
        await self._tool_call(vs)
        await vs.handle_event({'type': 'response.done', 'response': {'status': 'completed'}})
        sent.clear()
        await vs.handle_event({'type': 'input_audio_buffer.committed'})
        self.assertEqual([e['type'] for e in sent], ['response.create'])
        self.assertEqual(vs.camera_stage, 'responding')
        self.assertTrue(vs.capture_pause)
        sent.clear()
        # 视觉回复结束 → 切回 VAD 连续对话、放开麦克风上行
        await vs.handle_event({'type': 'response.done', 'response': {'status': 'completed'}})
        self.assertEqual([e['type'] for e in sent], ['session.update'])
        self.assertEqual(sent[0]['session']['turn_detection']['type'], 'server_vad')
        self.assertFalse(vs.capture_pause)
        self.assertIsNone(vs.camera_stage)
        self.assertIsNone(vs.camera_image)

    async def test_stale_response_done_does_not_end_camera_turn(self):
        # 工具调用轮自己的 response.done 是「开始」信号，不能被当成视觉回复结束。
        vs, sent = await self._session()
        await self._tool_call(vs)
        await vs.handle_event({'type': 'conversation.item.created'})
        await vs.handle_event({'type': 'response.done', 'response': {'status': 'completed'}})
        self.assertEqual(vs.camera_stage, 'committing')  # 还在等 committed，不是已切走
        # 提交之后、committed 之前再来一条旧响应收尾：状态不动
        sent.clear()
        await vs.handle_event({'type': 'response.done', 'response': {'status': 'completed'}})
        self.assertEqual(sent, [])
        self.assertEqual(vs.camera_stage, 'committing')
        self.assertTrue(vs.capture_pause)

    async def test_committed_without_camera_is_ignored(self):
        vs, sent = await self._session()
        await vs.handle_event({'type': 'input_audio_buffer.committed'})
        self.assertEqual(sent, [])
        self.assertIsNone(vs.camera_stage)

    async def test_error_restores_vad_and_uplink(self):
        vs, sent = await self._session()
        await self._tool_call(vs)
        await vs.handle_event({'type': 'response.done', 'response': {'status': 'completed'}})
        sent.clear()
        action = await vs.handle_event({'type': 'error', 'error': {'message': 'boom'}})
        self.assertEqual(action['action'], 'error')
        self.assertEqual([e['type'] for e in sent], ['session.update'])
        self.assertEqual(sent[0]['session']['turn_detection']['type'], 'server_vad')
        self.assertFalse(vs.capture_pause)
        self.assertIsNone(vs.camera_stage)

    async def test_raw_base64_still_sent_as_image_buffer(self):
        vs, sent = await self._session(image='AAAA')  # 裸 b64，无 data URL 前缀
        await self._tool_call(vs)
        sent.clear()
        await vs.handle_event({'type': 'response.done', 'response': {'status': 'completed'}})
        img_ev = next(e for e in sent if e['type'] == 'input_image_buffer.append')
        self.assertEqual(img_ev['image'], 'AAAA')

    async def test_camera_turn_does_not_run_no_tool_fallback(self):
        # 视觉回复这一轮没调工具，不能拿用户原话（「看见什么」类指令）去补执行运动。
        vs, sent = await self._session()
        vs.last_user_text = '前进'
        await self._tool_call(vs)
        await vs.handle_event({'type': 'response.done', 'response': {'status': 'completed'}})
        await vs.handle_event({'type': 'input_audio_buffer.committed'})
        sent.clear()
        await vs.handle_event({'type': 'response.done', 'response': {'status': 'completed'}})
        self.assertEqual([e['type'] for e in sent], ['session.update'])
        self.assertEqual(vs.executed[-1]['name'], 'duck_camera')


class JpegEncodeTests(unittest.TestCase):
    def test_scaled_keeps_aspect_and_makes_even(self):
        self.assertEqual(vc._scaled(720, 1280, 1280), (720, 1280))  # 不放大
        self.assertEqual(vc._scaled(720, 1280, 640), (360, 640))    # 480p 档等比

    def test_to_jpeg_stops_at_first_under_limit(self):
        calls = []

        def fake(png, w, h, q):
            calls.append((w, h, q))
            size = 200 if q == 80 else 50
            return vc.JPEG_HEAD + b'\x00' * size + vc.JPEG_TAIL

        with mock.patch.object(vc, '_gst_jpeg', side_effect=fake):
            out = vc.to_jpeg(PNG_720, max_bytes=100)
        self.assertEqual(calls, [(720, 1280, 80), (720, 1280, 65)])  # 首档超限，第二档够小就停
        self.assertEqual(len(out), 54)

    def test_to_jpeg_falls_back_to_smallest(self):
        sizes = iter([400, 300, 350, 250])

        def fake(png, w, h, q):
            return vc.JPEG_HEAD + b'\x00' * next(sizes) + vc.JPEG_TAIL

        with mock.patch.object(vc, '_gst_jpeg', side_effect=fake):
            out = vc.to_jpeg(PNG_720, max_bytes=100)
        self.assertEqual(len(out), 254)  # 全超限 → 退回最小那张

    def test_gst_jpeg_failure_raises(self):
        bad = mock.Mock(returncode=1, stdout=b'', stderr=b'no pngdec')
        with mock.patch.object(vc.subprocess, 'run', return_value=bad):
            with self.assertRaises(RuntimeError):
                vc._gst_jpeg(PNG_720, 720, 1280, 80)

    def test_gst_jpeg_rejects_non_jpeg_stdout(self):
        bad = mock.Mock(returncode=0, stdout=b'garbage', stderr=b'')
        with mock.patch.object(vc.subprocess, 'run', return_value=bad):
            with self.assertRaises(RuntimeError):
                vc._gst_jpeg(PNG_720, 720, 1280, 80)


if __name__ == '__main__':
    unittest.main()
