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

    async def test_capture_polls_active_then_settles_instead_of_fixed_12s(self):
        # 旧链路固定 sleep 12s（白等）；现在轮询 capture.json 等 active，再等 1.5s 曝光收敛。
        incoming = [{'type': 'welcome'},
                    {'type': 'list', 'producers': [{'id': 'cam0', 'meta': {'kind': 'microduck'}}]},
                    {'type': 'sessionStarted', 'sessionId': 's1'}]
        factory, _ = _ws_factory(incoming)
        sleeps = []

        async def rec(sec):
            sleeps.append(sec)

        flags = iter([False, False, True])  # 一开始没在出帧 → 轮询一次后 active
        with mock.patch.object(vc, '_http_frame', return_value=PNG), \
             mock.patch.object(vc, 'to_jpeg', return_value=JPEG), \
             mock.patch.object(vc, '_already_active', side_effect=lambda: next(flags, True)), \
             mock.patch.object(vc.asyncio, 'sleep', new=rec):
            url = await vc.capture_frame(ws_connect=factory)
        self.assertTrue(url.startswith('data:image/jpeg;base64,'))
        self.assertEqual(sleeps, [vc.ACTIVE_POLL_S, vc.SETTLE_COLD_S])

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
    """摄像头帧走「临时 manual + input_image_buffer.append」的时序（真机协议已验）。

    每次切 turn_detection 都等服务端 session.updated 再走下一步（真机实测服务端必回）。
    不等确认就送图/commit/放开上行，真机会报 1007「active input belongs to a different
    input origin」把连接踢掉。
    """
    async def _session(self, image='data:image/jpeg;base64,AAAA', camera=None):
        sent = []

        class FakeClient:
            async def send(self, ev):
                sent.append(ev)

        async def cam():
            return image

        ex = ToolExecutor(FakeRobot(), camera=camera or cam)
        config = {'fixed_phrase': True, 'mode': 'vad', 'voice': 'Tina'}
        vs = VoiceSession(FakeClient(), ex, config, lambda x: None, lambda x: None)
        return vs, sent

    async def _tool_call(self, vs, call_id='c1'):
        # 取帧在后台任务里跑（不阻塞 recv 循环）：测试里等它跑完再断言。
        action = await vs.handle_event({'type': 'response.function_call_arguments.done',
                                        'name': 'duck_camera', 'call_id': call_id, 'arguments': '{}'})
        task = vs.camera_task
        if task is not None:
            await task
        return action

    async def _raw_tool_call(self, vs, call_id='c1'):
        """只把工具调用事件丢进去、不等后台取帧（验证不阻塞 recv 循环用）。"""
        return await vs.handle_event({'type': 'response.function_call_arguments.done',
                                      'name': 'duck_camera', 'call_id': call_id, 'arguments': '{}'})

    async def _response_done(self, vs):
        return await vs.handle_event({'type': 'response.done', 'response': {'status': 'completed'}})

    async def _session_updated(self, vs):
        return await vs.handle_event({'type': 'session.updated', 'session': {}})

    async def _committed(self, vs):
        return await vs.handle_event({'type': 'input_audio_buffer.committed'})

    async def _to_responding(self, vs):
        """走完：工具调用 → 工具轮 response.done → manual 确认 → committed → 等待视觉回复。"""
        await self._tool_call(vs)
        await self._response_done(vs)
        await self._session_updated(vs)
        await self._committed(vs)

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

    async def test_capture_pause_before_frame_ready(self):
        # 取帧要十几秒：先暂停上行再 await 取帧，期间真人说话才不会被 VAD 当成新一轮输入。
        started = asyncio.Event()
        release = asyncio.Event()

        async def slow_cam():
            started.set()
            await release.wait()
            return 'AAAA'

        vs, sent = await self._session(camera=slow_cam)
        await self._raw_tool_call(vs)     # 立刻返回（取帧丢后台）
        await started.wait()
        self.assertTrue(vs.capture_pause)  # 还在取帧（未就绪）就已暂停
        self.assertEqual(vs.camera_stage, 'capturing')  # 但还没进入 manual 回合
        release.set()
        await vs.camera_task
        self.assertTrue(vs.capture_pause)
        self.assertEqual(vs.camera_stage, 'armed')

    async def test_response_done_before_frame_ready_starts_camera_turn(self):
        # 真机常态：取帧 1–2s，工具轮几十毫秒就 response.done 了。先记账，帧一到直接进 manual 回合。
        started = asyncio.Event()
        release = asyncio.Event()

        async def slow_cam():
            started.set()
            await release.wait()
            return 'AAAA'

        vs, sent = await self._session(camera=slow_cam)
        await self._raw_tool_call(vs)
        await started.wait()
        sent.clear()
        await self._response_done(vs)     # 工具轮收尾时帧还没就绪
        self.assertEqual(sent, [])        # 不提前发 session.update
        self.assertTrue(vs.camera_tool_done)
        self.assertEqual(vs.camera_stage, 'capturing')
        self.assertTrue(vs.capture_pause)
        release.set()
        await vs.camera_task
        self.assertEqual([e['type'] for e in sent], ['conversation.item.create', 'session.update'])
        self.assertIsNone(sent[1]['session']['turn_detection'])
        self.assertEqual(vs.camera_stage, 'awaiting_manual')
        self.assertFalse(vs.camera_tool_done)

    async def test_camera_capture_does_not_block_recv_loop(self):
        # 取帧期间 recv 循环必须继续转：模型那句「我看看」的音频才能接着播（旧实现会欠载）。
        started = asyncio.Event()
        release = asyncio.Event()
        played = []

        async def slow_cam():
            started.set()
            await release.wait()
            return 'AAAA'

        vs, sent = await self._session(camera=slow_cam)
        vs.play_audio = played.append
        await self._raw_tool_call(vs)
        await started.wait()
        action = await vs.handle_event({'type': 'response.audio.delta', 'delta': 'QUJD'})
        self.assertEqual(action['action'], 'play_audio')
        self.assertEqual(played, ['QUJD'])
        release.set()
        await vs.camera_task

    async def test_error_during_capture_cancels_background_task(self):
        started = asyncio.Event()
        release = asyncio.Event()

        async def slow_cam():
            started.set()
            await release.wait()
            return 'AAAA'

        vs, sent = await self._session(camera=slow_cam)
        await self._raw_tool_call(vs)
        await started.wait()
        task = vs.camera_task
        action = await vs.handle_event({'type': 'error', 'error': {'message': 'boom'}})
        self.assertTrue(action.get('end_session'))
        self.assertIsNone(vs.camera_stage)
        self.assertFalse(vs.capture_pause)
        with self.assertRaises(asyncio.CancelledError):
            await task
        sent.clear()
        release.set()
        await asyncio.sleep(0)
        self.assertEqual(sent, [])   # 取帧被取消后不会再发任何东西

    async def test_camera_failure_releases_capture_pause(self):
        # 取帧失败（mediad 不在/超时）：不能进摄像头回合，也不能把麦克风一直禁着。
        async def bad_cam():
            raise RuntimeError('mediad down')

        vs, sent = await self._session(camera=bad_cam)
        action = await self._tool_call(vs)
        self.assertEqual(action['action'], 'camera_pending')  # 取帧丢后台
        self.assertFalse(vs.capture_pause)
        self.assertIsNone(vs.camera_stage)
        self.assertEqual([e['type'] for e in sent], ['conversation.item.create', 'response.create'])

    async def test_camera_no_image_releases_capture_pause(self):
        vs, sent = await self._session(image=None)
        action = await self._tool_call(vs)
        self.assertEqual(action['action'], 'camera_pending')
        self.assertFalse(vs.capture_pause)
        self.assertIsNone(vs.camera_stage)

    async def test_manual_handshake_before_frame_submit(self):
        vs, sent = await self._session()
        await self._tool_call(vs)
        sent.clear()
        # 工具调用那一轮的 response.done → 只发 manual 的 session.update，还没送图/commit
        await self._response_done(vs)
        self.assertEqual([e['type'] for e in sent], ['session.update'])
        self.assertIsNone(sent[0]['session']['turn_detection'])  # 临时 manual，提交由板侧控制
        self.assertTrue(sent[0]['session']['instructions'])      # 其它字段照常下发
        self.assertEqual(vs.camera_stage, 'awaiting_manual')
        self.assertTrue(vs.capture_pause)
        # 没收到 session.updated 前：来别的（旧 response.done / committed）都不许往下走
        sent.clear()
        await self._response_done(vs)
        await self._committed(vs)
        self.assertEqual(sent, [])
        self.assertEqual(vs.camera_stage, 'awaiting_manual')
        # 收到 session.updated 确认 → 静音 → 当前帧 → commit
        await self._session_updated(vs)
        self.assertEqual([e['type'] for e in sent],
                         ['input_audio_buffer.append', 'input_image_buffer.append',
                          'input_audio_buffer.commit'])
        self.assertGreater(len(base64.b64decode(sent[0]['audio'])), 0)  # 静音，避免空 buffer 被拒
        self.assertEqual(sent[1]['image'], 'AAAA')                # 只收裸 base64，不带 data URL 前缀
        self.assertNotIn('data:', sent[1]['image'])
        self.assertNotIn('conversation.item.create', [e['type'] for e in sent])  # 旧路子服务端拒图
        # 还没 committed：不能提前 response.create
        self.assertNotIn('response.create', [e['type'] for e in sent])
        self.assertEqual(vs.camera_stage, 'committing')
        self.assertTrue(vs.capture_pause)

    async def test_response_create_after_committed_then_camera_turn_ends_session(self):
        # 视觉回复说完 → 返回 camera_end，由 voice_runtime 播完后关掉整个云端会话（回本地 VAD）：
        # 不再发 session.update 恢复 VAD 继续用同一个会话——旧图留在上下文里模型会照旧图复述。
        vs, sent = await self._session()
        await self._tool_call(vs)
        await self._response_done(vs)
        await self._session_updated(vs)
        sent.clear()
        await self._committed(vs)
        self.assertEqual([e['type'] for e in sent], ['response.create'])
        self.assertEqual(vs.camera_stage, 'responding')
        self.assertTrue(vs.capture_pause)
        sent.clear()
        action = await self._response_done(vs)
        self.assertEqual(action['action'], 'camera_end')
        self.assertEqual(sent, [])            # 不发 session.update
        self.assertFalse(vs.capture_pause)
        self.assertIsNone(vs.camera_stage)
        self.assertIsNone(vs.camera_image)
        # 收尾后迟到的事件不再影响状态
        await self._session_updated(vs)
        self.assertEqual(sent, [])

    async def test_stale_response_done_does_not_end_camera_turn(self):
        # 工具调用轮自己的 response.done 是「开始」信号，不能被当成视觉回复结束。
        vs, sent = await self._session()
        await self._tool_call(vs)
        await vs.handle_event({'type': 'conversation.item.created'})
        await self._response_done(vs)
        self.assertEqual(vs.camera_stage, 'awaiting_manual')  # 还在等 session.updated，不是已切走
        # 握手期间再来一条旧响应收尾：状态不动
        sent.clear()
        await self._response_done(vs)
        self.assertEqual(sent, [])
        self.assertEqual(vs.camera_stage, 'awaiting_manual')
        # 确认 manual、送帧之后（还没 committed）再来旧响应收尾：状态仍不动
        await self._session_updated(vs)
        sent.clear()
        await self._response_done(vs)
        self.assertEqual(sent, [])
        self.assertEqual(vs.camera_stage, 'committing')
        self.assertTrue(vs.capture_pause)

    async def test_committed_without_camera_is_ignored(self):
        vs, sent = await self._session()
        await self._committed(vs)
        self.assertEqual(sent, [])
        self.assertIsNone(vs.camera_stage)

    async def test_session_updated_ignored_outside_camera_states(self):
        vs, sent = await self._session()
        await self._session_updated(vs)
        self.assertEqual(sent, [])
        self.assertIsNone(vs.camera_stage)
        await self._tool_call(vs)  # armed
        sent.clear()
        await self._session_updated(vs)  # 还没发 manual 的 session.update，不该被它推进
        self.assertEqual(sent, [])
        self.assertEqual(vs.camera_stage, 'armed')
        self.assertTrue(vs.capture_pause)

    async def test_error_during_camera_turn_ends_session_and_releases_uplink(self):
        # 摄像头回合里出错：清状态、放开上行，并让上层关会话（end_session）回本地 VAD——
        # 别复用带旧图的上下文，也别把会话留在 manual。
        vs, sent = await self._session()
        await self._tool_call(vs)
        await self._response_done(vs)
        sent.clear()
        action = await vs.handle_event({'type': 'error', 'error': {'message': 'boom'}})
        self.assertEqual(action['action'], 'error')
        self.assertTrue(action.get('end_session'))
        self.assertEqual(sent, [])
        self.assertFalse(vs.capture_pause)
        self.assertIsNone(vs.camera_stage)
        # 出错后迟到的 session.updated 不再影响状态
        await self._session_updated(vs)
        self.assertEqual(sent, [])

    async def test_error_while_responding_also_ends_session(self):
        vs, sent = await self._session()
        await self._to_responding(vs)
        sent.clear()
        action = await vs.handle_event({'type': 'error', 'error': {'message': 'boom'}})
        self.assertTrue(action.get('end_session'))
        self.assertFalse(vs.capture_pause)
        self.assertIsNone(vs.camera_stage)
        self.assertEqual(sent, [])

    async def test_error_outside_camera_turn_keeps_session(self):
        vs, sent = await self._session()
        action = await vs.handle_event({'type': 'error', 'error': {'message': 'boom'}})
        self.assertEqual(action['action'], 'error')
        self.assertNotIn('end_session', action)
        self.assertEqual(sent, [])

    async def test_raw_base64_still_sent_as_image_buffer(self):
        vs, sent = await self._session(image='AAAA')  # 裸 b64，无 data URL 前缀
        await self._tool_call(vs)
        sent.clear()
        await self._response_done(vs)
        await self._session_updated(vs)
        img_ev = next(e for e in sent if e['type'] == 'input_image_buffer.append')
        self.assertEqual(img_ev['image'], 'AAAA')

    async def test_camera_turn_does_not_run_no_tool_fallback(self):
        # 视觉回复这一轮没调工具，不能拿用户原话（「看见什么」类指令）去补执行运动。
        vs, sent = await self._session()
        vs.last_user_text = '前进'
        await self._to_responding(vs)
        sent.clear()
        action = await self._response_done(vs)
        self.assertEqual(action['action'], 'camera_end')
        self.assertEqual(sent, [])
        self.assertEqual(vs.executed[-1]['name'], 'duck_camera')
        self.assertEqual(len(vs.executed), 1)
        self.assertIsNone(vs.camera_stage)


