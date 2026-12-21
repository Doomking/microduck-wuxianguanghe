"""低电量语音提醒（本地判断＋本地 WAV，不调云端 TTS）。

数据来源与 Studio「电池」页同源：robotd busStatus 里 15 颗舵机自报的供电电压（0.1 V 一格）。
一拍：只认 feedback_fresh 为真、3.0–9.5 V 的读数 → ≥9 颗去最高最低各 3 颗平均（5–8 颗取中位）
→ 最近 10 秒中位 → 按 2S 锂电开路电压表查成电量百分比。

采样节奏（2026-12-24 用户定：别每秒去读）：busStatus 每拍要 sync_read 15 颗舵机，稳态 **5 分钟**
才读一拍；这一拍读到低于阈值的候选后，改成 **30 秒**一拍复查，连续 30 秒都低才确认播报。
（`next_wait_s()` 给 voice_runtime 的循环用：稳态 POLL_S，确认中 CONFIRM_S。）

提醒规则（用户 2026-12-20 拍板）：
    - ≤15% 普通提醒（battery_low_15.wav）；≤10% 严重提醒（battery_critical_10.wav）
    - 条件要连续 30 秒才提醒（防起身/走路瞬间压降误报）；同一级 5 分钟内不重复
    - 严重优先：启动时已在 10% 以下直接报严重，不先报普通；普通升级到严重不受普通冷却影响
    - 恢复要过滞回线（普通 >18%、严重 >13%）并稳定 30 秒，才重新允许提醒
    - 读不到数据/数据断流超过 2 拍（GAP_S=600 秒）：不提醒，回来重新计 30 秒
    - Studio 电池型号选「台架电源（bench）」：不算电量，不提醒

纯逻辑：不碰网络/音频/robotd；时间从外面传进来（测试能快进）。播放由 voice_runtime 接。
"""
import json
import math
import time
from collections import deque

# 2S 锂离子 18650 静置开路电压 → 电量（与 studio/battery.py 同一张表，避免两边口径不一致）。
OCV_TABLE = ((4.20, 100), (4.15, 95), (4.10, 89), (4.05, 83), (4.00, 77), (3.95, 70), (3.90, 63), (3.85, 55),
             (3.80, 46), (3.75, 37), (3.70, 28), (3.65, 19), (3.60, 12), (3.55, 8), (3.50, 5), (3.40, 2),
             (3.30, 1), (3.00, 0))
CELLS = 2
V_MIN, V_MAX = 3.0, 9.5        # 一颗舵机的读数在这之外就当没读到

POLL_S = 300.0                 # 稳态采样间隔：5 分钟一拍（每拍要读 15 颗舵机电压，别 1 Hz 常读）
CONFIRM_S = 30.0               # 读到候选后的复查间隔：连续这么久都低才确认播报
LOW_PCT = 15.0                 # 普通提醒线
CRITICAL_PCT = 10.0            # 严重提醒线
LOW_CLEAR_PCT = 18.0           # 普通恢复线（滞回）
CRITICAL_CLEAR_PCT = 13.0      # 严重恢复线（滞回）
HOLD_S = 30.0                  # 条件持续这么久才提醒 / 恢复稳定这么久才算恢复
REPEAT_S = 300.0               # 同一级 5 分钟内不重复
WINDOW_S = 10.0                # 10 秒中位稳定过滤
GAP_S = 2 * POLL_S             # 断流超过两拍（10 分钟）→ 清空重来（错过一拍不算）

PHRASE_LOW = 'battery_low_15'
PHRASE_CRITICAL = 'battery_critical_10'
SETTINGS_PATH = '/var/lib/microduck-studio/battery-settings.json'


def _num(x):
    return isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x)


