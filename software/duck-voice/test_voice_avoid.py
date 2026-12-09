"""本地避障反射：分区「局部凸出」判定＋命令时刻否决＋监督急停，全部仿真验证。

用例里的原始数字来自 2026-12-09 duck-a060 真机（Studio ToF 页，index = 行×8＋列）：
鸭子坐着、前方无物时中心 2×2 是 394~464mm，第 8 列上半恒 32~68mm（脸壳/排线自遮挡），
第 1 列 8 格里 6 格 status=0（无效）。旧版把「正前方」取成第 1 列＋60mm 绝对阈值，
于是「前面明明没东西，它非说有东西、不肯前进」。
"""
import asyncio
import unittest

from voice_avoid import (approaches_front, AvoidanceReflex, AvoidanceSupervisor,
                      BLIND_MM, CONTRAST_MM,
                         DEFAULT_LAYOUT, FRONT_CENTER, NEAR_MM, RING_AROUND_FRONT)

FAR = 2000  # 未指定分区的占位距离（既不算障碍，也不当参照）


def frame(center=None, ring=None, other=FAR, override=None):
    """按默认分区造 64 区距离：center 填中心 2×2，ring 填周围一圈，其余填 other。

    center/ring 给标量表示整片同值，给列表则按分区表顺序逐格填；override 按索引改单格。
    """
    z = [other] * 64
    if center is not None:
        vals = center if isinstance(center, (list, tuple)) else [center] * len(FRONT_CENTER)
        for idx, v in zip(FRONT_CENTER, vals):
            z[idx] = v
    if ring is not None:
        vals = ring if isinstance(ring, (list, tuple)) else [ring] * len(RING_AROUND_FRONT)
        for idx, v in zip(RING_AROUND_FRONT, vals):
            z[idx] = v
    for idx, v in (override or {}).items():
        z[idx] = v
    return z


# 真机帧 B（duck-a060 坐着、前方无物、64 区里 52 格有效；原 status=0 的格子置 0）
FRAME_B = [
    0, 448, 458, 459, 0, 1495, 1468, 32,
    0, 455, 462, 481, 0, 0, 1491, 32,
    487, 467, 448, 472, 499, 472, 474, 55,
    0, 464, 407, 427, 464, 452, 441, 47,
    0, 467, 385, 394, 415, 410, 399, 1469,
    510, 499, 382, 366, 367, 364, 361, 1499,
    0, 534, 387, 349, 348, 338, 350, 0,
    0, 516, 421, 345, 332, 347, 0, 0,
]


class FakeRobot:
    def __init__(self):
        self.calls = []

    async def call(self, method, params=None):
        self.calls.append((method, params or {}))
        return {'accepted': True}

    def methods(self):
        return [m for m, _ in self.calls]


def run(coro):
    return asyncio.run(coro)


class LayoutTests(unittest.TestCase):
    def test_front_is_center_2x2(self):
        self.assertEqual(FRONT_CENTER, [27, 28, 35, 36])

    def test_ring_surrounds_front_without_overlap(self):
        # 4×4 邻域（第 3~6 行 × 第 3~6 列）减中心 = 12 格，且不与中心区重叠
        expected = sorted(set(r * 8 + c for r in (2, 3, 4, 5) for c in (2, 3, 4, 5)) - set(FRONT_CENTER))
        self.assertEqual(sorted(RING_AROUND_FRONT), expected)
        self.assertEqual(len(set(RING_AROUND_FRONT) & set(FRONT_CENTER)), 0)

    def test_defaults_match_constants(self):
        self.assertEqual(DEFAULT_LAYOUT['front'], FRONT_CENTER)
        self.assertEqual(DEFAULT_LAYOUT['ring'], RING_AROUND_FRONT)
        self.assertEqual((NEAR_MM, CONTRAST_MM, BLIND_MM), (350, 100, 100))


