"""Private end-to-end voice drafts survive restart without exposing credentials."""
import json
import os
import tempfile
import unittest
from pathlib import Path

from studio.voice_realtime import VoiceRealtime, VoiceError, QWEN_WSS


class VoiceRealtimeTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / 'voice-realtime.json'
        self.store = VoiceRealtime(self.tmp.name)

    def save(self, **values):
        return self.store.save({'name': '千问草稿', 'provider': 'qwen_omni_realtime',
            'base_url': QWEN_WSS, 'model': '', 'auth_mode': 'bearer', **values})

    def test_read_does_not_create_personal_configuration(self):
        self.assertEqual(self.store.view()['connections'], [])
        self.assertFalse(self.path.exists())

    def test_draft_secret_restart_selection_and_delete(self):
        item = self.save(api_key='private-key-123')
        self.assertEqual(item['missing'], ['model'])
        self.assertNotIn('private-key-123', json.dumps(self.store.view()))
        with self.assertRaises(VoiceError):
            self.store.select(item['id'])
        item = self.save(id=item['id'], model='qwen3.8-omni-flash-realtime')
        self.store.select(item['id'])
        restart = VoiceRealtime(self.tmp.name)
        self.assertEqual(restart.view()['current_id'], item['id'])
        self.assertEqual(restart.private(item['id'], item['revision'])[0]['api_key'], 'private-key-123')
        if os.name != 'nt':
            self.assertEqual(self.path.stat().st_mode & 0o777, 0o600)
        restart.delete(item['id'])
        self.assertIsNone(restart.view()['current_id'])

    def test_blank_key_keeps_only_same_destination_and_explicit_clear_works(self):
        item = self.save(model='m', api_key='private-key-123')
        same = self.save(id=item['id'], model='m', api_key='')
        self.assertTrue(same['key_configured'])
        changed = self.save(id=item['id'], model='m', base_url='wss://other.example/api-ws/v1/realtime')
        self.assertFalse(changed['key_configured'])
        self.assertIn('api_key', changed['missing'])
        cleared = self.save(id=item['id'], clear_key=True)
        self.assertFalse(cleared['key_configured'])

    def test_short_key_does_not_rewrite_schema_or_identifiers(self):
        item = self.save(model='model', api_key='model')
        self.assertEqual(item['model'], '[已隐藏]')
        self.assertEqual(item['provider'], 'qwen_omni_realtime')
        self.assertEqual(len(item['id']), 24)
        self.store.select(item['id'])
        state = self.store.view()
        self.assertEqual(state['current_id'], item['id'])
        self.assertIn('model', state['connections'][0])

    def test_wss_url_scheme_query_and_private_state_are_strict(self):
        for url in (None, False, 123, 'https://example.com', 'wss://example.com?',
                    'wss://example.com#', 'ws://example.com', 'wss://user:pw@example.com'):
            with self.subTest(url=url), self.assertRaises(VoiceError):
                self.save(base_url=url)
        local = self.save(base_url='ws://127.0.0.1:9000/realtime')
        self.assertEqual(local['base_url'], 'ws://127.0.0.1:9000/realtime')
        self.path.write_text(json.dumps({'version': 1, 'generation': 0, 'current_id': None,
            'connections': [{'id': 'x' * 24}]}))
        original = self.path.read_bytes()
        with self.assertRaises(VoiceError):
            self.store.view()
        self.assertEqual(self.path.read_bytes(), original)

    def test_defaults_applied(self):
        item = self.save(model='m')
        self.assertEqual(item['mode'], 'vad')
        self.assertTrue(item['wake_enabled'])
        self.assertEqual(item['wake_word'], '鸭鸭')
        self.assertTrue(item['fixed_phrase'])
        self.assertEqual(item['voice'], 'Tina')
        self.assertEqual(item['idle_close_s'], 30.0)
        self.assertEqual(item['pad_active_window_s'], 1.0)
        self.assertEqual(item['denoise'], 'high')
        self.assertEqual(item['gate'], 'vad')

    def test_field_validation(self):
        for bad in ({'mode': 'push'}, {'wake_sensitivity': 1.5}, {'idle_close_s': 1},
                    {'pad_active_window_s': 9}, {'wake_enabled': 'yes'}, {'fixed_phrase': 1},
                    {'provider': 'openai'}, {'auth_mode': 'basic'}, {'denoise': 'bogus'}, {'gate': 'push'}):
            with self.subTest(bad=bad), self.assertRaises(VoiceError):
                self.save(model='m', **bad)

    def test_generic_realtime_provider_free_url(self):
        # 通用兼容类型：地址自由填、不预填千问；缺地址则 missing 含 base_url。
        item = self.save(provider='openai_realtime_compatible', base_url='wss://my.example/realtime', model='m')
        self.assertEqual(item['provider'], 'openai_realtime_compatible')
        self.assertEqual(item['base_url'], 'wss://my.example/realtime')
        blank = self.save(provider='openai_realtime_compatible', base_url='', model='m')
        self.assertIn('base_url', blank['missing'])

    def test_private_stale_revision_refused(self):
        item = self.save(model='m', api_key='k')
        with self.assertRaises(VoiceError):
            self.store.private(item['id'], item['revision'] + 1)

    def test_legacy_record_missing_new_fields_uses_defaults(self):
        # 老 Studio 存的条目没有后来新增的 denoise/gate：读取时按默认值补齐，不静默清空。
        legacy = {'id': 'a' * 24, 'revision': 1, 'name': '千问实时语音', 'provider': 'qwen_omni_realtime',
                  'base_url': QWEN_WSS, 'model': 'qwen3.8-omni-flash-realtime', 'auth_mode': 'bearer',
                  'api_key': 'legacy-secret', 'system_prompt': '', 'voice': 'Tina', 'mode': 'vad',
                  'wake_enabled': False, 'wake_word': '大嘴鸭', 'wake_sensitivity': 0.6,
                  'idle_close_s': 30.0, 'pad_active_window_s': 1.0, 'fixed_phrase': True}
        self.path.write_text(json.dumps({'version': 1, 'generation': 3, 'current_id': 'a' * 24,
                                         'connections': [legacy]}), encoding='utf-8')
        view = self.store.view()
        self.assertEqual(view['current_id'], 'a' * 24)
        item = view['connections'][0]
        self.assertEqual((item['denoise'], item['gate']), ('high', 'vad'))
        self.assertTrue(item['ready'])
        self.assertEqual(self.store.private('a' * 24, 1)[0]['api_key'], 'legacy-secret')
        # 未知字段仍算损坏，不静默吞掉。
        self.path.write_text(json.dumps({'version': 1, 'generation': 3, 'current_id': 'a' * 24,
                                         'connections': [dict(legacy, surprise=1)]}), encoding='utf-8')
        with self.assertRaises(VoiceError):
            self.store.view()

    def test_system_prompt_and_wake_word_round_trip(self):
        item = self.save(model='m', system_prompt='你是无限光河的鸭子，简洁友好。', wake_word='光河')
        self.assertEqual(item['system_prompt'], '你是无限光河的鸭子，简洁友好。')
        self.assertEqual(item['wake_word'], '光河')


if __name__ == '__main__':
    unittest.main()
