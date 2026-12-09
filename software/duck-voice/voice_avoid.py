"""本地避障反射：ToF（VL53L5CX 8×8 多区）＋NPU 检测 → 急停/否决移动命令。

纯本地、断网可用，不依赖云端延迟；硬实时平衡仍在 robotd（Rust），本模块是监督层
（poll 传感器 → 发 robot.stop）。设计见 docs/端到端语音方案.md §13。传感器用现有 ToF＋单目，不加硬件。

──── 2026-12-09 真机（duck-a060）重写说明 ────
旧版把「正前方」取成第 1 列（索引 0,8,…,56）＋ 60mm 绝对阈值，结果是「前面没东西也不肯走」。
现场抓的原始帧（Studio ToF 页，index = 行×8＋列）：

    第 1 列 8 格：421 464 487 486 485 510 538 470 —— 其中 6 格 status=0（无效），
                  有效的那几格是斜射到桌面/地面的距离，跟「正前方有没有东西」没关系。
    第 8 列上半： 32 32 55 47（另一帧 43 58 62 68）—— 恒定不变，是脸壳和排线挡在
                  传感器近场，鸭子自己遮自己；旧版只滤 <30mm，正好全漏进来。
    中心 2×2：    427 464 394 415（另一帧 645 612 643 603）—— 干净、稳定、就是正前方。

三条设计原则，都不依赖「装的是哪个朝向」这种没标定的东西：

1. 分区取中心 2×2（索引 27/28/35/36）。它在传感器光轴上，而且对「行列互换／左右镜像／
   转 90°」这几种安装朝向歧义落在同一组格子上——朝向没被标定死之前，唯一不会选错的分区。
2. 判定用「局部凸出」而不是「绝对距离」：中心区比它周围一圈（4×4 邻域减中心）至少近
   contrast_mm 才算障碍。鸭子低头/坐下/站起时整个视场一起变近（看到桌面/地面），
   邻域和中心一起降 → 判定不变；只有真有个东西伸进光轴，才会「中心近、四周远」。
   所以这条对姿态天然免疫，不需要学背景，也不会「学错背景 → 永久锁死」。
3. 否决只看命令到来那一刻的这一帧（decide_now），不再拿上一轮的滞後判定锁死所有运动。
   ToF 断流/无数据超过 stale_s 一律当「不知道」→ 放行并说明原因。避障瞎的时候，
   「不走了」比「可能蹭一下」更糟。

已知取舍（第一轮写的「整面墙判不出来」已在第三轮补掉，见下面第三轮说明）：
100mm 以内是盲区（自己），只剩一格有效不判定，落差检测未启用。

──── 2026-12-09 第二轮（真机数据把上面两条又各砍掉一个漏洞）────
A. 中心区不再取「4 格里最近的」，改取「第 2 小」（至少两格同意）。静置无物抓 820 帧：
   39 帧（4.8%）有一格凭空掉到 157~320mm，另外三格仍 640~690mm——VL53L5CX 的单格
   串扰/低信号毛刺。min() 每 20 帧就误报一次障碍，而运动否决和行走途中的复查吃的
   正是「当下这一帧」，于是「前面没东西它非说有东西、不肯前进」。手伸进光轴时中心
   4 格必然成批变近，第 2 小一样拦得住，急停灵敏度不变。
B. 监督层不再要求「连续 N 帧同判」，改成最近 window 帧的票数投票。旧写法开机第一拍
   落在断流分支，把 _pending_decision 写成了 last_decision 的引用，之后 raw 一直是
   clear（与 _pending 初值相同）再也没赋过值，提交出来的「决策」永远是那份 _no_data()：
   真机桩 20s 跑了 197 tick、270 帧、_count 累到 98，日志键纹丝不动，看着就像「卡死」。
   更糟的是逐帧抖动时（stop/clear 交替）_count 永远凑不满 confirm 帧 → 状态真会冻住。
   现在动作只由窗口票数决定（进 need confirm 票，出也 need confirm 票，两边不可能同时
   不够 → 结构上冻不死），detail/帧龄/stale 每帧照实刷新。

──── 2026-12-09 第四轮（比值判据缺绝对距离门，67cm 的白墙也拦）────
现场：鸭子正对一堵约 67cm 的白墙，摄像头画面里清清楚楚是墙，可它一直「正前方大面积
障碍」，说什么都不肯往前走。抓帧一对比才发现不是墙变近了，是**头微微上仰了几度**：
    14:42:10  中心623  上615/脚402  比1.53  → clear（走）
    14:46:55  中心662  上670/脚641  比1.04  → stop （不走）
    14:53     中心670  上667/脚544  比1.23  → stop （不走）
脚带那一行负责看地面，可它只在头压低时才真看到地面；头上仰 5°，同一堵墙就变成「上带
≈脚带」= 没有地面梯度 = 判成墙糊满视场。比值这个量对「鸭子多高、地面多斜」免疫，却对
**俯仰角**不免疫——而俯仰在这个头上是随姿态飘的，等于把判据挂在一个没标定的自由度上。
修法不是继续调比值，而是给它补一条绝对距离门 solid_near_mm=400：比值只回答「像不像
地面」，撞不撞得上还得看中心到底还有多远。67cm 够远，压根不该拦；322mm（14:32 怼墙）
和 154mm（14:07 撞上那帧）照样拦得住。
"""
import collections
import statistics
import time