class DecisionTests(unittest.TestCase):
    def setUp(self):
        self.r = AvoidanceReflex()

    def test_clear_when_center_far(self):
        self.assertEqual(self.r.decide(frame(center=1200, ring=1500))['action'], 'clear')

    def test_protrusion_stops(self):
        d = self.r.decide(frame(center=150, ring=420))
        self.assertEqual(d['action'], 'stop')
        self.assertEqual((d['source'], d['reason']), ('tof', '正前方障碍'))
        self.assertEqual(d['zone'], 27)   # 中心 4 格里最近的那格
        self.assertEqual((d['mm'], d['contrast']), (150, 270))
        self.assertIn('第4行第4列', d['detail'])
        self.assertIn('凸出270mm', d['detail'])

    def test_zone_label_is_row_major(self):
        d = self.r.decide(frame(center=[600, 120, 130, 800], ring=420))
        self.assertEqual(d['zone'], 35)   # 35 = 第 5 行第 4 列（index=行×8＋列，与 Studio 同序）
        self.assertIn('第5行第4列', d['detail'])

    # ── 真机误报（2026-12-09 duck-a060 静置 820 帧实测 4.8%）──────────
    def test_single_cell_glitch_is_not_an_obstacle(self):
        """中心 4 格里只有一格凭空掉到 157mm、其余仍 672~674mm → 单格串扰，放行。

        旧版取 min() 把这种帧判成障碍，运动否决和行走途中的复查都吃当下这一帧，
        于是「前方明明没东西，它非说有东西、不肯前进」。
        """
        d = self.r.decide(frame(center=[672, 673, 157, 674], ring=653))
        self.assertEqual(d['action'], 'clear')
        self.assertIn('一致3格', d['detail'])
        self.assertIn('中心672mm', d['detail'])   # 代表值 = 第 2 小，不是那个 157

    def test_two_cells_agreeing_close_stops(self):
        """两格一起贴近（250/260）才是真东西：第 2 小=260 → 照常急停，灵敏度没丢。"""
        d = self.r.decide(frame(center=[672, 250, 260, 674], ring=653))
        self.assertEqual((d['action'], d['mm'], d['zone']), ('stop', 260, 35))

    def test_one_valid_cell_is_not_trusted(self):
        """中心只剩 1 格有效：没有交叉验证，宁可不拦（真机 820 帧里有成串的 nf=0/1 帧）。"""
        d = self.r.decide(frame(center=[0, 0, 0, 210], ring=650))
        self.assertEqual(d['action'], 'clear')
        self.assertIn('仅1格有效', d['detail'])

    def test_real_frame_no_obstacle_is_clear(self):
        """真机帧 B 回归：前方无物 → 中心与邻域几乎同距 → 放行。"""
        d = self.r.decide(list(FRAME_B))
        self.assertEqual(d['action'], 'clear')
        # 394 是这帧里最小的一格，可能只是毛刺；代表值取第 2 小 = 415
        self.assertIn('中心415mm', d['detail'])
        self.assertIn('[394, 415, 427, 464]', d['detail'])
        self.assertIn('邻域中位408mm', d['detail'])

    def test_self_occlusion_column_does_not_block_ring_reference(self):
        """第 8 列那种恒 32~55mm 的自遮挡格（帧 A 同位置是 43/58/62/68）不进任何判定区。"""
        d = self.r.decide(list(FRAME_B[:31] + [43, 58, 62, 68] + FRAME_B[35:]))
        self.assertEqual(d['action'], 'clear')

    def test_self_occlusion_inside_center_dropped_as_blind(self):
        """中心区若 <=blind_mm，一律当鸭子自己；全被剔 → 无有效读数 → 放行而不是报警。"""
        d = self.r.decide(frame(center=[32, 47, 55, 68], ring=400))
        self.assertEqual(d['action'], 'clear')
        self.assertIn('无有效读数', d['detail'])

    def test_old_first_column_layout_cannot_lock_motion(self):
        """复现旧 bug 的取区（第 1 列）：全是无效/斜射值，新逻辑只会放行，不会拦着不走。"""
        z = [0, 448, 458, 459, 0, 1495, 1468, 32] * 8
        r = AvoidanceReflex(layout={'front': [0, 8, 16, 24, 32, 40, 48, 56], 'ring': []})
        d = r.decide(z)
        self.assertEqual(d['action'], 'clear')
        self.assertIn('无有效读数', d['detail'])

    def test_pose_change_whole_field_closer_is_clear(self):
        """低头/坐下：整个视场一起变近（中心 240、邻域 270）→ 凸出仅 30mm → 放行。"""
        self.assertEqual(self.r.decide(frame(center=240, ring=270))['action'], 'clear')

    def test_flat_wall_is_clear_known_tradeoff(self):
        """一面墙：中心 300、邻域 310，和「低头看到桌面」分不开 → 已知取舍，不判障碍。"""
        self.assertEqual(self.r.decide(frame(center=300, ring=310))['action'], 'clear')

    def test_protrusion_beyond_near_mm_is_clear(self):
        """凸出够大但已超出近距上限（中心 400 > near_mm 350）→ 不拦。"""
        self.assertEqual(self.r.decide(frame(center=400, ring=900))['action'], 'clear')

    def test_no_ring_reference_is_clear(self):
        """邻域全无效：分不清是障碍还是场景 → 宁可放行。"""
        d = self.r.decide(frame(center=120, ring=0, other=0))
        self.assertEqual(d['action'], 'clear')
        self.assertIn('无邻域参照', d['detail'])

    def test_empty_zones_is_clear(self):
        d = self.r.decide([], detections=None)
        self.assertEqual(d['action'], 'clear')
        self.assertIn('无有效读数', d['detail'])

    def test_thresholds_configurable(self):
        r = AvoidanceReflex(near_mm=600, contrast_mm=40, blind_mm=60)
        self.assertEqual(r.decide(frame(center=500, ring=560))['action'], 'stop')

    def test_npu_center_detection_stops(self):
        d = self.r.decide(frame(center=1200, ring=1500),
                          detections=[{'region': 'center', 'confidence': 0.8}])
        self.assertEqual((d['action'], d['source']), ('stop', 'npu'))

    def test_low_confidence_detection_ignored(self):
        d = self.r.decide(frame(center=1200, ring=1500),
                          detections=[{'region': 'center', 'confidence': 0.2}])
        self.assertEqual(d['action'], 'clear')


