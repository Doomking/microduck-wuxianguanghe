"""本地运动意图解析：方向词映射、否定/引用/疑问排除。"""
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


if __name__ == '__main__':
    unittest.main()