# VL53L5CX 8×8=64 区，数组顺序即 Studio ToF 页的显示顺序（行优先，index = 行×8＋列）。
FRONT_CENTER = [27, 28, 35, 36]                     # 正前方：中心 2×2（光轴）
RING_AROUND_FRONT = [18, 19, 20, 21,                # 中心区周围一圈（4×4 邻域减中心）
                     26, 29, 34, 37,
                     42, 43, 44, 45]
# 「地面梯度」判据用的两条横带（阈值夹在实测分布中间，见 GRADIENT_RATIO 上方注释）。
UPPER_ROWS = list(range(16, 40))   # 0-based 第 2/3/4 行＝Studio 页「第3、4、5行」：平地上看前方远处
FEET_ROWS = list(range(56, 64))    # 0-based 第 7 行＝Studio 页「第8行」：最陡的下视带，平地上必是脚下
DEFAULT_LAYOUT = {'front': FRONT_CENTER, 'ring': RING_AROUND_FRONT,
                  'upper': UPPER_ROWS, 'feet': FEET_ROWS}

BLIND_MM = 100       # 中心区小于此距离的一定是鸭子自己（嘴/壳/排线），当无效读数
NEAR_MM = 350        # 正前方障碍的绝对上限：比这更远不做判定
CONTRAST_MM = 100    # 至少比周围一圈近这么多，才认为是「凸出来的东西」而不是场景本身
CONFIRM_FRAMES = 3   # 急停迟滞：最近 window 帧里累计 N 票才切换（进入和退出各需 confirm 票）
CENTER_AGREE_MM = 150  # 中心区两格读数相差在此以内算「互相同意」，用于日志里的一致性计数

# 「大面积障碍」判据用地面梯度，不用局部凸出（2026-12-09 撞墙复盘，见 docs/ToF避障分区.md §8）。
# 平地上传感器斜向下看，距离必然随行号单调变近：真机站立空场实测
#   第3/4行(前方远处) ≈ 835/727mm，第7/8行(脚下地面) ≈ 562/500mm → 梯度 +280mm。
# 墙/纸箱/桌面整个糊住视场时，上下两带读到同一个距离 → 梯度 ≈ 0，这就是「不是地面」的证据。
GRADIENT_MM = 150    # 绝对差下限：上带比脚带至少远这么多才算「铺开的地面」
GRADIENT_RATIO = 1.35  # 比值下限。用比值为主判据是因为它对「鸭子多高/地面多斜」天然免疫：
                       # 平地上 d(行)=h/sin(θ)，h 约掉，只剩几何；撞墙时比值塌到 1 附近。
STOP_MAX_MM = 700    # 大件判据只在碰撞范围内生效（远处背景墙不该拦路）
SOLID_NEAR_MM = 400  # 大件判据的绝对距离门：中心还在 400mm 外就谈不上「要撞上了」。
                     # 2026-12-09 第四轮真机：鸭子正对 67cm 的白墙，脚带因为头微微上仰
                     # 从 402mm 跳到 544mm，比值 1.55→1.23，单靠比值就误判成「墙糊满视场」
                     # → 一直不肯前进。比值只回答「像不像地面」，撞不撞得上必须再看绝对距离。