class SupervisorTests(unittest.TestCase):
    def test_decide_now_follows_current_frame(self):
        """命令时刻即时判定：上一轮的障碍绝不能锁死下一轮的空场。"""
        state = {'zones': frame(center=150, ring=420)}
        sup = AvoidanceSupervisor(FakeRobot(), lambda: (state['zones'], None), confirm=1, stale_s=10)
        self.assertEqual(sup.decide_now()['action'], 'stop')
        state['zones'] = frame(center=900, ring=1000)   # 新帧：东西拿走了
        self.assertEqual(sup.decide_now()['action'], 'clear')
        self.assertEqual(sup.last_action, 'clear')      # decide_now 不写滞後状态

    def test_decide_now_stale_frame_fails_open(self):
        """没有新帧且超过 stale_s → 不知道 → 放行并说明，绝不拿旧数据永久拦着不走。"""
        now = {'t': 100.0}
        # 同一 list 对象 = tofd 没有再出新帧（真机里 tof_state['zones'] 每来一帧才换引用）
        state = {'zones': frame(center=150, ring=420)}
        sup = AvoidanceSupervisor(FakeRobot(), lambda: (state['zones'], None),
                                  clock=lambda: now['t'], stale_s=2.0, confirm=1)
        self.assertEqual(sup.decide_now()['action'], 'stop')
        now['t'] += 5
        d = sup.decide_now()
        self.assertEqual(d['action'], 'clear')
        self.assertIn('断流', d['detail'])

    def test_decide_now_no_data_fails_open(self):
        sup = AvoidanceSupervisor(FakeRobot(), lambda: ([], None))
        d = sup.decide_now()
        self.assertEqual(d['action'], 'clear')
        self.assertIn('断流', d['detail'])

    def test_stale_marker_separates_no_data_from_real_clear(self):
        """断流 clear 必须带 stale 标记：日志键靠它区分「数据没接上」的僵尸态和
        真数据的 clear（2026-12-09 真机 tof_reader 被 GC，日志一路 clear 看不出异常）。"""
        sup = AvoidanceSupervisor(FakeRobot(), lambda: ([], None))
        self.assertTrue(sup.decide_now().get('stale'))
        sup2 = AvoidanceSupervisor(FakeRobot(), lambda: (frame(center=900, ring=1000), None),
                                   confirm=1, stale_s=10)
        d = sup2.decide_now()
        self.assertEqual(d['action'], 'clear')
        self.assertFalse(d.get('stale'))

    def test_decide_now_disabled(self):
        sup = AvoidanceSupervisor(FakeRobot(), lambda: (frame(center=150, ring=420), None),
                                  enabled=False)
        d = sup.decide_now()
        self.assertEqual(d['action'], 'clear')
        self.assertIn('关闭', d['detail'])

    def test_stop_on_clear_to_obstacle_transition(self):
        robot = FakeRobot()
        state = {'zones': frame()}
        sup = AvoidanceSupervisor(robot, lambda: (state['zones'], []), confirm=1)
        run(sup.tick())                                   # 空场
        self.assertEqual(robot.methods(), [])
        state['zones'] = frame(center=150, ring=420)      # 新 list 对象 = 新帧
        self.assertEqual(run(sup.tick())['action'], 'stop')
        self.assertEqual(robot.methods(), ['robot.stop'])
        state['zones'] = frame(center=140, ring=430)      # 持续障碍：不刷屏
        run(sup.tick())
        run(sup.tick())
        self.assertEqual(robot.methods(), ['robot.stop'])
        self.assertEqual(sup.stops, 1)

    def test_tick_confirms_before_stop(self):
        robot = FakeRobot()
        now = {'t': 0.0}
        state = {'zones': frame(center=150, ring=420)}
        sup = AvoidanceSupervisor(robot, lambda: (state['zones'], []),
                                  clock=lambda: now['t'], confirm=3, stale_s=10)
        for _ in range(2):        # 前 2 帧只累计，不动作
            state['zones'] = frame(center=150, ring=420)
            now['t'] += 0.1
            run(sup.tick())
        self.assertEqual(robot.methods(), [])
        state['zones'] = frame(center=150, ring=420)      # 第 3 帧确认
        now['t'] += 0.1
        self.assertEqual(run(sup.tick())['action'], 'stop')
        self.assertEqual(robot.methods(), ['robot.stop'])

    def test_tick_carries_reflex_detail(self):
        sup = AvoidanceSupervisor(FakeRobot(), lambda: (frame(center=150, ring=420), None), confirm=1)
        d = run(sup.tick())
        self.assertEqual((d['reason'], d['source']), ('正前方障碍', 'tof'))
        self.assertIn('凸出270mm', d['detail'])
        self.assertEqual(sup.last_decision, d)
        self.assertEqual(sup.last_debug, d['detail'])

    def test_tick_recovers_when_obstacle_leaves(self):
        robot = FakeRobot()
        state = {'zones': frame(center=150, ring=420)}
        sup = AvoidanceSupervisor(robot, lambda: (state['zones'], None), confirm=1)
        run(sup.tick())
        self.assertEqual(sup.last_action, 'stop')
        state['zones'] = frame(center=900, ring=1000)
        self.assertEqual(run(sup.tick())['action'], 'clear')
        self.assertEqual(sup.last_action, 'clear')

    # ── 卡死回归：真机 2026-12-09 日志停在「断流」六分钟的根因 ──────────
    def test_tick_leaves_stale_state_once_frames_arrive(self):
        """开机第一拍走了断流分支，也必须在 confirm 帧内切回「有数据的 clear」。

        旧写法断流时把 _pending_decision 指向了 last_decision（同一个 dict 对象），
        之后 raw 恒为 clear、那条赋值分支再也没执行过，于是提交出来的永远是那份
        _no_data()：日志键 (clear, None, stale=True) 六分钟不动，_count 明明累到 98。
        """
        now = {'t': 0.0}
        state = {'zones': []}                      # 还没收到第一帧
        sup = AvoidanceSupervisor(FakeRobot(), lambda: (state['zones'], None),
                                  clock=lambda: now['t'], confirm=3, stale_s=2.0)
        keys = []
        d = run(sup.tick())                                 # 第一拍：还没收到任何帧
        keys.append((d['action'], bool(d.get('stale'))))
        for _ in range(3):
            state['zones'] = frame(center=900, ring=1000)   # 每 tick 一帧新数据
            now['t'] += 0.1
            d = run(sup.tick())
            keys.append((d['action'], bool(d.get('stale'))))
        self.assertEqual(keys[0], ('clear', True))          # 第一拍确实是断流
        self.assertEqual(keys[-1], ('clear', False))        # 第 3 帧必须换成真实判定
        self.assertIn('中心900mm', sup.last_debug)            # 且带真实毫米数

    def test_flapping_frames_do_not_freeze_state(self):
        """逐帧抖动（stop/clear 交替）也不能把状态冻在「从没提交过」。

        旧写法要求连续 confirm 帧同判，一抖 _count 就清零，tick 永远返回上一次提交的
        dict；这里喂交替帧，断言它落到某个确定动作、且 detail 是当下这帧的真实数字。
        """
        now = {'t': 0.0}
        state = {'zones': frame(center=150, ring=420)}
        sup = AvoidanceSupervisor(FakeRobot(), lambda: (state['zones'], None),
                                  clock=lambda: now['t'], confirm=3, stale_s=2.0)
        for i in range(10):
            state['zones'] = frame(center=150 if i % 2 else 900, ring=420 if i % 2 else 1000)
            now['t'] += 0.1
            d = run(sup.tick())
            self.assertIn('中心', d['detail'])               # 绝不再返回陈旧的「断流」文案
            self.assertFalse(d.get('stale'))
        self.assertIn(sup.last_action, ('clear', 'stop'))
        self.assertEqual(d['votes'][1], 10 if sup.window >= 10 else sup.window)

    def test_votes_and_age_are_reported(self):
        """决策里带 frame_age_ms/votes：真机排障时「为什么不换动作」要有答案。"""
        state = {'zones': frame(center=900, ring=1000)}
        sup = AvoidanceSupervisor(FakeRobot(), lambda: (state['zones'], None), confirm=3)
        d = run(sup.tick())
        self.assertEqual(d['votes'], (0, 1))
        self.assertEqual(d['frame_age_ms'], 0)

    def test_tick_stale_clears_latch_so_motion_can_resume(self):
        robot = FakeRobot()
        now = {'t': 0.0}
        state = {'zones': frame(center=150, ring=420)}
        sup = AvoidanceSupervisor(robot, lambda: (state['zones'], None),
                                  clock=lambda: now['t'], confirm=1, stale_s=2.0)
        run(sup.tick())
        self.assertEqual(sup.last_action, 'stop')
        now['t'] += 10          # 断流：回到「不拦」，滞後也清零
        self.assertEqual(run(sup.tick())['action'], 'clear')
        self.assertEqual(sup.last_action, 'clear')
        state['zones'] = frame(center=150, ring=420)   # 数据回来且仍有障碍 → 允许再停一次
        run(sup.tick())
        self.assertEqual(robot.methods().count('robot.stop'), 2)

    def test_tick_disabled(self):
        robot = FakeRobot()
        sup = AvoidanceSupervisor(robot, lambda: (frame(center=150, ring=420), None),
                                  confirm=1, enabled=False)
        self.assertEqual(run(sup.tick())['action'], 'clear')
        self.assertEqual(robot.methods(), [])



