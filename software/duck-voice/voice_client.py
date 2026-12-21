"""端到端语音 WSS 客户端＋会话编排（OpenAI Realtime 兼容）。

RealtimeClient：薄 websockets 客户端（连接/发/收/关）。
VoiceSession：协议编排——session.update 建会话、收服务端事件、执行工具、按响应分流
（运动→固定短语并抑制模型音频；对话→模型音频）。音频采集/播放经回调注入（集成接 ALSA）。

危险操作（卸力/关机）的确认门在本地代码里（voice_confirm）：模型调用前必须有用户原话
「确认卸力」/「确认关机」换来的一次性票；没有票就拒绝，executor 根本不会被调用。
"""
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
        self.capture_pause = False   # True → voice_runtime 的 pump 丢弃麦克风帧
        self.camera_stage = None     # None→'armed'→'committing'→'responding'
        self.camera_image = None     # 本轮要送的那一帧（data URL 或裸 base64）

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
        """
        self.camera_image = image
        self.camera_stage = 'armed'
        self.capture_pause = True

    async def _start_camera_turn(self):
        """起摄像头临时 manual 回合：turn_detection=null → 静音 → 当前帧 → commit。

        真机时序：commit 要等服务端 input_audio_buffer.committed 之后才 response.create
        （提前发会被拒）；提交时音频缓冲非空（所以先塞静音），帧走 input_image_buffer.append。
        """
        self.camera_stage = 'committing'
        update = session_update(self.config, self.tools)
        update['session']['turn_detection'] = None  # 临时 manual：提交由我们控制
        await self.client.send(update)
        await self.client.send(audio_append(CAMERA_SILENCE_PCM_B64))
        await self.client.send(image_append(self.camera_image))
        await self.client.send({'type': 'input_audio_buffer.commit'})

    async def _end_camera_turn(self):
        """摄像头回合收尾：清状态、放开上行麦克风、session.update 切回原来的 VAD 连续对话。"""
        self.camera_stage = None
        self.camera_image = None
        self.capture_pause = False
        await self.client.send(session_update(self.config, self.tools))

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
            print('[voice_client] 摄像头帧就绪，等工具轮结束以 manual 提交，b64=%d字节'
                  % len(result['image']), flush=True)
            return {'action': 'camera', 'result': {'accepted': True}}
        else:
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
                    result = await self._execute_tool(name, args)
                    self.executed.append({'name': name, 'args': args, 'result': result, 'fallback': 'bad-args'})
                    print('[voice_client] 本地兜底执行(参数非法):', name, args, '->', result, flush=True)
                    return await self._after_tool(ev.get('call_id'), name, args, result)
                result = {'accepted': False, 'reason': '工具参数解析失败，请重新调用'}
                await self.client.send(tool_result_item(ev.get('call_id'), result))
                await self.client.send({'type': 'response.create'})
                return {'action': 'model_response', 'result': result}
            result = await self._execute_tool(name, args)
            self.executed.append({'name': name, 'args': args, 'result': result})
            return await self._after_tool(ev.get('call_id'), name, args, result)
        if t == 'input_audio_buffer.committed' and self.camera_stage == 'committing':
            # 帧已进本轮上下文 → 这时才让模型回答（提前 response.create 看不到新帧）。
            self.camera_stage = 'responding'
            await self.client.send({'type': 'response.create'})
            return {'action': 'camera_response'}
        if t == 'response.done':
            if self.camera_stage == 'armed':
                # 工具调用那一轮收尾 → 起摄像头 manual 回合。
                await self._start_camera_turn()
                return {'action': 'camera_turn'}
            if self.camera_stage == 'committing':
                # 摄像头回合已发出、还没 committed：这是旧响应的收尾，别动状态。
                return {'action': 'none', 'type': t}
            if self.camera_stage == 'responding':
                # 视觉回复说完 → 切回 VAD 连续对话（不跑「没调工具就补执行」兜底）。
                await self._end_camera_turn()
                return {'action': 'none', 'type': t}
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
                # 出错也别把会话永久留在 manual（否则麦克风上行一直被暂停）。
                await self._end_camera_turn()
            return {'action': 'error', 'error': ev.get('error')}
        return {'action': 'none', 'type': t}

    async def run_recv_loop(self):
        """持续收服务端事件并处理（集成时常驻；测试可单步 handle_event）。"""
        while True:
            ev = await self.client.recv()
            await self.handle_event(ev)
