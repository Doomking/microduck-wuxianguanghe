"""端到端语音 WSS 客户端＋会话编排（OpenAI Realtime 兼容）。

RealtimeClient：薄 websockets 客户端（连接/发/收/关）。
VoiceSession：协议编排——session.update 建会话、收服务端事件、执行工具、按响应分流
（运动→固定短语并抑制模型音频；对话→模型音频）。音频采集/播放经回调注入（集成接 ALSA）。

危险操作（卸力/关机）的确认门在本地代码里（voice_confirm）：模型调用前必须有用户原话
「确认卸力」/「确认关机」换来的一次性票；没有票就拒绝，executor 根本不会被调用。
"""
import asyncio
import json

import websockets

from duck_voice import (session_update, tool_result_item, route_response, image_append,
                        audio_append, CAMERA_SILENCE_PCM_B64)
from motion_intent import from_text
from voice_confirm import ConfirmationGate, DANGEROUS_TOOLS, denial_reason


class RealtimeClient:
    """薄 WSS 客户端。鉴权走握手头；url 已含 ?model=。"""
    def __init__(self, url, headers=None):
        self.url = url
        self.headers = headers or {}
        self.ws = None

    async def connect(self):
        # websockets 15.x 用 additional_headers 传握手头。
        # max_size 提到 8MB：摄像头 PNG 约 1.1MB，默认 1MB 会 1009 拒绝发图。
        self.ws = await websockets.connect(self.url, additional_headers=self.headers, max_size=8 * 1024 * 1024)

    async def send(self, ev):
        await self.ws.send(json.dumps(ev, ensure_ascii=False))

    async def recv(self):
        return json.loads(await self.ws.recv())

    async def close(self):
        if self.ws is not None:
            await self.ws.close()
            self.ws = None