# ── 2026-12-09 第三轮：撞墙复盘 →「地面梯度」判据 ─────────────────
# 只靠「局部凸出」判障碍，对墙/纸箱/桌面这类「整个视场一起变近」的大件恒不触发：
# 中心近、邻域也跟着近，凸出≈0。真机 14:07 抓到撞墙前那一刻的帧——
# 中心154 / 邻域154 / 凸出0，v1 判 clear，于是直接撞上。
# 下面这些数字全是真机实测，不是编的（空场帧来自 duck-a060 13:15）。

# 站立、正前方是铺开的地面：距离必须随行号单调变近（上带778 → 脚带501，比1.55）
# 行号一律 0-based（idx = 行×8＋列）；Studio 页面上显示的是 1-based，看的时候 +1。
FRAME_FREE = [
    0, 0, 0, 0, 0, 0, 0, 0,                    # 行0：上边缘，无效
    0, 0, 0, 0, 0, 0, 0, 0,                    # 行1：同上
    0, 0, 0, 0, 1038, 0, 0, 0,                 # 行2：UPPER 带上缘，只有 1 格有效
    847, 843, 826, 835, 835, 828, 0, 0,        # 行3：UPPER 带主体；中心上半＝idx 27/28
    717, 715, 717, 726, 731, 727, 703, 0,      # 行4：UPPER 带；中心下半＝idx 35/36
    628, 625, 639, 646, 636, 635, 625, 0,      # 行5
    554, 566, 557, 571, 572, 562, 567, 552,    # 行6
    498, 497, 501, 505, 510, 508, 501, 500,    # 行7：FEET 带＝脚下地面（中位 501）
]  # UPPER 中位 778 / FEET 中位 501 → 梯度 +278mm、比 1.55（真机 duck-a060 13:15）


