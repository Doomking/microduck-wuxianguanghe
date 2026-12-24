"""受控工具执行器：避障/手柄仲裁＋模式守卫＋上电全链路运动准备＋robotd RPC＋卸力回读＋关机维护守卫。

duck-voice 独立服务直调 robotd（不经 Studio pad.handle）。运动准备镜像两处已验证逻辑：
- 站姿/启策略：duck-echo voice_commands.PostureCommands（robot.init 从卸力站起→等回读→stop/enable 重试启策略）。
- 走路准备：Studio ai_tools.prepare_group（stop+pose 清残留→站起→robot.setMode 切 walk→启策略）。
robot 客户端接口：``async call(method, params) -> dict``（生产 JSON-RPC，测试假 robot）。
红线：扭矩只认回读；避障最高优先；活跃手柄让位；更新/标定阻塞运动。
"""
import asyncio
import time

from duck_voice import is_motion_tool, pad_active
from voice_avoid import approaches_front

MOTION_MODE = 'motion'
CONTROL_PHASE = 'control'

# 启策略窗口/重试（照 PostureCommands）：robot.enable 只是收下请求，IMU 收敛后才真启动，
# 站姿/反馈未稳时主程序连续拒（_POLICY_SETTLING 那些原因），值得过会儿再试。
POLICY_START_S = 3.0
POLICY_RETRY_S = 0.5
_POLICY_SETTLING = ('不能进入保持', '确认实际 HOME', '实际 HOME', '关节实际位置', '舵机反馈',
                    '反馈已过期', '直立姿态', '请回 HOME', '扶正', 'IMU')


def torque_on(bus):
    """扭矩是否经回读确认开启（红线：只认回读，不认请求回执）。"""
    return (bus or {}).get('native', {}).get('torque_state_confirmed') is True


def _policy_settling(reason):
    """这个拒绝是不是「还在等姿态/反馈稳定」——值得重试；别的（没装策略/更新）立刻报。"""
    return any(word in (reason or '') for word in _POLICY_SETTLING)


def _policy_refusal(bus):
    """主程序为什么没把策略开起来：busStatus 的 last_enable_refusal / home_start_guard.reason。"""
    if not isinstance(bus, dict):
        return None
    why = bus.get('last_enable_refusal')
    if isinstance(why, str) and why:
        return why
    guard = bus.get('home_start_guard')
    if isinstance(guard, dict) and isinstance(guard.get('reason'), str) and guard['reason']:
        return guard['reason']
    return None


# 鸭叫音效（与 Studio ai_tools.SOUNDS 对齐；wheee 是手柄按住的长音，语音不提供）。
SOUNDS = ['alarm', 'greet', 'inquire', 'peck', 'chirp', 'coo']
# 每次只叫一声：时长用于嘴巴张合与上行静音窗口（chirp 同 duck-echo .45s；alarm 为保守估计）。
SOUND_PLAYBACK_S = {'chirp': 0.45, 'alarm': 1.8, 'greet': 1.5, 'inquire': 0.85,
                    'coo': 1.8, 'peck': 0.6}
SOUND_MUTE_GRACE_S = 0.4
MOUTH_OPEN = {'chirp': 0.35, 'alarm': 0.65}
MOUTH_STEP_S = 0.1


