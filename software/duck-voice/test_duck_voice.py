"""Pure logic of the end-to-end voice bridge: routing, phrases, arbitration, protocol."""
import json
import tempfile
import unittest
from pathlib import Path

import duck_voice as dv


class RoutingTests(unittest.TestCase):
    def test_motion_tool_uses_fixed_phrase(self):
        r = dv.route_response([{'name': 'duck_move', 'arguments': {'vx': 0.1}}])
        self.assertEqual(r['mode'], 'fixed')
        self.assertEqual(r['phrase'], '前进了')
        self.assertTrue(r['motion'])

    def test_conversation_uses_model_audio(self):
        r = dv.route_response([])
        self.assertEqual(r['mode'], 'model')
        self.assertIsNone(r['phrase'])
        r2 = dv.route_response([{'name': 'duck_camera', 'arguments': {}}])
        self.assertEqual(r2['mode'], 'model')

    def test_fixed_disabled_falls_back_to_model(self):
        r = dv.route_response([{'name': 'duck_stand'}], fixed_phrase_enabled=False)
        self.assertEqual(r['mode'], 'model')
        self.assertTrue(r['motion'])

    def test_phrase_mapping(self):
        self.assertEqual(dv.fixed_phrase_for('duck_step', {'direction': 'backward'}), '后退了')
        self.assertEqual(dv.fixed_phrase_for('duck_move', {'vy': 0.1}), '左移了')
        self.assertEqual(dv.fixed_phrase_for('duck_move', {'vyaw': 0.5}), '转向了')
        self.assertEqual(dv.fixed_phrase_for('duck_relax', {}), '已卸力')
        self.assertEqual(dv.fixed_phrase_for('duck_shutdown', {}), '即将关机')
        self.assertIsNone(dv.fixed_phrase_for('duck_sound', {'tag': 'chirp'}))


class ArbitrationTests(unittest.TestCase):
    def test_idle_connected_not_active(self):
        self.assertFalse(dv.pad_active({}, {'lx': 0, 'ly': 0}, 100.0, 200.0, 1.0))

    def test_button_pressed_active(self):
        self.assertTrue(dv.pad_active({'a': True}, {}, None, 200.0, 1.0))

    def test_stick_beyond_deadzone_active(self):
        self.assertTrue(dv.pad_active({}, {'lx': 0.5, 'ly': 0}, None, 200.0, 1.0))

    def test_recent_activity_active(self):
        self.assertTrue(dv.pad_active({}, {}, 199.5, 200.0, 1.0))
        self.assertFalse(dv.pad_active({}, {}, 198.0, 200.0, 1.0))


class ProtocolTests(unittest.TestCase):
    def test_realtime_url_appends_model(self):
        self.assertEqual(dv.realtime_url('wss://x/api-ws/v1/realtime', 'm'),
                         'wss://x/api-ws/v1/realtime?model=m')
        self.assertEqual(dv.realtime_url('wss://x/realtime?a=1', 'm'), 'wss://x/realtime?a=1&model=m')

    def test_session_update_vad_and_manual(self):
        vad = dv.session_update({'mode': 'vad', 'voice': 'Tina', 'system_prompt': 'hi'}, [{'name': 'duck_stand'}])
        # VAD 连续对话：threshold 0.1＋900ms 静音收句（threshold=0.0 太敏感，真机把一句话切碎成多个 speech_started）。
        self.assertEqual(vad['session']['turn_detection'], {'type': 'server_vad', 'threshold': 0.1, 'silence_duration_ms': 900})
        self.assertEqual(vad['session']['modalities'], ['text', 'audio'])
        self.assertIn('运动指令硬规则', vad['session']['instructions'])
        self.assertIn('看画面硬规则', vad['session']['instructions'])
        # 视觉触发不是固定口令：多种问法都要覆盖（用户实测会换着说）。
        for phrase in ('你看到什么', '你看到了什么', '你前面是什么', '当前的画面是什么', '画面里有什么'):
            self.assertIn(phrase, vad['session']['instructions'])
        self.assertIn('声音与音量硬规则', vad['session']['instructions'])
        self.assertIn('duck_volume', vad['session']['instructions'])
        self.assertIn('叫一声', vad['session']['instructions'])
        self.assertIn('喊一声', vad['session']['instructions'])
        self.assertTrue(vad['session']['instructions'].startswith('hi'))
        manual = dv.session_update({'mode': 'manual'}, [])
        self.assertIsNone(manual['session']['turn_detection'])

    def test_tool_result_item(self):
        item = dv.tool_result_item('call_1', {'accepted': True})
        self.assertEqual(item['item']['call_id'], 'call_1')
        self.assertEqual(item['item']['type'], 'function_call_output')
        self.assertEqual(json.loads(item['item']['output']), {'accepted': True})

    def test_image_append_strips_data_url(self):
        ev = dv.image_append('data:image/jpeg;base64,AAAA')
        self.assertEqual(ev, {'type': 'input_image_buffer.append', 'image': 'AAAA'})
        self.assertEqual(dv.image_append('AAAA')['image'], 'AAAA')  # 裸 base64 原样
        self.assertGreater(len(dv.CAMERA_SILENCE_PCM_B64), 0)

    def test_handle_event_tool_and_audio(self):
        s = dv.RealtimeSession({'base_url': 'wss://x', 'model': 'm', 'api_key': 'k'}, [], None, None)
        ev = s.handle_event({'type': 'response.function_call_arguments.done', 'call_id': 'c',
                             'name': 'duck_stand', 'arguments': '{}'})
        self.assertEqual(ev['action'], 'execute_tool')
        self.assertEqual(ev['name'], 'duck_stand')
        audio = s.handle_event({'type': 'response.audio.delta', 'delta': 'AAA'})
        self.assertEqual(audio['action'], 'play_audio')
        self.assertEqual(s.headers['Authorization'], 'Bearer k')


class ConfigTests(unittest.TestCase):
    def test_load_config_picks_current(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / 'voice-realtime.json'
            p.write_text(json.dumps({'current_id': 'b', 'connections': [
                {'id': 'a', 'model': 'ma'}, {'id': 'b', 'model': 'mb', 'api_key': 'k'}]}))
            cfg = dv.load_config(str(p))
            self.assertEqual(cfg['model'], 'mb')

    def test_load_config_none_when_no_current(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / 'voice-realtime.json'
            p.write_text(json.dumps({'current_id': None, 'connections': []}))
            self.assertIsNone(dv.load_config(str(p)))


if __name__ == '__main__':
    unittest.main()
