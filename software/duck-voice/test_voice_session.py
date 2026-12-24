"""端到端语音链路仿真：mock 千问 WSS＋假 robot，无真云端/真鸭子验证整条控制流。"""
import asyncio
import time
import unittest

from voice_client import RealtimeClient, VoiceSession
from voice_tools import ToolExecutor
from mock_realtime import MockRealtimeServer, tool_call_event, audio_event
from test_voice_tools import FakeRobot, FakeVolume
from duck_voice import realtime_url


class SessionSim(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.mock = MockRealtimeServer()
        self.port = await self.mock.start()
        # 建会话脚本：session.update → session.updated。
        self.mock.on('session.update', [{'type': 'session.updated'}])
        self.robot = FakeRobot()
        self.phrases, self.audio = [], []
        self.config = {'base_url': f'ws://127.0.0.1:{self.port}', 'model': 'mock', 'api_key': 'k',
                       'mode': 'vad', 'voice': 'Tina', 'system_prompt': 'hi', 'fixed_phrase': True}

    async def asyncTearDown(self):
        await self.mock.stop()

    async def wait_type(self, t, timeout=1.0):
        # 等 mock 服务端任务处理完某类客户端消息（send 与服务端处理是异步竞态）。
        deadline = time.monotonic() + timeout
        while t not in self.mock.types():
            if time.monotonic() > deadline:
                break
            await asyncio.sleep(0.01)

    def make_session(self, pad_state=None, avoidance=None, volume=None):
        url = realtime_url(self.config['base_url'], self.config['model'])
        client = RealtimeClient(url, {'Authorization': 'Bearer k'})
        ex = ToolExecutor(self.robot, pad_state=pad_state, avoidance=avoidance, volume=volume)
        return VoiceSession(client, ex, self.config, self.audio.append, self.phrases.append,
                            tools=[{'name': 'duck_move'}])

    async def test_setup_sends_session_update(self):
        s = self.make_session()
        await s.setup()
        self.assertIn('session.update', self.mock.types())
        upd = [e for e in self.mock.received if e['type'] == 'session.update'][0]
        self.assertEqual(upd['session']['voice'], 'Tina')
        self.assertTrue(upd['session']['instructions'].startswith('hi'))
        self.assertIn('运动指令硬规则', upd['session']['instructions'])
        self.assertEqual(upd['session']['turn_detection'], {'type': 'server_vad', 'threshold': 0.1, 'silence_duration_ms': 900})
        await s.client.close()

    async def test_motion_tool_fixed_phrase_suppresses_model_audio(self):
        # 前进→执行 robot.move→播「前进了」，不回 response.create（抑制模型自由音频）。
        self.mock.on('input_audio_buffer.append', [tool_call_event('c1', 'duck_move', {'vx': 0.1})])
        s = self.make_session(pad_state=lambda: ({}, {'lx': 0, 'ly': 0}, None))
        await s.setup()
        await s.send_audio('AAAA')
        action = await s.handle_event(await s.client.recv())
        self.assertEqual(action['action'], 'fixed_phrase')
        self.assertEqual(action['phrase'], '前进了')
        self.assertEqual(self.phrases, ['前进了'])
        self.assertIn('robot.move', self.robot.methods())
        await self.wait_type('conversation.item.create')
        self.assertIn('conversation.item.create', self.mock.types())  # 工具结果回了模型
        self.assertNotIn('response.create', self.mock.types())        # 没让模型发声
        await s.client.close()

    async def test_bad_move_args_falls_back_to_text_intent(self):
        # 参数解析失败但最近原话是「前进」→ 本地兜底直接执行 duck_move，不再让模型重试。
        s = self.make_session()
        await s.setup()
        s.last_user_text = '前进'
        ev = {'type': 'response.function_call_arguments.done', 'name': 'duck_move',
              'call_id': 'c1', 'arguments': '{bad'}
        action = await s.handle_event(ev)
        self.assertIn(action['action'], ('fixed_phrase', 'model_response'))
        self.assertTrue(action['result']['accepted'])
        self.assertIn('robot.move', self.robot.methods())
        await s.client.close()

    async def test_no_tool_response_done_executes_intent(self):
        # 模型整轮没调工具，response.done 时按原话「前进」本地执行。
        s = self.make_session()
        await s.setup()
        s.last_user_text = '前进'
        action = await s.handle_event({'type': 'response.done'})
        self.assertIn(action['action'], ('fixed_phrase', 'model_response'))
        self.assertTrue(action['result']['accepted'])
        self.assertIn('robot.move', self.robot.methods())
        await s.client.close()

    async def test_bad_tool_arguments_does_not_crash(self):
        # 模型返回非法 JSON 参数 → 回错误结果让模型重试，不崩会话、不动电机。
        s = self.make_session()
        await s.setup()
        ev = {'type': 'response.function_call_arguments.done', 'name': 'duck_move',
              'call_id': 'c1', 'arguments': '{bad json'}
        action = await s.handle_event(ev)
        self.assertEqual(action['action'], 'model_response')
        self.assertFalse(action['result']['accepted'])
        self.assertNotIn('robot.move', self.robot.methods())
        await self.wait_type('response.create')
        self.assertIn('response.create', self.mock.types())
        await s.client.close()

    async def test_conversation_plays_model_audio(self):
        self.mock.on('input_audio_buffer.append', [audio_event('BBBB')])
        s = self.make_session()
        await s.setup()
        await s.send_audio('AAAA')
        action = await s.handle_event(await s.client.recv())
        self.assertEqual(action['action'], 'play_audio')
        self.assertEqual(self.audio, ['BBBB'])
        await s.client.close()

    async def test_active_pad_yields_and_lets_model_speak(self):
        # 手柄活跃→运动让位→不播「前进了」、不发 robot.move，让模型解释。
        self.mock.on('input_audio_buffer.append', [tool_call_event('c1', 'duck_move', {'vx': 0.1})])
        s = self.make_session(pad_state=lambda: ({'a': True}, {}, 0.0))
        await s.setup()
        await s.send_audio('AAAA')
        action = await s.handle_event(await s.client.recv())
        self.assertEqual(action['action'], 'model_response')
        self.assertTrue(action['result']['yielded'])
        self.assertEqual(self.phrases, [])
        self.assertNotIn('robot.move', self.robot.methods())
        await self.wait_type('response.create')
        self.assertIn('response.create', self.mock.types())
        await s.client.close()

    async def test_avoidance_vetoes_voice_motion(self):
        # 语音「前进」但前方障碍 → 避障否决 → 不播「前进了」、不动，让模型解释。
        self.mock.on('input_audio_buffer.append', [tool_call_event('c1', 'duck_move', {'vx': 0.1})])
        s = self.make_session(avoidance=lambda: {'action': 'stop', 'reason': '前方障碍'})
        await s.setup()
        await s.send_audio('AAAA')
        action = await s.handle_event(await s.client.recv())
        self.assertEqual(action['action'], 'model_response')
        self.assertTrue(action['result']['avoided'])
        self.assertEqual(self.phrases, [])
        self.assertNotIn('robot.move', self.robot.methods())
        await s.client.close()

    async def say(self, session, text):
        # 喂一句用户原话转写（确认票的来源）。
        return await session.handle_event({
            'type': 'conversation.item.input_audio_transcription.completed',
            'transcript': text})

    async def test_relax_fixed_phrase_with_readback(self):
        self.mock.on('input_audio_buffer.append', [tool_call_event('c1', 'duck_relax', {})])
        s = self.make_session()
        await s.setup()
        await self.say(s, '确认卸力')
        await s.send_audio('AAAA')
        action = await s.handle_event(await s.client.recv())
        self.assertEqual(action['phrase'], '已卸力')
        self.assertIn('robot.relax', self.robot.methods())
        await s.client.close()

    async def test_shutdown_needs_exact_confirm_phrase(self):
        self.mock.on('input_audio_buffer.append', [tool_call_event('c1', 'duck_shutdown', {})])
        s = self.make_session()
        await s.setup()
        await self.say(s, '鸭鸭，确认关机。')
        await s.send_audio('AAAA')
        action = await s.handle_event(await s.client.recv())
        self.assertEqual(action['phrase'], '即将关机')
        self.assertIn('robot.shutdown', self.robot.methods())
        await s.client.close()

    async def test_dangerous_tool_rejected_without_confirmation(self):
        # 只说「卸力」没说「确认卸力」：模型调了也被本地拒绝，executor 根本不跑。
        for said in ('卸力', '确认', '好', '确定', '确认一下', '不要卸力', '确认卸力吗'):
            self.robot = FakeRobot()
            self.mock.received.clear()
            s = self.make_session()
            await s.setup()
            await self.say(s, said)
            ev = {'type': 'response.function_call_arguments.done', 'name': 'duck_relax',
                  'call_id': 'c1', 'arguments': '{}'}
            action = await s.handle_event(ev)
            self.assertEqual(action['action'], 'model_response', said)
            self.assertFalse(action['result']['accepted'], said)
            self.assertTrue(action['result']['needs_confirmation'], said)
            self.assertNotIn('robot.relax', self.robot.methods(), said)
            await s.client.close()

    async def test_shutdown_rejected_when_only_relax_confirmed(self):
        # 票绑定具体工具：确认了卸力，不能拿去关机。
        self.mock.on('input_audio_buffer.append', [tool_call_event('c1', 'duck_shutdown', {})])
        s = self.make_session()
        await s.setup()
        await self.say(s, '确认卸力')
        await s.send_audio('AAAA')
        action = await s.handle_event(await s.client.recv())
        self.assertFalse(action['result']['accepted'])
        self.assertNotIn('robot.shutdown', self.robot.methods())
        await s.client.close()

    async def test_confirm_ticket_is_single_use(self):
        s = self.make_session()
        await s.setup()
        await self.say(s, '确认卸力')
        first = await s.handle_event({'type': 'response.function_call_arguments.done',
                                      'name': 'duck_relax', 'call_id': 'c1', 'arguments': '{}'})
        self.assertTrue(first['result']['accepted'])
        second = await s.handle_event({'type': 'response.function_call_arguments.done',
                                       'name': 'duck_relax', 'call_id': 'c2', 'arguments': '{}'})
        self.assertFalse(second['result']['accepted'])
        self.assertEqual(self.robot.methods().count('robot.relax'), 1)
        await s.client.close()

    async def test_confirm_ticket_cleared_by_next_user_sentence(self):
        s = self.make_session()
        await s.setup()
        await self.say(s, '确认卸力')
        await self.say(s, '等一下，今天天气怎么样')
        action = await s.handle_event({'type': 'response.function_call_arguments.done',
                                       'name': 'duck_relax', 'call_id': 'c1', 'arguments': '{}'})
        self.assertFalse(action['result']['accepted'])
        self.assertNotIn('robot.relax', self.robot.methods())
        await s.client.close()

    async def test_confirm_ticket_expires(self):
        from voice_confirm import ConfirmationGate
        clock = [100.0]
        gate = ConfirmationGate(ttl=20.0, clock=lambda: clock[0])
        s = self.make_session()
        s.confirm_gate = gate
        await s.setup()
        await self.say(s, '确认卸力')
        clock[0] = 121.0
        action = await s.handle_event({'type': 'response.function_call_arguments.done',
                                       'name': 'duck_relax', 'call_id': 'c1', 'arguments': '{}'})
        self.assertFalse(action['result']['accepted'])
        self.assertNotIn('robot.relax', self.robot.methods())
        await s.client.close()

    async def test_local_fallback_confirms_only_exact_phrase(self):
        # 模型没调工具，用户说了「确认卸力」→ 本地兜底执行；说「卸力」→ 不执行。
        s = self.make_session()
        await s.setup()
        await self.say(s, '确认卸力')
        action = await s.handle_event({'type': 'response.done'})
        self.assertEqual(action['phrase'], '已卸力')
        self.assertIn('robot.relax', self.robot.methods())
        await s.client.close()

        self.robot = FakeRobot()
        s2 = self.make_session()
        await s2.setup()
        await self.say(s2, '卸力')
        action = await s2.handle_event({'type': 'response.done'})
        self.assertEqual(action['action'], 'none')
        self.assertNotIn('robot.relax', self.robot.methods())
        await s2.client.close()


    async def test_sound_tool_is_silent_once_with_mute_window(self):
        # 「叫一声」→ 只响一次，返回静音窗口，不发 response.create（不让模型说话盖住叫声）。
        self.mock.on('input_audio_buffer.append', [tool_call_event('c1', 'duck_sound', {'tag': 'chirp'})])
        s = self.make_session()
        await s.setup()
        await s.send_audio('AAAA')
        action = await s.handle_event(await s.client.recv())
        self.assertEqual(action['action'], 'silent_action')
        self.assertEqual(action['result']['tag'], 'chirp')
        self.assertGreater(action['mute_s'], 0.4)
        self.assertEqual(self.robot.methods().count('robot.sound'), 1)
        await self.wait_type('conversation.item.create')
        await asyncio.sleep(0.02)
        self.assertNotIn('response.create', self.mock.types())  # 不再让模型出声
        await s.client.close()

    async def test_sound_failure_lets_model_explain(self):
        self.robot.responses['robot.sound'] = {'accepted': False, 'reason': '声卡忙'}
        self.mock.on('input_audio_buffer.append', [tool_call_event('c1', 'duck_sound', {'tag': 'alarm'})])
        s = self.make_session()
        await s.setup()
        await s.send_audio('AAAA')
        action = await s.handle_event(await s.client.recv())
        self.assertEqual(action['action'], 'model_response')
        self.assertFalse(action['result']['accepted'])
        self.assertIn('声卡忙', action['result']['reason'])
        await self.wait_type('response.create')
        self.assertIn('response.create', self.mock.types())
        await s.client.close()

    async def test_no_tool_sound_intent_runs_once_silently(self):
        # 模型没调工具但用户说了「叫一声」→ 本地兜底只叫一次，不发模型回复。
        s = self.make_session()
        await s.setup()
        s.last_user_text = '叫一声'
        action = await s.handle_event({'type': 'response.done'})
        self.assertEqual(action['action'], 'silent_action')
        self.assertEqual(self.robot.methods().count('robot.sound'), 1)
        await asyncio.sleep(0.02)
        self.assertNotIn('response.create', self.mock.types())
        await s.client.close()

    async def test_volume_tool_executes_and_lets_model_confirm(self):
        vol = FakeVolume({'accepted': True, 'action': 'set', 'level': 42})
        self.mock.on('input_audio_buffer.append', [tool_call_event('c1', 'duck_volume', {'action': 'set', 'level': 42})])
        s = self.make_session(volume=vol)
        await s.setup()
        await s.send_audio('AAAA')
        action = await s.handle_event(await s.client.recv())
        self.assertEqual(vol.calls, [('set', 42)])
        self.assertEqual(action['action'], 'model_response')
        self.assertTrue(action['result']['accepted'])
        await self.wait_type('response.create')
        self.assertIn('response.create', self.mock.types())
        await s.client.close()


if __name__ == '__main__':
    unittest.main()
