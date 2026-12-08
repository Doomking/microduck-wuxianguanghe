"""本地避障反射：ToF（VL53L5CX 8×8 多区）＋NPU 检测 → 停/转向，优先级高于一切命令源。

纯本地、断网可用，不依赖云端延迟；硬实时平衡仍在 robotd（Rust），本模块是监督层
（poll 传感器 → 发 robot.stop）。设计见 docs/端到端语音方案.md §13。传感器用现有 ToF＋单目，不加硬件。
"""
import time

# 默认分区：VL53L5CX 8×8=64 区，按安装朝向可配。前左/前中/前右＋地面（落差）。
# 实测朝向：障碍物（手）落在 8×8 网格的第 7 列（11~36mm），即传感器正前方。
# 因此正前方区域 = 第 7 列；地面分区在未实测确认前往下，不启用（避免误判）。
# 实测朝向：正前方 = 第 0 列（手放正前方时该列距离从背景 ~588mm 显著变小）；
# 第 7 列 2~25mm 是传感器自身盲区遮挡，须忽略（<30mm 视为无效）。
DEFAULT_LAYOUT = {
    'front': [0, 8, 16, 24, 32, 40, 48, 56],
}


def _min_region(zones, indices):
    """取某分区的最小有效距离（mm）；忽略 0/负值/越界（无回波）。无有效值返回 None。"""
    vals = [zones[i] for i in indices
            if i < len(zones) and isinstance(zones[i], (int, float)) and zones[i] > 0]
    return min(vals) if vals else None


class AvoidanceReflex:
    """把 ToF 分区距离＋NPU 检测归一成避障决策。

    near_mm：正前方近距障碍阈值（默认 60mm≈6cm，只看正前方中心）；
    cliff_mm：地面落差阈值（地面距离超此值视为悬空，防摔）。
    返回 {'action': 'clear'|'stop', 'reason', 'source'}。
    """
    def __init__(self, near_mm=60, cliff_mm=600, layout=None):
        self.near_mm = near_mm
        self.cliff_mm = cliff_mm  # 保留参数兼容；地面分区未启用
        self.layout = layout or DEFAULT_LAYOUT

    def decide(self, zones, detections=None):
        zones = zones or []
        front = _min_region(zones, self.layout['front'])  # 只看正前方（实测第 7 列）

        # NPU 视觉中心障碍（置信度达标）→ 停，补充 ToF 盲区。
        for d in (detections or []):
            if d.get('region') == 'center' and d.get('confidence', 0) >= 0.5:
                return {'action': 'stop', 'reason': '视觉检测到前方障碍', 'source': 'npu'}

        # 只看正前方：< 6cm → 停；其余不否决。
        if front is not None and front < self.near_mm:
            return {'action': 'stop', 'reason': '正前方障碍', 'source': 'tof'}
        return {'action': 'clear', 'reason': None, 'source': None}


class AvoidanceSupervisor:
    """监督反射：poll 传感器，clear→障碍跳变时发 robot.stop（反射急停，不刷屏）。

    sensors：可调用，返回 (zones, detections)。robot：async call 接口。
    转向建议由决策携带，供运动规划用；安全默认先停。
    """
    def __init__(self, robot, sensors, reflex=None, clock=time.monotonic, confirm=3):
        self.robot = robot
        self.sensors = sensors
        self.reflex = reflex or AvoidanceReflex()
        self.clock = clock
        self.confirm = confirm  # 连续 N 帧同一判定才切换，防 ToF 帧抖动误停/误放
        self._pending = 'clear'
        self._count = 0
        self.last_action = 'clear'
        self.last_decision = {'action': 'clear'}  # 供 executor.avoidance 否决新运动命令
        self.stops = 0

    async def tick(self):
        zones, detections = self.sensors()
        raw = self.reflex.decide(zones, detections)['action']
        # 滞後：连续 confirm 帧同一动作才认定（过滤 ToF 单帧抖动）。
        if raw == self._pending:
            self._count += 1
        else:
            self._pending = raw
            self._count = 1
        if self._count < self.confirm:
            return self.last_decision
        decision = {'action': raw, 'reason': '正前方障碍' if raw == 'stop' else None,
                    'source': 'tof' if raw == 'stop' else None}
        # 仅在「由安全转危险」的跳变发一次 stop，避免持续刷屏。
        if decision['action'] != 'clear' and self.last_action == 'clear':
            await self.robot.call('robot.stop', {})
            self.stops += 1
        self.last_action = decision['action']
        self.last_decision = decision
        return decision
