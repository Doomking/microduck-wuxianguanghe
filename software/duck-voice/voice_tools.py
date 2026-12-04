"""受控工具执行器：活跃手柄仲裁＋模式/扭矩守卫＋robotd RPC＋卸力回读＋关机维护守卫。

duck-voice 是独立服务，直调 robotd（类比 duck-echo PostureCommands），不经 Studio pad.handle。
robot 客户端接口：``async call(method, params) -> dict``（生产用 JSON-RPC，测试用假 robot）。
站/坐编排骨架镜像 duck-echo/ai_tools；仿真验证仲裁/守卫/回读/维护等关键安全行为。
"""
import asyncio
import time

from duck_voice import is_motion_tool, pad_active

# 运动控制模式判据（与 ai_tools.guard 一致）。
MOTION_MODE = 'motion'
CONTROL_PHASE = 'control'


def torque_on(bus):
    """扭矩是否经回读确认开启（红线：只认回读，不认请求回执）。"""
    return (bus or {}).get('native', {}).get('torque_state_confirmed') is True


class ToolExecutor:
    """把模型工具调用翻译成受守卫的 robotd 动作。

    pad_state：可调用，返回 (buttons, axes, activity_at)；None 表示无手柄信息。
    maintenance：可调用，返回阻塞原因（软件更新/标定中）或 None。
    """
    def __init__(self, robot, pad_state=None, clock=time.monotonic, pad_window=1.0,
                 maintenance=None, timeout=8.0, poll=0.1, avoidance=None):
        self.robot = robot
        self.pad_state = pad_state
        self.avoidance = avoidance  # 可调用→避障决策；最高优先，否决一切运动源
        self.clock = clock
        self.pad_window = pad_window
        self.maintenance = maintenance
        self.timeout = timeout
        self.poll = poll

    async def _bus(self):
        return await self.robot.call('robot.busStatus', {})

    async def execute(self, name, args):
        """执行一个工具调用，返回 {'accepted': bool, ...}。运动工具先过活跃仲裁与守卫。"""
        args = args or {}
        # 非运动工具：声音/摄像头/头部，不做运动仲裁（卸力着也能叫）。
        if name == 'duck_sound':
            return await self.robot.call('robot.sound', {'tag': args.get('tag')})
        if name == 'duck_camera':
            return {'accepted': True, 'image': None}  # 集成：mediad 抽帧
        if not is_motion_tool(name):
            return {'accepted': False, 'reason': f'未知工具 {name}'}

        # 0) 避障反射最高优先：障碍/落差 → 否决运动（手柄/语音一切源都让位）。
        if self.avoidance is not None:
            decision = self.avoidance()
            if decision.get('action') != 'clear':
                return {'accepted': False, 'avoided': True, 'reason': decision.get('reason') or '避障反射否决运动'}

        # 1) 活跃手柄仲裁：手柄正在操作 → 运动让位（对话不受影响，由上层保证）。
        if self.pad_state is not None:
            buttons, axes, activity_at = self.pad_state()
            if pad_active(buttons, axes, activity_at, self.clock(), self.pad_window):
                return {'accepted': False, 'yielded': True, 'reason': '手柄正在操控，运动暂缓'}

        # 2) 模式守卫：须运动控制模式。
        bus = await self._bus()
        if bus.get('mode') != MOTION_MODE or bus.get('phase') != CONTROL_PHASE:
            return {'accepted': False, 'reason': '当前不是运动控制模式，未执行动作'}

        # 3) 电源类特殊路径（卸力不需上力；关机查维护阻塞）。
        if name == 'duck_relax':
            return await self._relax()
        if name == 'duck_shutdown':
            return await self._shutdown()

        # 4) 扭矩守卫：运动须上力（站姿例外，可由 robot.init 拉起）。
        if name != 'duck_stand' and not torque_on(bus):
            return {'accepted': False, 'reason': '当前未使能或准备状态已改变，动作已取消'}

        # 5) 工具→RPC 映射。
        if name == 'duck_stop':
            return await self.robot.call('robot.stop', {})
        if name == 'duck_start_walk':
            return await self.robot.call('robot.enable', {'on': True, 'toggle': False})
        if name == 'duck_skill':
            return await self.robot.call('robot.do', {'skill': args.get('skill')})
        if name in ('duck_stand', 'duck_sit'):
            return await self._sit_stand(name)
        # duck_move / duck_step / duck_spin → 速度脉冲（结束自动停由上层/robotd 保证）。
        vx, vy, vyaw = self._velocity(name, args)
        return await self.robot.call('robot.move', {'vx': vx, 'vy': vy, 'vyaw': vyaw})

    @staticmethod
    def _velocity(name, args):
        """把 move/step/spin 归一成速度三元组（与 ai_tools 限幅一致）。"""
        if name == 'duck_step':
            v, w = 0.12, 0.5
            return {'forward': (v, 0, 0), 'backward': (-v, 0, 0), 'left': (0, v, 0),
                    'right': (0, -v, 0), 'turn_left': (0, 0, w), 'turn_right': (0, 0, -w)}.get(args.get('direction'), (0, 0, 0))
        if name == 'duck_spin':
            w = 0.5
            return (0, 0, w) if args.get('direction') == 'left' else (0, 0, -w)
        return (args.get('vx', 0), args.get('vy', 0), args.get('vyaw', 0))

    async def _sit_stand(self, name):
        """站/坐：sit_toggle 切换＋回读 sitting 到位（骨架镜像 duck-echo）。"""
        desired = name == 'duck_sit'
        pol = await self.robot.call('robot.policies', {})
        if pol.get('sitting') is desired:
            return {'accepted': True, 'changed': False}
        await self.robot.call('robot.do', {'skill': 'sit_toggle'})
        deadline = self.clock() + self.timeout
        while self.clock() < deadline:
            pol = await self.robot.call('robot.policies', {})
            if pol.get('sitting') is desired:
                return {'accepted': True, 'changed': True}
            await asyncio.sleep(self.poll)
        return {'accepted': False, 'reason': '未读回坐站到位状态'}

    async def _relax(self):
        """卸力：发 robot.relax 后回读扭矩真关才算成功（红线：只认回读）。"""
        await self.robot.call('robot.relax', {})
        deadline = self.clock() + self.timeout
        while self.clock() < deadline:
            if not torque_on(await self._bus()):
                return {'accepted': True, 'relaxed': True}
            await asyncio.sleep(self.poll)
        return {'accepted': False, 'reason': '卸力后未回读到扭矩关闭'}

    async def _shutdown(self):
        """关机：先查维护阻塞（更新/标定中禁止），再 robot.shutdown（坐→卸力→断电由 robotd 编排）。"""
        if self.maintenance is not None:
            why = self.maintenance()
            if why:
                return {'accepted': False, 'reason': why}
        return await self.robot.call('robot.shutdown', {})