def flat(rows):
    return [v for r in rows for v in r]


# 真机 14:07 duck-a060 站立怼着一面平坦大件（撞上的那一幕）：全画幅 137~178mm，
# 上带154 / 脚带163 → 比0.94，地面梯度不存在了。
FRAME_WALL = flat([
    [137, 139, 145, 146, 147, 151, 153, 149],
    [141, 145, 148, 148, 148, 151, 156, 152],
    [143, 144, 150, 150, 153, 154, 158, 159],
    [146, 150, 150, 154, 154, 158, 157, 162],
    [149, 151, 154, 155, 157, 157, 160, 164],
    [150, 151, 155, 158, 157, 163, 166, 168],
    [150, 153, 157, 160, 161, 166, 170, 172],
    [155, 158, 158, 161, 165, 170, 175, 178],
])


# 2026-12-09 第四轮真机帧（14:49，鸭子正对约 67cm 的白墙，摄像头画面确认是墙）：
# 中心 653mm、上带~640/脚带~570、比值 1.12。旧版把这一帧判成「大面积障碍」→ 不肯走。
FRAME_FAR_WALL = flat([
    [587, 596, 596, 614, 613, 624, 641, 0],
    [593, 607, 614, 622, 624, 636, 657, 663],
    [602, 625, 623, 638, 642, 656, 658, 672],
    [617, 622, 630, 645, 653, 655, 671, 677],
    [625, 640, 645, 655, 664, 670, 674, 696],
    [618, 645, 645, 659, 659, 666, 669, 702],
    [608, 624, 641, 642, 648, 668, 675, 663],
    [535, 541, 577, 574, 561, 580, 563, 583],
])


