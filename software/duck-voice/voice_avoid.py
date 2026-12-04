"""本地避障反射：ToF（VL53L5CX 8×8 多区）＋NPU 检测 → 停/转向，优先级高于一切命令源。

纯本地、断网可用，不依赖云端延迟；硬实时平衡仍在 robotd（Rust），本模块是监督层
（poll 传感器 → 发 robot.stop）。设计见 docs/端到端语音方案.md §13。传感器用现有 ToF＋单目，不加硬件。
"""
import time

# 默认分区：VL53L5CX 8×8=64 区，按安装朝向可配。前左/前中/前右＋地面（落差）。
DEFAULT_LAYOUT = {
    'left': [0, 1, 8, 9],
    'center': [2, 3, 4, 5, 10, 11, 12, 13],
    'right': [6, 7, 14, 15],
    'ground': list(range(48, 64)),
}


def _min_region(zones, indices):
    """取某分区的最小有效距离（mm）；忽略 0/负值/越界（无回波）。无有效值返回 None。"""
    vals = [zones[i] for i in indices
            if i < len(zones) and isinstance(zones[i], (int, float)) and zones[i] > 0]
    return min(vals) if vals else None


class AvoidanceReflex:
    """把 ToF 分区距离＋NPU 检测归一成避障决策。

    near_mm：前向近距障碍阈值；cliff_mm：地面落差阈值（地面距离超此值视为悬空）。
    返回 {'action': 'clear'|'stop'|'steer_left'|'steer_right', 'reason', 'source'}。
    """
    def __init__(self, near_mm=300, cliff_mm=600, layout=None):
        self.near_mm = near_mm
        self.cliff_mm = cliff_mm
        self.layout = layout or DEFAULT_LAYOUT

    def decide(self, zones, detections=None):
        zones = zones or []
        left = _min_region(zones, self.layout['left'])
        center = _min_region(zones, self.layout['center'])
        right = _min_region(zones, self.layout['right'])
        ground = _min_region(zones, self.layout['ground'])

        # 1) 落差最高优先：地面区距离突然变大 → 停（防摔）。
        if ground is not None and ground > self.cliff_mm:
            return {'action': 'stop', 'reason': '前方落差', 'source': 'tof'}

        # 2) NPU 视觉中心障碍（置信度达标）→ 停，补充 ToF 盲区。
        for d in (detections or []):
            if d.get('region') == 'center' and d.get('confidence', 0) >= 0.5:
                return {'action': 'stop', 'reason': '视觉检测到前方障碍', 'source': 'npu'}

        blocked = lambda v: v is not None and v < self.near_mm
        # 3) 前中障碍：往较空旷一侧转向；两侧都近 → 停。
        if blocked(center):
            l = left if left is not None else float('inf')
            r = right if right is not None else float('inf')
            if l < self.near_mm and r < self.near_mm:
                return {'action': 'stop', 'reason': '前方障碍，两侧均近', 'source': 'tof'}
            return {'action': 'steer_left' if l >= r else 'steer_right',
                    'reason': '前方障碍，向空旷侧避', 'source': 'tof'}
        # 4) 单侧障碍：向另一侧避；两侧都近 → 停。
        if blocked(left) and blocked(right):
            return {'action': 'stop', 'reason': '两侧障碍', 'source': 'tof'}
        if blocked(left):
            return {'action': 'steer_right', 'reason': '左侧障碍', 'source': 'tof'}
        if blocked(right):
            return {'action': 'steer_left', 'reason': '右侧障碍', 'source': 'tof'}
        return {'action': 'clear', 'reason': None, 'source': None}


class AvoidanceSupervisor:
    """监督反射：poll 传感器，clear→障碍跳变时发 robot.stop（反射急停，不刷屏）。

    sensors：可调用，返回 (zones, detections)。robot：async call 接口。
    转向建议由决策携带，供运动规划用；安全默认先停。
    """
    def __init__(self, robot, sensors, reflex=None, clock=time.monotonic):
        self.robot = robot
        self.sensors = sensors
        self.reflex = reflex or AvoidanceReflex()
        self.clock = clock
        self.last_action = 'clear'
        self.stops = 0

    async def tick(self):
        zones, detections = self.sensors()
        decision = self.reflex.decide(zones, detections)
        # 仅在「由安全转危险」的跳变发一次 stop，避免持续刷屏。
        if decision['action'] != 'clear' and self.last_action == 'clear':
            await self.robot.call('robot.stop', {})
            self.stops += 1
        self.last_action = decision['action']
        return decision