class VoiceSession:
    """会话编排：建会话→处理服务端事件→执行工具→响应分流。

    play_audio：回调，播模型音频（base64 PCM）。
    play_phrase：回调，播固定确认短语（预录 WAV key）。
    fixed_enabled：运动指令是否用固定短语（配置 fixed_phrase）。
    confirm_gate：危险操作确认票（测试可注入时钟快进 TTL）。
    """
    def __init__(self, client, executor, config, play_audio, play_phrase, tools=None,
                 confirm_gate=None):
        self.client = client
        self.executor = executor
        self.config = config
        self.play_audio = play_audio
        self.play_phrase = play_phrase
        self.tools = tools or []
        self.fixed_enabled = config.get('fixed_phrase', True)
        self.executed = []  # 记录执行过的工具（测试/诊断）
        self.last_user_text = ''  # 最近一句用户原话，参数兜底定方向用
        self.tool_seen = False
        self.confirm_gate = confirm_gate or ConfirmationGate()
        # 摄像头回合：duck_camera 的当前帧不能走 conversation.item.create（服务端拒图），
        # 要临时切 manual 把帧塞进输入图像缓冲再提交；期间暂停真实麦克风上行。
        # 状态机：None → armed → awaiting_manual → committing → responding → None（关会话）。
        # 切 turn_detection 的每一步都等服务端 session.updated 确认后再走下一步：
        # 不等确认就送图/commit/放开麦克风，服务端还按旧模式收流，真机报
        # 「active input belongs to a different input origin」(1007) 直接踢连接。
        # 视觉回复播完后**关掉这一整个云端会话**（返回 camera_end）：同会话里旧图会留在
        # 上下文，模型不调 duck_camera 就照着旧图复述（真机 10:42 复读蓝帽子事故）。
        # 新会话没有历史图，下一句视觉提问只能重新取当前帧。
        self.capture_pause = False   # True → voice_runtime 的 pump 丢弃麦克风帧
        self.camera_stage = None
        self.camera_image = None     # 本轮要送的那一帧（data URL 或裸 base64）
        self.camera_tool_done = False  # 工具调用那一轮的 response.done 已到（帧还没就绪时先记账）
        self.camera_task = None        # 后台取帧任务（不阻塞 recv 循环）

    async def setup(self):
        """连接并发 session.update，等 session.updated 确认。"""
        await self.client.connect()
        await self.client.send(session_update(self.config, self.tools))
        # 握手阶段可能先收 session.created，再收 session.updated。
        while True:
            ev = await self.client.recv()
            if ev.get('type') == 'session.updated':
                return ev
            if ev.get('type') == 'error':
                raise RuntimeError(f'会话建立失败：{ev.get("error")}')

    async def send_audio(self, pcm_b64):
        await self.client.send(audio_append(pcm_b64))

    async def _arm_camera_turn(self, image):
        """duck_camera 拿到当前帧：先记账，等工具调用那一轮 response.done 再真正起回合。

        不在工具调用中途就切 manual/提交：那一轮自己的 response.done 还在路上，
        容易把它的收尾当成「视觉回复结束」而提前切回 VAD，帧就白送了。
        反过来，帧比 response.done 慢（取帧 1–2 秒、工具轮几十毫秒就收尾）时，
        response.done 先到、先记账（camera_tool_done），帧一到就直接起回合，两条路都不丢。
        """
        self.camera_image = image
        self.capture_pause = True
        print('[voice_client] 摄像头帧就绪，等工具轮结束以 manual 提交，b64=%d字节'
              % len(image), flush=True)
        if self.camera_tool_done:
            # 工具轮已经收尾：不用再等 response.done，直接进 manual 回合。
            await self._start_camera_turn()
        else:
            self.camera_stage = 'armed'

    async def _start_camera_turn(self):
        """工具轮结束且帧已就绪：先发 turn_detection=null 的 session.update，等 session.updated 再送帧。"""
        self.camera_stage = 'awaiting_manual'
        self.camera_tool_done = False
        update = session_update(self.config, self.tools)
        update['session']['turn_detection'] = None  # 临时 manual：提交由我们控制
        await self.client.send(update)

    async def _submit_camera_frame(self):
        """收到 manual 的 session.updated：静音垫底 → 当前帧 → commit。

        真机时序：提交时音频缓冲必须非空（所以先塞静音），帧走 input_image_buffer.append；
        commit 要等服务端 input_audio_buffer.committed 之后才 response.create（提前发会被拒）。
        """
        self.camera_stage = 'committing'
        await self.client.send(audio_append(CAMERA_SILENCE_PCM_B64))
        await self.client.send(image_append(self.camera_image))
        await self.client.send({'type': 'input_audio_buffer.commit'})

    def _clear_camera_turn(self):
        """清摄像头回合状态、放开上行麦克风（会话由上层关闭或继续）。"""
        self.camera_stage = None
        self.camera_image = None
        self.camera_tool_done = False
        self.capture_pause = False
        task, self.camera_task = getattr(self, 'camera_task', None), None
        if task is not None and not task.done():
            try:
                running = asyncio.current_task()
            except RuntimeError:   # 没有事件循环（同步测试直接调）时只管清状态
                running = None
            if task is not running:
                task.cancel()

    async def _camera_tool_task(self, call_id, args):
        """后台跑 duck_camera：取帧 1–2 秒不能卡住 recv 循环，否则模型那句「我看看」音频欠载。

        handle_event 已经把 camera_stage 置成 'capturing' 并先暂停麦克风上行；
        这里跑完再回工具结果、记账当前帧。
        """
        result = await self._run_tool('duck_camera', args)
        self.executed.append({'name': 'duck_camera', 'args': args, 'result': result})
        if self.camera_stage != 'capturing':
            return None   # 回合已被取消/出错清掉：别再动状态
        return await self._after_tool(call_id, 'duck_camera', args, result)

    async def _run_tool(self, name, args):
        """执行工具；duck_camera 取帧要 2–3 秒，一开始就先暂停麦克风上行。

        暂停必须在 await 之前设好：不然取帧期间真人说话被服务端 VAD 当成新一轮输入，
        和摄像头 manual 回合打架（真机 1007）。没拿到帧（拒绝/失败/异常）立刻放开。
        """
        pausing = name == 'duck_camera' and self.camera_stage is None
        if pausing:
            self.capture_pause = True
        result = await self._execute_tool(name, args)
        if pausing and not (isinstance(result, dict) and result.get('image')):
            self.capture_pause = False
        return result

    async def _execute_tool(self, name, args):
        """工具执行的唯一入口：危险工具先过本地一次性确认票，再交给 executor。"""
        if name in DANGEROUS_TOOLS and not self.confirm_gate.consume(name):
            return {'accepted': False, 'needs_confirmation': True, 'reason': denial_reason(name)}
        try:
            return await self.executor.execute(name, args)
        except Exception as error:
            # 工具执行意外异常也不崩会话：回错误让模型解释。
            return {'accepted': False, 'reason': f'工具执行异常：{error}'[:200]}

    async def _after_tool(self, call_id, name, args, result):
        # 工具执行后统一收尾：回结果（摄像头附当前帧）→分流固定短语/让模型回复。
        if name == 'duck_camera' and result.get('image'):
            await self.client.send(tool_result_item(call_id, {'accepted': True}))
            await self._arm_camera_turn(result['image'])
            return {'action': 'camera', 'result': {'accepted': True}}
        else:
            if name == 'duck_camera':
                # 取帧失败（mediad 不在/超时）：不进视觉回合，放开麦克风让模型解释。
                self._clear_camera_turn()
            await self.client.send(tool_result_item(call_id, result))
        # 叫一声/喊叫成功后不让模型发声（避免模型语音盖住叫声）；失败才让模型解释。
        if name == 'duck_sound' and result.get('accepted'):
            return {'action': 'silent_action', 'result': result, 'mute_s': result.get('mute_s')}
        routing = route_response([{'name': name, 'arguments': args}], self.fixed_enabled)
        if routing['mode'] == 'fixed' and result.get('accepted'):
            self.play_phrase(routing['phrase'])
            return {'action': 'fixed_phrase', 'phrase': routing['phrase'], 'result': result}
        await self.client.send({'type': 'response.create'})
        return {'action': 'model_response', 'result': result}

    async def handle_event(self, ev):
        """处理一条服务端事件，返回动作描述（供测试断言）。

        工具调用：执行→回结果→分流（fixed 播短语不触发模型音频；model 发 response.create）。
        音频增量：播模型音频。
        """
        t = ev.get('type')
        if t == 'conversation.item.input_audio_transcription.completed':
            text = ev.get('transcript')
            if isinstance(text, str) and text.strip():
                self.last_user_text = text.strip()
                # 每来一句新用户原话：先作废旧确认票；整句严格是「确认卸力/确认关机」才发新票。
                self.confirm_gate.note_user_text(text)
            return {'action': 'none', 'type': t}
        if t == 'response.created':
            self.tool_seen = False
            return {'action': 'none', 'type': t}
        if t == 'response.function_call_arguments.done':
            self.tool_seen = True
            name = ev.get('name')
            try:
                args = json.loads(ev.get('arguments') or '{}')
                if not isinstance(args, dict):
                    args = {}
            except (ValueError, TypeError):
                # 参数非法：本地用最近用户原话定方向直接执行，不再等模型重试（它常只说“重新来”却不调）。
                intent = from_text(self.last_user_text)
                if intent:
                    name, args = intent
                    result = await self._run_tool(name, args)
                    self.executed.append({'name': name, 'args': args, 'result': result, 'fallback': 'bad-args'})
                    print('[voice_client] 本地兜底执行(参数非法):', name, args, '->', result, flush=True)
                    return await self._after_tool(ev.get('call_id'), name, args, result)
                result = {'accepted': False, 'reason': '工具参数解析失败，请重新调用'}
                await self.client.send(tool_result_item(ev.get('call_id'), result))
                await self.client.send({'type': 'response.create'})
                return {'action': 'model_response', 'result': result}
            if name == 'duck_camera' and self.camera_stage is None:
                # 取帧 1–2 秒：丢后台跑，recv 循环继续收模型音频（不然「我看看」播到一半欠载）。
                # 先同步暂停麦克风上行（在 await 之前），期间真人说话不会被 VAD 当成新一轮输入。
                self.capture_pause = True
                self.camera_stage = 'capturing'
                self.camera_tool_done = False
                self.camera_task = asyncio.create_task(self._camera_tool_task(ev.get('call_id'), args))
                return {'action': 'camera_pending'}
            result = await self._run_tool(name, args)
            self.executed.append({'name': name, 'args': args, 'result': result})
            return await self._after_tool(ev.get('call_id'), name, args, result)
        if t == 'session.updated':
            if self.camera_stage == 'awaiting_manual':
                # 服务端已切 manual → 这时才能送静音/当前帧/commit。
                await self._submit_camera_frame()
                return {'action': 'camera_submit'}
            return {'action': 'none', 'type': t}
        if t == 'input_audio_buffer.committed' and self.camera_stage == 'committing':
            # 帧已进本轮上下文 → 这时才让模型回答（提前 response.create 看不到新帧）。
            self.camera_stage = 'responding'
            await self.client.send({'type': 'response.create'})
            return {'action': 'camera_response'}
        if t == 'response.done':
            if self.camera_stage == 'capturing':
                # 帧还在取（1–2 秒）：工具轮先收尾了，记账等帧就绪再进 manual 回合。
                self.camera_tool_done = True
                return {'action': 'none', 'type': t}
            if self.camera_stage == 'armed':
                # 工具调用那一轮收尾 → 发 manual 的 session.update，等确认再送帧。
                await self._start_camera_turn()
                return {'action': 'camera_turn'}
            if self.camera_stage in ('awaiting_manual', 'committing'):
                # 摄像头回合还在握手/提交：这是旧响应的收尾，别动状态。
                return {'action': 'none', 'type': t}
            if self.camera_stage == 'responding':
                # 视觉回复说完（上层已播完）→ 结束本次云端会话回本地 VAD，别复用带旧图的上下文；
                # 也不跑「没调工具就补执行」兜底（视觉回合不该拿原话去补运动）。
                self._clear_camera_turn()
                return {'action': 'camera_end'}
            # 模型整轮说完却没调任何工具 → 本地按用户原话方向补执行（根治「说走了但没走」）。
            if not self.tool_seen:
                intent = from_text(self.last_user_text)
                if intent:
                    name, args = intent
                    result = await self._execute_tool(name, args)
                    self.executed.append({'name': name, 'args': args, 'result': result, 'fallback': 'no-tool'})
                    print('[voice_client] 本地兜底执行(模型未调工具):', name, args, '->', result, flush=True)
                    if name == 'duck_sound' and result.get('accepted'):
                        return {'action': 'silent_action', 'result': result, 'mute_s': result.get('mute_s')}
                    routing = route_response([{'name': name, 'arguments': args}], self.fixed_enabled)
                    if routing['mode'] == 'fixed' and result.get('accepted'):
                        self.play_phrase(routing['phrase'])
                        return {'action': 'fixed_phrase', 'phrase': routing['phrase'], 'result': result}
                    return {'action': 'model_response', 'result': result}
            return {'action': 'none', 'type': t}
        if t == 'response.audio.delta':
            self.play_audio(ev.get('delta'))
            return {'action': 'play_audio'}
        if t == 'error':
            if self.camera_stage is not None:
                # 摄像头回合里出错：清状态并让上层关会话（回本地 VAD），别复用带旧图的上下文，
                # 也别把会话留在 manual（麦克风上行会一直被暂停）。
                self._clear_camera_turn()
                return {'action': 'error', 'error': ev.get('error'), 'end_session': True}
            return {'action': 'error', 'error': ev.get('error')}
        return {'action': 'none', 'type': t}

    async def run_recv_loop(self):
        """持续收服务端事件并处理（集成时常驻；测试可单步 handle_event）。"""
        while True:
            ev = await self.client.recv()
            await self.handle_event(ev)
