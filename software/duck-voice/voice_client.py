"""端到端语音 WSS 客户端＋会话编排（OpenAI Realtime 兼容）。

RealtimeClient：薄 websockets 客户端（连接/发/收/关）。
VoiceSession：协议编排——session.update 建会话、收服务端事件、执行工具、按响应分流
（运动→固定短语并抑制模型音频；对话→模型音频）。音频采集/播放经回调注入（集成接 ALSA）。
"""
import json

import websockets

from duck_voice import session_update, tool_result_item, route_response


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
    """
    def __init__(self, client, executor, config, play_audio, play_phrase, tools=None):
        self.client = client
        self.executor = executor
        self.config = config
        self.play_audio = play_audio
        self.play_phrase = play_phrase
        self.tools = tools or []
        self.fixed_enabled = config.get('fixed_phrase', True)
        self.executed = []  # 记录执行过的工具（测试/诊断）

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
        from duck_voice import audio_append
        await self.client.send(audio_append(pcm_b64))

    async def handle_event(self, ev):
        """处理一条服务端事件，返回动作描述（供测试断言）。

        工具调用：执行→回结果→分流（fixed 播短语不触发模型音频；model 发 response.create）。
        音频增量：播模型音频。
        """
        t = ev.get('type')
        if t == 'response.function_call_arguments.done':
            name = ev.get('name')
            try:
                args = json.loads(ev.get('arguments') or '{}')
                if not isinstance(args, dict):
                    args = {}
            except (ValueError, TypeError):
                # 模型偶尔返回不完整/非法 JSON 参数：回错误结果让模型重试，不崩会话。
                result = {'accepted': False, 'reason': '工具参数解析失败，请重新调用'}
                await self.client.send(tool_result_item(ev.get('call_id'), result))
                await self.client.send({'type': 'response.create'})
                return {'action': 'model_response', 'result': result}
            try:
                result = await self.executor.execute(name, args)
            except Exception as error:
                # 工具执行意外异常也不崩会话：回错误让模型解释。
                result = {'accepted': False, 'reason': f'工具执行异常：{error}'[:200]}
            self.executed.append({'name': name, 'args': args, 'result': result})
            if name == 'duck_camera' and result.get('image'):
                # 图像太大不走工具结果，经 input_image_buffer.append 作模型视觉输入。
                await self.client.send(tool_result_item(ev.get('call_id'), {'accepted': True}))
                img = result['image']
                if img.startswith('data:'):
                    img = img.split(',', 1)[1]
                print('[voice_client] 发送图像 input_image_buffer, b64=%d字节' % len(img), flush=True)
                await self.client.send({'type': 'input_image_buffer.append', 'image': img})
            else:
                await self.client.send(tool_result_item(ev.get('call_id'), result))
            routing = route_response([{'name': name, 'arguments': args}], self.fixed_enabled)
            # 仅「确实执行成功的运动」才播固定短语；让位/被拒/非运动 → 让模型解释或自由回复。
            if routing['mode'] == 'fixed' and result.get('accepted'):
                # 固定短语：本地播预录 WAV，不发 response.create（抑制模型自由音频）。
                self.play_phrase(routing['phrase'])
                return {'action': 'fixed_phrase', 'phrase': routing['phrase'], 'result': result}
            # 对话/非运动/让位/被拒：让模型继续生成音频（可说明让位原因）。
            await self.client.send({'type': 'response.create'})
            return {'action': 'model_response', 'result': result}
        if t == 'response.audio.delta':
            self.play_audio(ev.get('delta'))
            return {'action': 'play_audio'}
        if t == 'error':
            return {'action': 'error', 'error': ev.get('error')}
        return {'action': 'none', 'type': t}

    async def run_recv_loop(self):
        """持续收服务端事件并处理（集成时常驻；测试可单步 handle_event）。"""
        while True:
            ev = await self.client.recv()
            await self.handle_event(ev)