def _median(xs):
    xs = sorted(xs)
    n = len(xs)
    if not n:
        return None
    return xs[n // 2] if n % 2 else (xs[n // 2 - 1] + xs[n // 2]) / 2


def soc_from_cell(vc):
    """每芯电压 → 电量 %（0–100，浮点；格子之间线性插值，两头夹住）。"""
    if not _num(vc):
        return None
    if vc >= OCV_TABLE[0][0]:
        return 100.0
    for (hi_v, hi_p), (lo_v, lo_p) in zip(OCV_TABLE, OCV_TABLE[1:]):
        if lo_v <= vc <= hi_v:
            return lo_p + (vc - lo_v) / (hi_v - lo_v) * (hi_p - lo_p)
    return 0.0


def soc_from_pack(v, cells=CELLS):
    """整组电池电压（2S）→ 电量 %。"""
    return soc_from_cell(v / cells) if _num(v) else None


def trimmed(volts, fresh=None):
    """15 颗电压 → (这一秒的读数或 None, 用了几颗)。

    有效 = 有限的数、3.0–9.5 V、给了 fresh 的话那一颗必须是新鲜的。
    ≥9 颗去掉最高最低各 3 颗再平均；5–8 颗取中位；不足 5 颗回 None。
    """
    valid = []
    for i, v in enumerate(volts or ()):
        if fresh is not None and (i >= len(fresh) or fresh[i] is not True):
            continue
        if _num(v) and V_MIN <= float(v) <= V_MAX:
            valid.append(float(v))
    n = len(valid)
    if n < 5:
        return None, n
    xs = sorted(valid)
    if n >= 9:
        mid = xs[3:-3]
        return sum(mid) / len(mid), n
    return _median(xs), n


def robotd_volts(bus):
    """robot.busStatus → (15 颗电压, 15 颗 fresh)。读不到回 (None, None)。"""
    if not isinstance(bus, dict):
        return None, None
    native = bus.get('native')
    if not isinstance(native, dict):
        return None, None
    joints = native.get('joints')
    if not isinstance(joints, list) or not joints:
        return None, None
    js = [j if isinstance(j, dict) else {} for j in joints]
    return [j.get('volts') for j in js], [j.get('feedback_fresh') is True for j in js]


def preset_is_bench(path=SETTINGS_PATH):
    """Studio 电池设置是不是「台架电源（不算电量）」。文件不存在/坏了 → False（按电池算）。"""
    try:
        with open(path, encoding='utf-8') as f:
            data = json.load(f)
    except (OSError, ValueError):
        return False
    return isinstance(data, dict) and data.get('preset') == 'bench'


class BatteryWatcher:
    """低电量状态机：feed 一拍电压 → 输出该播的提醒事件（或 None）；next_wait_s() 给下一拍定节奏。"""

    def __init__(self, clock=time.monotonic, low_pct=LOW_PCT, critical_pct=CRITICAL_PCT,
                 low_clear_pct=LOW_CLEAR_PCT, critical_clear_pct=CRITICAL_CLEAR_PCT,
                 hold_s=HOLD_S, repeat_s=REPEAT_S, window_s=WINDOW_S, gap_s=GAP_S):
        self.clock = clock
        self.low_pct = low_pct
        self.critical_pct = critical_pct
        self.low_clear_pct = low_clear_pct
        self.critical_clear_pct = critical_clear_pct
        self.hold_s = hold_s
        self.repeat_s = repeat_s
        self.window_s = window_s
        self.gap_s = gap_s
        self._last_alert = {}
        self.reset()

    # ---- 状态 ----

    def reset(self, keep_cooldown=True):
        """清空窗口和进行中的计时（数据断流/切台架电源）。默认保留 5 分钟冷却，免得断流后反复响。"""
        self._samples = deque()      # (t, 电压)
        self._last_valid_at = None
        self.state = 'ok'            # 'ok' | 'low' | 'critical'（已确认的等级）
        self._pending = None         # 正在持续的候选等级
        self._pending_since = None
        self.last_pct = None
        self.last_volts = None
        if not keep_cooldown:
            self._last_alert = {}

    def _gapped(self, now):
        return self._last_valid_at is not None and now - self._last_valid_at > self.gap_s

    def _candidate(self, pct):
        """带滞回的候选等级：降级必须越过恢复线，升级立刻算数（升到 10% 以下不受 18% 线影响）。"""
        if self.state == 'critical':
            if pct > self.low_clear_pct:
                return 'ok'
            if pct > self.critical_clear_pct:
                return 'low'
            return 'critical'
        if self.state == 'low':
            if pct > self.low_clear_pct:
                return 'ok'
            if pct <= self.critical_pct:
                return 'critical'
            return 'low'
        if pct <= self.critical_pct:
            return 'critical'
        if pct <= self.low_pct:
            return 'low'
        return 'ok'

    @property
    def pending(self):
        """正在确认中的候选等级（读到低于阈值、还没满 HOLD_S）；没有 → None。"""
        return self._pending

    def next_wait_s(self):
        """下一拍等多久：有候选在确认中 → CONFIRM_S（30 秒复查）；否则 POLL_S（稳态 5 分钟）。"""
        return CONFIRM_S if self._pending else POLL_S

    # ---- 一拍 ----

    def tick(self, now, bus):
        """喂一拍（robot.busStatus 的结果，或 None）；返回提醒事件或 None。"""
        volts, fresh = robotd_volts(bus) if bus is not None else (None, None)
        v, _n = trimmed(volts, fresh) if volts is not None else (None, 0)

        if v is None:
            if self._gapped(now):
                self.reset()
            return None
        if self._gapped(now):   # 断流后回来：重新起步，重新计 30 秒
            self.reset()

        self._last_valid_at = now
        self._samples.append((now, v))
        while self._samples and now - self._samples[0][0] > self.window_s:
            self._samples.popleft()
        filt = _median([x for _, x in self._samples])
        pct = soc_from_pack(filt)
        self.last_volts = filt
        self.last_pct = pct
        if pct is None:
            return None

        cand = self._candidate(pct)
        if cand == self.state:
            self._pending = None
            self._pending_since = None
        elif self._pending != cand:
            self._pending = cand
            self._pending_since = now
        elif now - self._pending_since >= self.hold_s:
            self.state = cand
            self._pending = None
            self._pending_since = None

        return self._maybe_alert(now, pct, filt)

    def _maybe_alert(self, now, pct, volts):
        level = self.state
        if level == 'ok':
            return None
        last = self._last_alert.get(level)
        if last is not None and now - last < self.repeat_s:
            return None
        self._last_alert[level] = now
        return {'level': level,
                'phrase': PHRASE_CRITICAL if level == 'critical' else PHRASE_LOW,
                'pct': round(pct, 1), 'volts': round(volts, 2)}