def wallat(d, base=None):
    """一堵距 d mm 的竖直墙：挡住上/中带，脚带仍是地面。"""
    rows = [list(r) for r in (base or [FRAME_FREE[i:i + 8] for i in range(0, 64, 8)])]
    for r in (2, 3, 4):
        rows[r] = [d] * 8
    rows[5] = [min(d, 640)] * 8
    return flat(rows)


class GradientRuleTests(unittest.TestCase):
    """「地面梯度违背」判据：补 contrast 判据对大件失明的洞。"""

    def setUp(self):
        self.reflex = AvoidanceReflex()

    def test_free_ground_while_moving_is_clear(self):
        """空场行进：梯度 +278mm/比1.55 → 放行（误停就是用户第一轮抱怨的「不走」）。"""
        d = self.reflex.decide(FRAME_FREE, None, moving=True)
        self.assertEqual(d['action'], 'clear')
        self.assertGreater(d['grad'], 150)

    def test_flat_wall_while_moving_stops(self):
        """撞墙真机帧：凸出 0（老判据永远看不见），靠梯度判停。"""
        d = self.reflex.decide(FRAME_WALL, None, moving=True)
        self.assertEqual(d['action'], 'stop')
        self.assertEqual(d['rule'], 'gradient')
        self.assertIn('凸出0mm', d['detail'])

    def test_sitting_uniform_field_is_not_an_obstacle(self):
        """坐着时整个视场被自己身子占满（真机≈123mm），梯度同样≈0：
        不分姿态就会把「坐着」当撞墙，任何前进指令都被永久否决。"""
        sit = [123] * 64
        self.assertEqual(self.reflex.decide(sit, None, moving=False)['action'], 'clear')
        self.assertEqual(self.reflex.decide(sit, None)['action'], 'clear')      # 姿态未知→放行
        # 但姿态一旦说「行进」，同一片画幅只能按大件障碍处理：123mm 的自身遮挡和
        # 154mm 怼墙在 ToF 上长得一模一样，区别只在姿态。所以姿态必须读对，
        # posture_reader 失败要降级成「不知道」而不是沿用旧的「坐着」。
        self.assertEqual(self.reflex.decide(sit, None, moving=True)['action'], 'stop')

    def test_unknown_posture_disables_gradient(self):
        """姿态读不到 → 退回旧判据，宁放行也别把指令锁死。"""
        self.assertEqual(self.reflex.decide(FRAME_WALL, None)['action'], 'clear')
        self.assertEqual(self.reflex.decide(FRAME_WALL, None, moving=None)['action'], 'clear')

    def test_far_background_not_stopped(self):
        """几米外的背景墙不该拦路：越远梯度越明显，且要求脚带/中心在碰撞范围内。"""
        self.assertEqual(self.reflex.decide(wallat(900), None, moving=True)['action'], 'clear')
        self.assertEqual(self.reflex.decide(wallat(700), None, moving=True)['action'], 'clear')

    def test_approaching_wall_stops(self):
        # 第四轮：比值只回答「这段像不像地面」，撞不撞得上必须再看绝对距离。
        # 40cm 以外是路，不是「要撞上的墙」——拦它就是把「不肯前进」还回来。
        self.assertEqual(self.reflex.decide(wallat(600), None, moving=True)['action'], 'clear')
        self.assertEqual(self.reflex.decide(wallat(450), None, moving=True)['action'], 'clear')
        # 真正进到碰撞范围内（视场被竖直面糊满且中心 <400mm）才拦。
        self.assertEqual(self.reflex.decide([380] * 64, None, moving=True)['action'], 'stop')
        self.assertEqual(self.reflex.decide([320] * 64, None, moving=True)['action'], 'stop')

    def test_real_far_wall_frame_is_clear(self):
        """第四轮投诉现场原帧：正对 67cm 白墙，比值 1.12，旧版误判成「大面积障碍」。

        用户原话「鸭子正对着白墙，但是距离很远，它一直说有障碍，不前进」就是这一帧。
        """
        d = self.reflex.decide(FRAME_FAR_WALL, None, moving=True)
        self.assertEqual(d['action'], 'clear', d['detail'])
        self.assertIn('中心6', d['detail'])   # 中心 ~653mm，落在 400mm 绝对门之外

    def test_thin_obstacle_still_uses_contrast(self):
        """细杆/手伸进光轴：梯度仍然很大（1.43），是 contrast 判据的活。"""
        z = list(FRAME_FREE)
        for i in (27, 28, 35, 36):      # 中心 2×2 成批变近＝真有东西插进光轴
            z[i] = 250
        d = self.reflex.decide(z, None, moving=True)
        self.assertEqual(d['action'], 'stop')
        self.assertEqual(d['rule'], 'contrast')
        self.assertGreater(d['grad'], 150)

    def test_single_glitch_not_stopped(self):
        """中心 4 格里坏 1 格：第2小挡住毛刺，梯度也不该被单带中位数带偏。"""
        z = list(FRAME_FREE)
        z[35] = 160
        self.assertEqual(self.reflex.decide(z, None, moving=True)['action'], 'clear')

    def test_band_stat_needs_two_valid_zones(self):
        self.assertEqual(self.reflex.band_stat(FRAME_FREE, [0, 1, 2, 3]), (None, 0))

    def test_detail_reports_ground_fields(self):
        """日志必须带地面判据的数字，否则又回到「撞了却看不出为什么」。"""
        d = self.reflex.decide(FRAME_WALL, None, moving=True)
        for token in ('地面梯度', '比0.94', '姿态行进'):
            self.assertIn(token, d['detail'])