# 四个真机场景的实测分布（判据阈值就夹在中间）：
#   站立空场(自由)   上带778 脚带501  差+278 比1.55   -> 放行
#   前方有竖直面     上带575 脚带464  差+110 比1.24   -> 判停
#   正怼平墙(真撞上) 上带154 脚带163  差 -9 比0.94   -> 判停
#   坐着自遮挡       上带123 脚带123  差  0 比1.00   -> 姿态=静止，不启用本判据


def _mm(zones, i):
    """取某区的有效距离（mm）；无效/越界/非数字返回 None。"""
    v = zones[i] if i < len(zones) else 0
    return float(v) if isinstance(v, (int, float)) and v > 0 else None


def _region(zones, indices):
    """某分区的 [(索引, mm)]，只留有效值。"""
    out = []
    for i in indices:
        v = _mm(zones, i)
        if v is not None:
            out.append((i, v))
    return out


def approaches_front(name, velocity):
    """这条运动指令会不会让鸭子*接近* ToF 看得见的区域（前方＋左右近场）。

    前向避障只能回答「正前方有没有东西」。拿它去拦「后退」和「原地转」，
    就变成了怼墙时的死局：前进被否决、后退也被否决、转个身也不行，
    用户看到的还是那句「明明没东西它就不肯动」。ToF 视野外（后方）根本没有
    传感器数据，不知道 ≠ 有障碍，按避障原则一律放行。

    velocity: (vx, vy, vyaw)，单位 m/s、rad/s，由 ToolExecutor._velocity 归一后传入。
    """
    if name == 'duck_start_walk':          # 起走＝持续前进（无速度参数可看）
        return True
    vx, vy, _vyaw = (list(velocity) + [0, 0, 0])[:3]
    return vx > 0 or vy != 0               # 后退(vx<0)、原地转(只有vyaw) 不拦


