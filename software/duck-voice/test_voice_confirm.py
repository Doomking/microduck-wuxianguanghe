"""危险操作确认门：只认整句「确认卸力」/「确认关机」；票一次性、限时、绑工具。"""
import unittest

import voice_confirm as vc
from motion_intent import from_text


class FakeClock:
    def __init__(self, t=0.0):
        self.t = t

    def __call__(self):
        return self.t


class DangerToolForTests(unittest.TestCase):
    def test_accepts_exact_phrase(self):
        self.assertEqual(vc.danger_tool_for('确认卸力'), 'duck_relax')
        self.assertEqual(vc.danger_tool_for('确认关机'), 'duck_shutdown')

    def test_accepts_wake_prefix_and_punctuation(self):
        self.assertEqual(vc.danger_tool_for('鸭鸭，确认卸力。'), 'duck_relax')
        self.assertEqual(vc.danger_tool_for(' 鸭鸭 确认关机！ '), 'duck_shutdown')
        self.assertEqual(vc.danger_tool_for('鸭鸭，鸭鸭确认卸力'), 'duck_relax')

    def test_rejects_partial_and_filler(self):
        for text in ('卸力', '关机', '确认', '好', '确定', '确认一下', '可以', '是的',
                     '确认卸力吗', '要不要关机', '不要卸力', '别关机', '请确认卸力',
                     '他说确认关机', '确认卸力吧', '我想卸力'):
            self.assertIsNone(vc.danger_tool_for(text), text)

    def test_rejects_garbage_types(self):
        for text in (None, 123, '', '   ', '。。。', '？'):
            self.assertIsNone(vc.danger_tool_for(text), repr(text))


class ConfirmationGateTests(unittest.TestCase):
    def test_ticket_binds_to_tool(self):
        gate = vc.ConfirmationGate(clock=FakeClock())
        self.assertEqual(gate.note_user_text('确认卸力'), 'duck_relax')
        self.assertEqual(gate.pending(), 'duck_relax')
        self.assertFalse(gate.consume('duck_shutdown'))  # 票绑的是 duck_relax
        self.assertTrue(gate.consume('duck_relax'))

    def test_ticket_is_single_use(self):
        gate = vc.ConfirmationGate(clock=FakeClock())
        gate.note_user_text('确认关机')
        self.assertTrue(gate.consume('duck_shutdown'))
        self.assertFalse(gate.consume('duck_shutdown'))
        self.assertIsNone(gate.pending())

    def test_ticket_expires_after_ttl(self):
        clock = FakeClock(100.0)
        gate = vc.ConfirmationGate(ttl=20.0, clock=clock)
        gate.note_user_text('确认卸力')
        clock.t = 119.0
        self.assertEqual(gate.pending(), 'duck_relax')
        clock.t = 121.0
        self.assertIsNone(gate.pending())
        self.assertFalse(gate.consume('duck_relax'))

    def test_new_user_speech_clears_old_ticket(self):
        gate = vc.ConfirmationGate(clock=FakeClock())
        gate.note_user_text('确认卸力')
        gate.note_user_text('今天天气怎么样')
        self.assertIsNone(gate.pending())
        self.assertFalse(gate.consume('duck_relax'))

    def test_empty_transcript_keeps_ticket(self):
        # 空/纯标点是识别不到内容的杂讯，不算一句新话
        gate = vc.ConfirmationGate(clock=FakeClock())
        gate.note_user_text('确认卸力')
        gate.note_user_text('')
        gate.note_user_text('   ')
        gate.note_user_text('。')
        self.assertEqual(gate.pending(), 'duck_relax')

    def test_non_confirm_text_issues_no_ticket(self):
        gate = vc.ConfirmationGate(clock=FakeClock())
        for text in ('卸力', '确认', '好', '确认一下'):
            self.assertIsNone(gate.note_user_text(text))
            self.assertIsNone(gate.pending())

    def test_clear_drops_ticket(self):
        gate = vc.ConfirmationGate(clock=FakeClock())
        gate.note_user_text('确认关机')
        gate.clear()
        self.assertFalse(gate.consume('duck_shutdown'))


class MotionIntentConfirmTests(unittest.TestCase):
    """本地兜底也只认整句确认；普通「卸力/关机」绝不能被兜底执行。"""
    def test_exact_confirm_maps_to_tool(self):
        self.assertEqual(from_text('确认卸力'), ('duck_relax', {}))
        self.assertEqual(from_text('鸭鸭，确认关机。'), ('duck_shutdown', {}))

    def test_plain_words_do_not_map(self):
        for text in ('卸力', '关机', '确认', '好', '确认一下', '不要卸力', '确认卸力吗'):
            self.assertIsNone(from_text(text), text)


if __name__ == '__main__':
    unittest.main()