class ToolExecutor:
    """把模型工具调用翻译成受守卫的 robotd 动作（含上电全链路运动准备）。

    pad_state：可调用→(buttons, axes, activity_at)；None 无手柄信息。
    maintenance：可调用→阻塞原因（更新/标定中）或 None。
    avoidance：可调用→避障决策；最高优先，否决一切运动源。
    sleep：异步睡眠（注入便于测试）；clock：单调时钟。
    volume：音量控制器（同步接口 execute(action, level)）；None 表示未接入。
    """
    def __init__(self, robot, pad_state=None, clock=time.monotonic, pad_window=1.0,
                 maintenance=None, timeout=8.0, poll=0.1, avoidance=None, sleep=asyncio.sleep,
                 camera=None, volume=None):
        self.robot = robot
        self.pad_state = pad_state
        self.avoidance = avoidance
        self.clock = clock
        self.pad_window = pad_window
        self.maintenance = maintenance
        self.timeout = timeout
        self.poll = poll
        self.sleep = sleep
        self.camera = camera  # 异步取帧回调→data URL；None 表示无摄像头
        self.volume = volume
        # 后台嘴巴任务强引用：事件循环只弱引用 task，不持有会被 GC 中途回收。
        self._tasks = set()

    async def _bus(self):
        return await self.robot.call('robot.busStatus', {})

    async def _request(self, method, params=None):
        """发请求并把「固件拒绝」翻成异常（照 PostureCommands.request）：accepted 非 True 即拒。"""
        result = await self.robot.call(method, params or {})
        if isinstance(result, dict) and result.get('accepted') is not True:
            raise RuntimeError(str(result.get('reason') or method + ' was refused'))
        return result

    async def _state(self):
        """读坐站策略＋母线，要求运动控制模式（照 PostureCommands.state）。"""
        pol = await self.robot.call('robot.policies', {})
        bus = await self._bus()
        if not isinstance(pol.get('sitting'), bool):
            raise RuntimeError('cannot read current sitting state')
        if bus.get('mode') != MOTION_MODE or bus.get('phase') != CONTROL_PHASE:
            raise RuntimeError('robot is not in motion control mode')
        return pol, bus

    async def _volume(self, action, level):
        if self.volume is None:
            return {'accepted': False, 'reason': '音量控制未接入'}
        try:
            return await asyncio.to_thread(self.volume.execute, action, level)
        except Exception as error:
            return {'accepted': False, 'reason': '音量控制失败：%s' % error}

    async def _sound(self, tag):
        """叫一声：只播一次；成功后启动后台嘴巴张合，并给上行静音窗口。"""
        if tag not in SOUNDS:
            return {'accepted': False, 'reason': '不支持的声音：%s' % (tag,)}
        try:
            result = await self.robot.call('robot.sound', {'tag': tag})
        except Exception as error:
            return {'accepted': False, 'reason': '播叫失败：%s' % error}
        if not isinstance(result, dict):
            result = {'accepted': True, 'result': result}
        if result.get('accepted') is False:
            return result
        out = dict(result)
        out.setdefault('accepted', True)
        out['tag'] = tag
        out['mute_s'] = SOUND_PLAYBACK_S.get(tag, 0.6) + SOUND_MUTE_GRACE_S
        await self._start_mouth(tag)
        return out

    async def _start_mouth(self, tag):
        """上一次叫声的嘴巴任务还没结束就先停掉并等它合嘴（每次只叫一声，不叠加）。"""
        old = [t for t in self._tasks if not t.done()]
        for task in old:
            task.cancel()
        for task in old:
            try:
                await task
            except BaseException:
                pass
        task = asyncio.create_task(self._mouth_loop(tag))
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    async def _mouth_notify(self, opening):
        """robot.mouth 是通知（不带 id、不回话）；假 robot 没有 notify 时退回 call。"""
        notify = getattr(self.robot, 'notify', None)
        if notify is not None:
            await notify('robot.mouth', {'open': opening})
        else:
            await self.robot.call('robot.mouth', {'open': opening})

    async def _mouth_loop(self, tag):
        """叫声期间后台张合嘴巴；结束/异常/被顶替都合上，嘴巴失败不影响叫声。"""
        duration = SOUND_PLAYBACK_S.get(tag, 0.6)
        opening = MOUTH_OPEN.get(tag, 0.5)
        cycles = max(1, int(round(duration / (MOUTH_STEP_S * 2))))
        try:
            for _ in range(cycles):
                await self._mouth_notify(opening)
                await self.sleep(MOUTH_STEP_S)
                await self._mouth_notify(0)
                await self.sleep(MOUTH_STEP_S)
        except asyncio.CancelledError:
            pass  # 被新的叫声顶替：仍然走 finally 合嘴
        except Exception:
            pass  # 嘴舵机拒绝/断线不能影响已经成功的叫声
        finally:
            try:
                await self._mouth_notify(0)
            except BaseException:
                pass

    async def execute(self, name, args):
        """执行一个工具调用，返回 {'accepted': bool, ...}。运动工具先过避障/手柄/模式守卫。"""
        args = args or {}
        # 非运动工具：声音/音量/摄像头，不做运动仲裁（卸力着也能叫、也能调音量）。
        if name == 'duck_sound':
            return await self._sound(args.get('tag'))
        if name == 'duck_volume':
            return await self._volume(args.get('action'), args.get('level'))
        if name == 'duck_camera':
            if self.camera is None:
                return {'accepted': False, 'reason': '摄像头未接入'}
            try:
                image = await self.camera()
                return {'accepted': True, 'image': image}
            except Exception as error:
                return {'accepted': False, 'reason': f'摄像头取图失败：{error}'[:200]}
        if not is_motion_tool(name):
            return {'accepted': False, 'reason': f'未知工具 {name}'}

        # 0) 避障反射最高优先：障碍/落差 → 否决会*接近*障碍的移动命令。
        # 站/坐/卸力是姿态变化不位移，不被避障否决（否则被围住时连站都站不了）。
        # 后退/原地转同样不否决：ToF 只看前方，拦它们等于把怼墙变成死局（见 approaches_front）。
        if self.avoidance is not None and name in ('duck_move', 'duck_step', 'duck_spin', 'duck_start_walk'):
            if approaches_front(name, self._velocity(name, args)):
                decision = self.avoidance()
                if decision.get('action') != 'clear':
                    return {'accepted': False, 'avoided': True,
                            'reason': decision.get('reason') or '避障反射否决运动'}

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

        # 4) 停止：须站着、上着劲、回过中（照 PostureCommands.stop），不卸力。
        if name == 'duck_stop':
            if not torque_on(bus):
                return {'accepted': False, 'reason': '当前未使能或准备状态已改变，动作已取消'}
            return await self.robot.call('robot.stop', {})

        # 5) 站/坐：完整姿态流程（含上电 robot.init 从卸力站起）。
        if name == 'duck_stand':
            return await self._stand()
        if name == 'duck_sit':
            return await self._sit()

        # 6) 技能：站好、策略在跑才做（照 PostureCommands._require_driving）。
        if name == 'duck_skill':
            ready = await self._ensure_driving()
            if not ready.get('accepted'):
                return ready
            return await self.robot.call('robot.do', {'skill': args.get('skill')})

        # 7) 走路类（start_walk/move/step/spin）：先做准备（站起→切 walk→启策略），再执行。
        prep = await self._prepare_walk()
        if not prep.get('accepted'):
            return prep
        if name == 'duck_start_walk':
            return {'accepted': True, 'walking': True}  # 准备已启策略，等同中控「开始走」
        return await self._move_pulse(name, args)

    async def _ensure_policy(self):
        """站起后把走策略自己开起来（照 PostureCommands._ensure_policy）：窗口内 stop→enable 重试＋回读。"""
        deadline = self.clock() + POLICY_START_S
        next_try, last = 0.0, None
        while True:
            bus = await self._bus()
            if bus.get('policy_enabled') is True:
                return
            now = self.clock()
            if now >= next_try:
                try:
                    await self._request('robot.stop')
                    await self._request('robot.enable', {'on': True, 'toggle': False})
                except RuntimeError as error:
                    last = str(error)
                    if not _policy_settling(last):
                        raise
                next_try = now + POLICY_RETRY_S
            if now >= deadline:
                raise RuntimeError(_policy_refusal(bus) or last or 'walking policy was not started')
            await self.sleep(self.poll)

    async def _stand(self):
        """站起来（照 PostureCommands stand）：卸力→robot.init；等回读站直＋上劲＋回中→启策略。"""
        try:
            pol, bus = await self._state()
        except RuntimeError as error:
            return {'accepted': False, 'reason': str(error)}
        torque = torque_on(bus)
        homed = pol.get('homed') is True or bus.get('homed') is True
        initialized = False
        try:
            if pol.get('sitting') is False and torque and homed:
                await self._ensure_policy()  # 已站立：仅确保策略在跑
                return {'accepted': True, 'changed': False, 'sitting': False}
            if pol.get('sitting') is False and not torque:
                await self._request('robot.init')  # 上电卸力态：形成站姿
                initialized = True
            else:
                if not torque or not homed:
                    return {'accepted': False, 'reason': 'robot must be upright and homed with torque confirmed'}
                if not any(isinstance(s, dict) and s.get('slot') == 'sitstand' and s.get('path') and not s.get('error')
                           for s in pol.get('slots', [])):
                    return {'accepted': False, 'reason': 'sit/stand policy is not installed'}
                if bus.get('policy_enabled') is not True:
                    if pol.get('sitting'):
                        return {'accepted': False, 'reason': 'sitting with policy off; use the existing recovery procedure'}
                    await self._ensure_policy()
                pol, _ = await self._state()
                if pol.get('sitting') is not False:
                    await self._request('robot.do', {'skill': 'sit_toggle'})
            deadline = self.clock() + self.timeout
            while True:
                pol, bus = await self._state()
                ready = pol.get('sitting') is False
                if initialized:
                    ready = ready and (pol.get('homed') is True or bus.get('homed') is True) and torque_on(bus)
                if ready:
                    await self._ensure_policy()
                    return {'accepted': True, 'changed': True, 'sitting': False}
                if self.clock() >= deadline:
                    return {'accepted': False, 'reason': 'posture request accepted but target state not confirmed'}
                await self.sleep(self.poll)
        except RuntimeError as error:
            return {'accepted': False, 'reason': str(error)}

    async def _sit(self):
        """坐下：站姿＋策略在跑时 sit_toggle 切换＋回读 sitting 到位。"""
        try:
            pol, bus = await self._state()
        except RuntimeError as error:
            return {'accepted': False, 'reason': str(error)}
        if pol.get('sitting') is True:
            return {'accepted': True, 'changed': False, 'sitting': True}
        if not torque_on(bus) or not (pol.get('homed') is True or bus.get('homed') is True):
            return {'accepted': False, 'reason': 'robot must be upright and homed with torque confirmed'}
        try:
            if bus.get('policy_enabled') is not True:
                await self._ensure_policy()
            await self._request('robot.do', {'skill': 'sit_toggle'})
            deadline = self.clock() + self.timeout
            while True:
                pol, _ = await self._state()
                if pol.get('sitting') is True:
                    return {'accepted': True, 'changed': True, 'sitting': True}
                if self.clock() >= deadline:
                    return {'accepted': False, 'reason': '未读回坐下到位状态'}
                await self.sleep(self.poll)
        except RuntimeError as error:
            return {'accepted': False, 'reason': str(error)}

    async def _ensure_driving(self):
        """技能前置（照 PostureCommands._require_driving）：站着、上劲、回中、策略在跑（必要时自启）。"""
        try:
            pol, bus = await self._state()
        except RuntimeError as error:
            return {'accepted': False, 'reason': str(error)}
        if not torque_on(bus) or not (pol.get('homed') is True or bus.get('homed') is True):
            return {'accepted': False, 'reason': 'robot must be upright and homed with torque confirmed'}
        if pol.get('sitting'):
            return {'accepted': False, 'reason': 'robot is sitting; stand up first'}
        try:
            if bus.get('policy_enabled') is not True:
                await self._ensure_policy()
        except RuntimeError as error:
            return {'accepted': False, 'reason': str(error)}
        return {'accepted': True}

    async def _prepare_walk(self):
        """走路准备（镜像 Studio prepare_group，脱离 PadOps）：清残留→必要时站起→切 walk→启策略。"""
        try:
            bus = await self._bus()
            await self.robot.call('robot.stop', {})
            await self.robot.call('robot.pose', {'active': False})  # 清残留身体覆盖，免得盖住步态输出
            pol = await self.robot.call('robot.policies', {})
            if not torque_on(bus) or bus.get('homed') is not True or pol.get('sitting') is True:
                stand = await self._stand()
                if not stand.get('accepted'):
                    return stand
            pol = await self.robot.call('robot.policies', {})
            mode = pol.get('mode')
            if mode not in ('walk', 'roller'):
                return {'accepted': False, 'reason': '读不到当前走路/轮滑模式，未执行动作'}
            if mode != 'walk':
                await self._request('robot.setMode', {'mode': 'walk'})
                deadline = self.clock() + self.timeout
                while True:
                    pol = await self.robot.call('robot.policies', {})
                    if pol.get('mode') == 'walk':
                        break
                    if self.clock() >= deadline:
                        return {'accepted': False, 'reason': '未读回目标运动模式，后续动作已取消'}
                    await self.sleep(self.poll)
            await self._ensure_policy()
            return {'accepted': True}
        except RuntimeError as error:
            return {'accepted': False, 'reason': str(error)}

    async def _move_pulse(self, name, args):
        """速度脉冲：按 seconds 周期发 robot.move，期间复查策略仍在跑，结束 robot.stop（照 Studio duck_move）。"""
        vx, vy, vyaw = self._velocity(name, args)
        # duck_move 核心参数全部为 0（模型漏给方向）→ 默认前进，保证「前进」不掉。
        if name == 'duck_move' and vx == 0 and vy == 0 and vyaw == 0:
            vx = 0.15
        # 行进中逐拍复查（动态障碍）同样只对*接近*方向生效，和命令时刻保持一致的口径，
        # 否则「后退」会在脉冲循环里被前向判据打断，用户看到的就是「让它退它也不动」。
        checking = self.avoidance is not None and approaches_front(name, (vx, vy, vyaw))
        seconds = max(3.0, min(10.0, float(args.get('seconds', 5.0))))  # 默认 5 秒，下限 3 防太短
        pulses = max(1, int(round(seconds / self.poll)))
        try:
            for _ in range(pulses):
                # 运动途中也检查避障（最高优先）：障碍/落差出现立即停，不被下一发 move 覆盖。
                if checking:
                    decision = self.avoidance()
                    if decision.get('action') != 'clear':
                        await self.robot.call('robot.stop', {})
                        return {'accepted': False, 'avoided': True,
                                'reason': decision.get('reason') or '避障反射中断行走'}
                bus = await self._bus()
                if bus.get('policy_motion_enabled', bus.get('policy_enabled')) is not True:
                    return {'accepted': False, 'reason': '行走策略已关闭，动作已取消'}
                await self.robot.call('robot.move', {'vx': vx, 'vy': vy, 'vyaw': vyaw})
                await self.sleep(self.poll)
        finally:
            try:
                await self.robot.call('robot.stop', {})
            except Exception:
                pass
        return {'accepted': True, 'moved': True, 'vx': vx, 'vy': vy, 'vyaw': vyaw}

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
        vx = args.get('vx', 0)
        vy = args.get('vy', 0)
        vyaw = args.get('vyaw', 0)
        # 明显转向值 → 纯转：屏蔽模型误加的前进分量（「向右转」曾被给 vx=0.15+vyaw-0.6 导致边转边走）。
        if abs(vyaw) >= 0.3:
            vx = 0
            vy = 0
        return (vx, vy, vyaw)

    async def _relax(self):
        """卸力：发 robot.relax 后回读扭矩真关才算成功（红线：只认回读）。"""
        await self.robot.call('robot.relax', {})
        deadline = self.clock() + self.timeout
        while self.clock() < deadline:
            if not torque_on(await self._bus()):
                return {'accepted': True, 'relaxed': True}
            await self.sleep(self.poll)
        return {'accepted': False, 'reason': '卸力后未回读到扭矩关闭'}

    async def _shutdown(self):
        """关机：先查维护阻塞（更新/标定中禁止），再 robot.shutdown（坐→卸力→断电由 robotd 编排）。"""
        if self.maintenance is not None:
            why = self.maintenance()
            if why:
                return {'accepted': False, 'reason': why}
        return await self.robot.call('robot.shutdown', {})