class AvoidanceReflex:
    """把 ToF 分区距离＋NPU 检测归一成避障决策。

    near_mm：正前方障碍绝对上限；contrast_mm：比周围一圈至少近多少才算障碍；
    blind_mm：小于此值视为鸭子自身遮挡（无效）；layout：分区索引表（front/ring）。
    返回 {'action': 'clear'|'stop', 'reason', 'source', 'detail'}，
    detail 带原始数字，真机日志能直接看出是哪一格、多少毫米。
    """

    def __init__(self, near_mm=NEAR_MM, contrast_mm=CONTRAST_MM, blind_mm=BLIND_MM,
                 layout=None, cliff_mm=None, agree_mm=CENTER_AGREE_MM,
                 grad_mm=GRADIENT_MM, stop_max_mm=STOP_MAX_MM,
                 grad_ratio=GRADIENT_RATIO, solid_near_mm=SOLID_NEAR_MM):
        self.near_mm = near_mm
        self.contrast_mm = contrast_mm
        self.blind_mm = blind_mm
        self.agree_mm = agree_mm
        self.grad_mm = grad_mm
        self.grad_ratio = grad_ratio
        self.stop_max_mm = stop_max_mm
        self.solid_near_mm = solid_near_mm
        self.layout = dict(DEFAULT_LAYOUT, **(layout or {}))
        self.cliff_mm = cliff_mm  # 保留参数兼容旧配置；地面落差未启用（低头/桌面会误判）

    def front_values(self, zones):
        """正前方有效读数 [(索引, mm)]，剔除自身遮挡（<=blind_mm）。"""
        return [(i, v) for i, v in _region(zones, self.layout['front']) if v > self.blind_mm]

    def center_stat(self, front):
        """中心区代表距离 = 有效值里的「第 2 小」，并数出与它一致的格数。

        第 2 小（4 格里第 2 近）的意义是「至少两格同意贴近才算正前方有东西」：
        真机静置 820 帧里 4.8% 的帧有一格凭空跳到 157~320mm、其余三格仍 640~690mm，
        min() 会把这种单格毛刺当障碍（→ 不肯前进），第 2 小直接忽略它；而手/身体挡在
        光轴上时中心必然成批变近，第 2 小跟着变近，急停照样灵敏。
        并列时取索引最小的格，日志「第几行第几列」口径稳定。
        """
        vals = sorted(front, key=lambda t: t[1])
        mm = vals[min(1, len(vals) - 1)][1]
        near_i = min(i for i, v in front if v == mm)
        agree = sum(1 for _, v in front if abs(v - mm) <= self.agree_mm)
        return near_i, mm, agree, [int(v) for _, v in vals]

    def band_stat(self, zones, indices):
        """某横带的中位距离与有效格数 (mm|None, n)。少于 2 格有效 → 不可信，返回 None。

        带中位数而不是最小值：地面/墙都是成片目标，单格毛刺应由中位数吸收，
        否则又回到「一格骗过整套判据」的老坑。
        """
        vals = [v for _, v in _region(zones, indices) if v > self.blind_mm]
        if len(vals) < 2:
            return None, len(vals)
        return statistics.median(vals), len(vals)

    def decide(self, zones, detections=None, moving=None):
        """一帧的避障判定。moving=None 表示姿态未知（不启用大件判据，退回旧行为）。

        两条判据并列，任一成立即停：
          A 局部凸出（旧）：中心比周围一圈近 ≥contrast_mm → 细杆/桌腿/伸进来的手。
          B 地面梯度违背（新）：上方带不比脚带远 → 视场被墙/纸箱/桌面糊满。
        A 对大件永远不触发（中心和邻域一起变近，凸出恒≈0），B 正是为它补的。
        B 只在 moving=True（站着/走着）时生效：坐着时整个视场被自己的身子占满，
        梯度同样≈0，但那是姿态不是障碍，拦下来就成了「坐着永远发不出指令」。
        """
        zones = zones or []
        # NPU 视觉中心障碍（置信度达标）→ 停，补充 ToF 盲区。
        for d in (detections or []):
            if d.get('region') == 'center' and d.get('confidence', 0) >= 0.5:
                return {'action': 'stop', 'reason': '视觉检测到前方障碍', 'source': 'npu',
                        'detail': str(d)[:120]}

        front = self.front_values(zones)
        if not front:
            return {'action': 'clear', 'reason': None, 'source': None,
                    'detail': '正前方无有效读数（盲区/无效）'}
        if len(front) < 2:
            # 只剩一格有效：没有第二格交叉验证，分不清是真东西还是单格毛刺 → 放行。
            return {'action': 'clear', 'reason': None, 'source': None,
                    'detail': '中心仅1格有效(%dmm)，无交叉验证，不判定' % int(front[0][1])}
        near_i, near_mm, agree, vals = self.center_stat(front)

        ring = [v for _, v in _region(zones, self.layout.get('ring') or []) if v > self.blind_mm]
        if not ring:
            # 周围一圈也全无效：分不清是障碍还是场景，不否决（宁可放行）。
            return {'action': 'clear', 'reason': None, 'source': None,
                    'detail': f'中心{near_mm:.0f}mm 无邻域参照，不判定'}
        base = statistics.median(ring)
        contrast = base - near_mm

        upper, n_up = self.band_stat(zones, self.layout.get('upper') or UPPER_ROWS)
        feet, n_feet = self.band_stat(zones, self.layout.get('feet') or FEET_ROWS)
        grad = None if (upper is None or feet is None) else upper - feet
        ratio = None if (upper is None or not feet) else upper / feet
        # B：地面梯度违背。比值和绝对差都要不够，才算「视场被竖直面糊住」——
        # 两条同时卡是为了压误报（用户第一轮的抱怨就是「没东西非说有东西」）。
        # 再要求脚带和中心都在碰撞范围内，免得把几米外的背景墙当障碍拦路。
        # 最关键的是最后一条 solid_near_mm：比值只说明「这段距离看着不像地面」，
        # 不说明「你要撞上了」。67cm 外的大白墙比值同样低，但那是路不是墙——
        # 第四轮就是栽在这里（头微微上仰、脚带观测不到地面，比值塌到 1.2）。
        wall = (moving is True and grad is not None
                and grad < self.grad_mm and ratio < self.grad_ratio
                and feet < self.stop_max_mm and near_mm < self.stop_max_mm
                and near_mm < self.solid_near_mm)

        detail = (f'中心{near_mm:.0f}mm(区{near_i} 第{near_i // 8 + 1}行第{near_i % 8 + 1}列 '
                  f'{vals} 一致{agree}格) 邻域中位{base:.0f}mm 凸出{contrast:.0f}mm '
                  f'地面梯度{("缺参照" if grad is None else "%+dmm/比%.2f" % (round(grad), ratio))}'
                  f'(上{int(upper) if upper else 0}/脚{int(feet) if feet else 0}) '
                  f'姿态{"行进" if moving else ("静止" if moving is False else "未知")}')

        if near_mm < self.near_mm and contrast >= self.contrast_mm:
            return {'action': 'stop', 'reason': '正前方障碍', 'source': 'tof', 'detail': detail,
                    'zone': near_i, 'mm': near_mm, 'contrast': round(contrast),
                    'grad': None if grad is None else round(grad), 'rule': 'contrast'}
        if wall:
            return {'action': 'stop', 'reason': '正前方大面积障碍（无地面梯度）', 'source': 'tof',
                    'detail': detail, 'zone': near_i, 'mm': near_mm,
                    'contrast': round(contrast), 'grad': round(grad), 'rule': 'gradient'}
        return {'action': 'clear', 'reason': None, 'source': None, 'detail': detail,
                'contrast': round(contrast),
                'grad': None if grad is None else round(grad),
                'rule': 'clear'}