class PostureSupervisorTests(unittest.TestCase):
    """监督层把姿态传给判据，并且姿态取不到时不炸。"""

    def test_supervisor_passes_posture(self):
        robot = FakeRobot()
        sup = AvoidanceSupervisor(robot, lambda: (list(FRAME_WALL), None),
                                  confirm=1, posture=lambda: True)
        run(sup.tick())
        self.assertEqual(sup.last_decision['action'], 'stop')
        self.assertEqual(robot.methods().count('robot.stop'), 1)

    def test_supervisor_sitting_allows(self):
        robot = FakeRobot()
        sup = AvoidanceSupervisor(robot, lambda: (list(FRAME_WALL), None),
                                  confirm=1, posture=lambda: False)
        run(sup.tick())
        self.assertEqual(sup.last_decision['action'], 'clear')
        self.assertEqual(robot.methods(), [])

    def test_supervisor_posture_error_degrades_to_unknown(self):
        def boom():
            raise RuntimeError('robotd down')
        sup = AvoidanceSupervisor(FakeRobot(), lambda: (list(FRAME_WALL), None),
                                  confirm=1, posture=boom)
        run(sup.tick())
        self.assertEqual(sup.last_decision['action'], 'clear')

    def test_decide_now_uses_posture(self):
        sup = AvoidanceSupervisor(FakeRobot(), lambda: (list(FRAME_WALL), None),
                                  confirm=1, posture=lambda: True)
        self.assertEqual(sup.decide_now()['action'], 'stop')