def _num(lo, hi):
    return {'type': 'number', 'minimum': lo, 'maximum': hi}


def tool_schemas():
    """模型工具清单（扁平 type/name/description/parameters，千问 Realtime 已验证可用）。

    描述写明「自动站起→切走路模型→启策略」，让模型知道上电态可直接调 duck_move/duck_stand，
    不必让用户手动先站再走。运动工具受避障/手柄/模式守卫；卸力/关机受维护守卫。
    """
    def fn(name, description, properties, required):
        return {'type': 'function', 'name': name, 'description': description,
                'parameters': {'type': 'object', 'properties': properties, 'required': required,
                               'additionalProperties': False}}
    return [
        fn('duck_stand', '站起来。上电卸力或策略未开也可调用，自动形成站姿并等站稳、开启策略；已站立则不重复动作。', {}, []),
        fn('duck_sit', '坐下。站着且策略在跑时切换坐姿并等坐稳。', {}, []),
        fn('duck_start_walk', '开始走：开启走路策略，等同中控「开始走」按钮，会自动站起并切到走路模型，但不发送前进速度。', {}, []),
        fn('duck_move', '行走或转向。用户每次说「前进/后退/左转/右转」都必须重新调用本工具并执行，不要因为之前有过避障提示就不调用、不要只口头回应。seconds 默认给 5，用户要持续走就给到 8~10，宁长勿短。',
           {'vx': _num(-.15, .15), 'vy': _num(-.1, .1), 'vyaw': _num(-.6, .6), 'seconds': _num(.2, 10)}, ['vx']),
        fn('duck_step', '走一小步：向指定方向推到底保持约 1 秒再回中。仅当用户明确说「走一步/走一小步」时用；持续「前进/左转/右转」请用 duck_move 并给足 seconds。',
           {'direction': {'type': 'string', 'enum': ['forward', 'backward', 'left', 'right', 'turn_left', 'turn_right']}}, ['direction']),
        fn('duck_spin', '原地转完整一圈 360 度，到达后自动停止。转圈用此工具，不要用 duck_move 猜时间。',
           {'direction': {'type': 'string', 'enum': ['left', 'right']}}, ['direction']),
        fn('duck_stop', '停止行走，不卸力。', {}, []),
        fn('duck_skill', '执行已安装技能（如前滚翻 roulade、低头捡东西 ground_pick）。须站好、策略在跑。',
           {'skill': {'type': 'string'}}, ['skill']),
        fn('duck_sound', '播放鸭叫声音，每次只叫一声（禁止连续叫或循环）。用户说「叫一声/叫一下/嘎一声」用 chirp；说「喊一声/喊一下/喊叫/大叫/吼一声」用 alarm；其他按语义选。卸力时也能叫。',
           {'tag': {'type': 'string', 'enum': SOUNDS}}, ['tag']),
        fn('duck_volume', '控制鸭子喇叭输出音量（只影响喇叭播放，不改变麦克风增益/收音灵敏度）。用户明确要求调音量、调大/调小、静音或取消静音时必须调用，不能只口头回复。action=set 需给 level（0–100）；up/down 每次 ±10；mute 静音；unmute 取消静音。设置音量会自动取消静音。',
           {'action': {'type': 'string', 'enum': ['set', 'up', 'down', 'mute', 'unmute']},
            'level': _num(0, 100)}, ['action']),
        fn('duck_relax', '卸力（放松电机），会回读确认扭矩真关。用户必须完整说出「确认卸力」这一整句才可调用；只说「卸力/确认/好/确定」都不行，调了也会被本地拒绝。', {}, []),
        fn('duck_shutdown', '关机。软件更新/标定中会被拒绝；由主程序编排坐→卸力→断电。用户必须完整说出「确认关机」这一整句才可调用；只说「关机/确认/好/确定」都不行，调了也会被本地拒绝。', {}, []),
        fn('duck_camera', '获取摄像头当前画面（每次调用都是此刻新拍的一帧）。用户的话只要是在问眼前/画面/摄像头里有什么、是什么（如「你看到什么」「你看到了什么」「现在看到了什么」「你前面是什么」「当前的画面是什么」「这是什么」「我手里是什么」「看看周围」「帮我看看」等，说法不固定，按语义判断），就必须调用，不能凭之前的对话直接回答；系统把实时图片传给模型。', {}, []),
    ]
