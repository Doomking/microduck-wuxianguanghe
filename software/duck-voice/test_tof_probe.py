"""tof_probe 纯函数（分区建议/网格渲染）单测——不连 tofd，开发机可跑。"""
import unittest

from tof_probe import grid, recommend


class RecommendTests(unittest.TestCase):
    def test_none_when_nothing_flagged(self):
        self.assertIsNone(recommend(set()))

    def test_center_2x2_hand_matches_shipped_defaults(self):
        """手挡住中心 2×2 → 建议正好等于代码里的默认分区（说明默认值站得住）。"""
        rec = recommend({27, 28, 35, 36})
        self.assertEqual(rec['front'], [27, 28, 35, 36])
        self.assertEqual(rec['ring'], [18, 19, 20, 21, 26, 29, 34, 37, 42, 43, 44, 45])
        self.assertEqual(rec['centroid'], '第4行第4列')

    def test_off_center_hand_shifts_window(self):
        rec = recommend({8, 9, 16, 17})   # 左上 2×2
        self.assertEqual(rec['front'], [8, 9, 16, 17])
        self.assertIn(0, rec['ring'])     # 邻域跟着上移到第 1 行
        self.assertNotIn(43, rec['ring'])  # 不会跑到第 6 行

    def test_single_zone_still_works(self):
        rec = recommend({44})
        self.assertEqual(rec['front'], [44])
        self.assertEqual(len(rec['ring']), 15)   # 4×4=16 减中心


class GridTests(unittest.TestCase):
    def test_labels_invalid_placeholder_and_flag(self):
        baseline = [0, 500, 500, 500, 500, 500, 500, 30] + [500] * 56
        out = grid(baseline, [0] * 64, {27})     # 当前帧全无效 → 回落基线显示
        lines = out.splitlines()
        self.assertEqual(len(lines), 9)          # 表头 + 8 行
        self.assertIn('列8', lines[0])
        self.assertIn('行8', lines[8])
        self.assertIn('  --  ', lines[1])        # 基线里无效的第 1 列/第 8 列显示 --
        self.assertIn('*  500', lines[4])        # 凸出格标 *（当前无效时用基线值）

    def test_live_value_beats_baseline(self):
        out = grid([500] * 64, [200] * 8 + [500] * 56, set())
        self.assertIn('  200', out.splitlines()[1])


if __name__ == '__main__':
    unittest.main()
