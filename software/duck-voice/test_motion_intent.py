"""本地意图解析：方向/音量/叫声映射，否定/引用/疑问排除。"""
import unittest

from motion_intent import from_text


class MotionIntentTests(unittest.TestCase):
    def test_forward_default(self):
        tool, params = from_text('前进')
        self.assertEqual(tool, 'duck_move')
        self.assertEqual(params['vx'], 0.15)
        self.assertEqual(params['seconds'], 5)

    def test_turn_left(self):
        tool, params = from_text('左转')
        self.assertEqual(tool, 'duck_move')
        self.assertEqual(params['vyaw'], 0.6)
        self.assertEqual(params['vx'], 0)

    def test_sit_and_stand(self):
        self.assertEqual(from_text('坐下')[0], 'duck_sit')
        self.assertEqual(from_text('站起来')[0], 'duck_stand')

    def test_negative_ignored(self):
        self.assertIsNone(from_text('不要前进'))
        # 明确否定需排除
    def test_quoted_ignored(self):
        self.assertIsNone(from_text('他说前进'))

    def test_non_command_none(self):
        self.assertIsNone(from_text('今天天气怎么样'))
        self.assertIsNone(from_text(''))


class VolumeIntentTests(unittest.TestCase):
    def test_set_volume_variants(self):
        for text in ('音量调到 50', '把音量调到50%', '声音 30', '音量设置为88％'):
            tool, params = from_text(text)
            self.assertEqual(tool, 'duck_volume', text)
            self.assertEqual(params['action'], 'set', text)
        self.assertEqual(from_text('音量调到 50')[1]['level'], 50)
        self.assertEqual(from_text('声音 30')[1]['level'], 30)
        self.assertEqual(from_text('把音量调到50%')[1]['level'], 50)

    def test_up_down_and_mute(self):
        self.assertEqual(from_text('大声一点'), ('duck_volume', {'action': 'up'}))
        self.assertEqual(from_text('音量调大'), ('duck_volume', {'action': 'up'}))
        self.assertEqual(from_text('大点声'), ('duck_volume', {'action': 'up'}))
        self.assertEqual(from_text('小声一点'), ('duck_volume', {'action': 'down'}))
        self.assertEqual(from_text('音量调小'), ('duck_volume', {'action': 'down'}))
        self.assertEqual(from_text('静音'), ('duck_volume', {'action': 'mute'}))
        self.assertEqual(from_text('取消静音'), ('duck_volume', {'action': 'unmute'}))
        self.assertEqual(from_text('恢复声音'), ('duck_volume', {'action': 'unmute'}))

    def test_volume_out_of_range_or_question_ignored(self):
        self.assertIsNone(from_text('音量调到 120'))
        self.assertIsNone(from_text('音量是多少'))
        self.assertIsNone(from_text('要不要静音'))
        self.assertIsNone(from_text('别大声一点'))
        self.assertIsNone(from_text('“静音”'))


class SoundIntentTests(unittest.TestCase):
    def test_chirp_and_alarm(self):
        self.assertEqual(from_text('叫一声'), ('duck_sound', {'tag': 'chirp'}))
        self.assertEqual(from_text('叫一下'), ('duck_sound', {'tag': 'chirp'}))
        self.assertEqual(from_text('喊一声'), ('duck_sound', {'tag': 'alarm'}))
        self.assertEqual(from_text('大喊一声'), ('duck_sound', {'tag': 'alarm'}))
        # 「大叫一声」也含「叫一声」，必须归到 alarm 而不是 chirp。
        self.assertEqual(from_text('大叫一声'), ('duck_sound', {'tag': 'alarm'}))

    def test_sound_negative_or_question_ignored(self):
        self.assertIsNone(from_text('别叫一声'))
        self.assertIsNone(from_text('要不要叫一声'))
        self.assertIsNone(from_text('为什么大叫'))


if __name__ == '__main__':
    unittest.main()