class ApproachesFrontTests(unittest.TestCase):
    """前向判据只拦*接近*的命令：怼墙时「前进」该否决，但「后退/转身」是脱困动作，
    一并否决就变成死锁（用户看到的还是「它不肯动」）。"""

    def test_forward_and_lateral_approach(self):
        self.assertTrue(approaches_front('duck_move', (0.15, 0, 0)))
        self.assertTrue(approaches_front('duck_move', (0, 0.12, 0)))   # 横移也会把侧前方扫进东西
        self.assertTrue(approaches_front('duck_start_walk', (0, 0, 0)))  # 起走＝前进

    def test_backward_and_pivot_do_not(self):
        self.assertFalse(approaches_front('duck_move', (-0.15, 0, 0)))
        self.assertFalse(approaches_front('duck_spin', (0, 0, 0.5)))
        self.assertFalse(approaches_front('duck_step', (0, 0, 0)))     # 方向词不认识→不动，无需拦

    def test_zero_velocity_not_blocked(self):
        """速度全 0 时拦下来没有意义（本来就不动），交给上层的参数兜底。"""
        self.assertFalse(approaches_front('duck_move', (0, 0, 0)))
        self.assertFalse(approaches_front('duck_move', (0, 0, 0.2)))   # 轻微自转不算接近


if __name__ == '__main__':
    unittest.main()