class AvoidanceSupervisor:
    """监督反射：poll 传感器，clear→障碍跳变时发 robot.stop（急停，不刷屏）。

    sensors：可调用，返回 (zones, detections)。robot：async call 接口。
    急停走时间窗投票（最近 window 帧里累计 confirm 票判停，切回同样要 confirm 票判清），
    命令否决走 decide_now（只看当下这一帧），两者都带 reason/detail，
    真机日志直接能看出是哪一格、多少毫米、票是怎么投出来的。
    ToF 断流超过 stale_s → 判定为「不知道」→ 放行、清窗，绝不拿旧数据永久拦着不走。

    返回的决策里除了 action/reason/source/detail，还有三个可观测字段：
      stale         断流标记（日志键靠它区分「数据没接上」和「真没障碍」）
      frame_age_ms  最新帧距今多久，一眼看出是流断了还是判定卡了
      votes         (窗口内障碍票数, 窗口长度)——票数是「为什么不换动作」的答案
    """

    def __init__(self, robot, sensors, reflex=None, clock=time.monotonic,
                 confirm=CONFIRM_FRAMES, stale_s=2.0, enabled=True, window=None,
                 posture=None):
        self.robot = robot
        self.sensors = sensors
        # posture: 可调用 → True=站立/行进 / False=坐着 / None=不知道。
        # 只影响「地面梯度」这条判据：坐着时视场被自己身子占满，梯度也是 0，
        # 不分姿态就会把「坐着」当成撞墙，从此任何前进指令都被否决。
        self.posture = posture
        self.reflex = reflex or AvoidanceReflex()
        self.clock = clock
        self.confirm = max(1, int(confirm))
        self.stale_s = stale_s
        self.enabled = enabled
        # 投票窗口：默认 2*confirm-1，保证「进」「出」不可能同时不满足（结构上冻不死）。
        self.window = int(window) if window else max(2 * self.confirm - 1, 3)
        self._history = collections.deque(maxlen=self.window)
        self._committed = 'clear'
        self._stop_ref = None      # 最后一帧判停的原始决策：reason/source/zone 从它取，不编造
        self._zones_ref = None     # 按列表对象身份识别「新帧」，不额外要时间戳
        self._frame_at = None
        self._age = None
        self.last_action = 'clear'
        self.last_decision = self._no_data()
        self.last_debug = self.last_decision['detail']
        self.stops = 0
        self.ticks = 0

    # ── 帧新鲜度 ──────────────────────────────────────────────
    def _read(self, zones):
        """返回 (数据可用, 是否新帧)。tofd 每帧给一个新 list，身份变了才盖时间戳。"""
        now = self.clock()
        is_new = bool(zones) and zones is not self._zones_ref
        if zones is not self._zones_ref:
            self._zones_ref = zones
            if zones:
                self._frame_at = now
        if not zones or self._frame_at is None:
            self._age = None
            return False, is_new
        self._age = now - self._frame_at
        return self._age <= self.stale_s, is_new

    def _fresh(self, zones):
        """只要「可用」这一个布尔（桩程序/探针直接读它）。"""
        return self._read(zones)[0]

    def _no_data(self):
        # stale=True 是给日志键用的标记：断流 clear 和有数据 clear 的 (action, reason)
        # 完全一样，不加标记就看不出「数据流到底接上没有」（2026-12-09 真机就栽在
        # 这里：tof_reader 被 GC 掉了，日志却一路显示 clear，看不出是僵尸态）。
        return {'action': 'clear', 'reason': None, 'source': None, 'stale': True,
                'frame_age_ms': None if self._age is None else round(self._age * 1000),
                'detail': 'ToF 无数据/断流，避障不参与判定'}

    def _clear_votes(self):
        """断流/关闭：回到安全侧「不否决」，票箱一起倒空，别让旧障碍判定卡住。"""
        self._history.clear()
        self._committed = 'clear'
        self._stop_ref = None
        self.last_action = 'clear'

    # ── 投票 ─────────────────────────────────────────────────
    def _vote(self, raw, is_new):
        """把一帧判定记进时间窗（同一帧被读两次只计一票），返回当下该认的动作。"""
        if is_new:
            self._history.append(raw['action'])
            if raw['action'] != 'clear':
                self._stop_ref = raw
        stop_n = sum(1 for a in self._history if a != 'clear')
        clear_n = len(self._history) - stop_n
        # 进出都要「当下这帧同意 + 票够」，否则窗口里残留的一票会让状态自己乱跳。
        if raw['action'] != 'clear' and self._committed != 'stop' and stop_n >= self.confirm:
            self._committed = 'stop'
        elif raw['action'] == 'clear' and self._committed == 'stop' and clear_n >= self.confirm:
            self._committed = 'clear'
        return self._committed

    def _publish(self, raw, action):
        """投票结果 + 当下这帧的真实数字 → 一个不含任何陈旧字段的决策。"""
        ref = self._stop_ref if action == 'stop' and self._stop_ref else None
        d = dict(ref) if ref else {'action': 'clear', 'reason': None, 'source': None}
        d['action'] = action
        detail = raw.get('detail') or ''
        if action != raw['action']:
            stop_n = sum(1 for a in self._history if a != 'clear')
            detail += ('（近%d帧有%d帧判障碍，维持急停）' % (len(self._history), stop_n)
                       if action == 'stop' else
                       '（当下这帧判障碍，%d票未满%d，暂不动作）' % (stop_n, self.confirm))
        d['detail'] = detail
        d['stale'] = False
        d['frame_age_ms'] = None if self._age is None else round(self._age * 1000)
        d['votes'] = (sum(1 for a in self._history if a != 'clear'), len(self._history))
        return d

    def _moving(self):
        """读姿态，读不到就当未知（None）：未知时不启用大件判据，行为退回纯凸出判据。"""
        if self.posture is None:
            return None
        try:
            val = self.posture()
        except Exception:
            return None
        return None if val is None else bool(val)

    # ── 命令否决：只看当下 ────────────────────────────────────
    def decide_now(self):
        """运动命令到来那一刻的判定（不吃滞后、不沿用上一轮结果）。"""
        if not self.enabled:
            return {'action': 'clear', 'reason': None, 'source': None, 'stale': False,
                    'detail': '避障已关闭'}
        zones, detections = self.sensors()
        ok, is_new = self._read(zones)
        if not ok:
            self._clear_votes()
            d = self._no_data()
            self.last_debug = d['detail']
            return d
        raw = self.reflex.decide(zones, detections, moving=self._moving())
        self._vote(raw, is_new)      # 顺手喂票箱：命令很密时后台 tick 的窗口不会断档
        d = self._publish(raw, raw['action'])   # 否决只认当下这帧，滞后只用于后台急停
        self.last_debug = d['detail']
        return d

    # ── 后台急停：带滞后 ──────────────────────────────────────
    async def tick(self):
        self.ticks += 1
        if not self.enabled:
            d = {'action': 'clear', 'reason': None, 'source': None, 'stale': False,
                 'detail': '避障已关闭'}
            self._clear_votes()
            self.last_decision = d
            self.last_debug = d['detail']
            return d
        zones, detections = self.sensors()
        ok, is_new = self._read(zones)
        if not ok:
            self._clear_votes()
            d = self._no_data()
            self.last_decision = d
            self.last_debug = d['detail']
            return d
        raw = self.reflex.decide(zones, detections, moving=self._moving())
        decision = self._publish(raw, self._vote(raw, is_new))
        self.last_debug = decision['detail']
        # 仅在「由安全转危险」的跳变发一次 stop，避免持续刷屏。
        if decision['action'] != 'clear' and self.last_action == 'clear':
            await self.robot.call('robot.stop', {})
            self.stops += 1
        self.last_action = decision['action']
        self.last_decision = decision
        return decision