class JpegEncodeTests(unittest.TestCase):
    def test_scaled_keeps_aspect_and_makes_even(self):
        self.assertEqual(vc._scaled(720, 1280, 1280), (720, 1280))  # 不放大
        self.assertEqual(vc._scaled(720, 1280, 640), (360, 640))    # 480p 档等比

    def test_to_jpeg_stops_at_first_under_limit(self):
        calls = []

        def fake(png, w, h, q):
            calls.append((w, h, q))
            size = 200 if q == 75 else 50
            return vc.JPEG_HEAD + b'\x00' * size + vc.JPEG_TAIL

        with mock.patch.object(vc, '_gst_jpeg', side_effect=fake):
            out = vc.to_jpeg(PNG_720, max_bytes=100)
        # 直接从 480p(360x640) q75 起步：首档超限，第二档（q60）够小就停；不再先转 720p 白烧时间
        self.assertEqual(calls, [(360, 640, 75), (360, 640, 60)])
        self.assertEqual(len(out), 54)

    def test_to_jpeg_first_try_is_480p_q75(self):
        # 真机实测 360x640 q75 ≈112KB ≤190KB：一次 gst-launch 就够，别再多转三档。
        self.assertEqual(vc.JPEG_LADDER[0], (640, 75))
        calls = []

        def fake(png, w, h, q):
            calls.append((w, h, q))
            return vc.JPEG_HEAD + b'\x00' * 100000 + vc.JPEG_TAIL

        with mock.patch.object(vc, '_gst_jpeg', side_effect=fake):
            vc.to_jpeg(PNG_720, max_bytes=vc.JPEG_MAX_BYTES)
        self.assertEqual(calls, [(360, 640, 75)])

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
