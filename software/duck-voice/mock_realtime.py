"""mock 千问 Realtime WSS 服务（测试夹具）：模拟协议时序，无需真云端/真鸭子。

按脚本响应：收到某类型客户端消息→回一组服务端事件。用于仿真验证整条语音控制链路。
"""
import json

import websockets


def tool_call_event(call_id, name, arguments):
    """构造工具调用完成事件（命中工具时模型不出音频，只回参数）。"""
    return {'type': 'response.function_call_arguments.done', 'call_id': call_id,
            'name': name, 'arguments': json.dumps(arguments, ensure_ascii=False)}


def audio_event(delta='AAAA'):
    """构造模型音频增量事件。"""
    return {'type': 'response.audio.delta', 'delta': delta}


class MockRealtimeServer:
    """可编程 mock：on(触发类型, [事件]) 注册脚本；记录收到的客户端消息。"""
    def __init__(self):
        self.received = []
        self.script = []
        self.server = None
        self.port = None

    def on(self, trigger, events):
        self.script.append((trigger, events))
        return self

    async def handler(self, ws):
        await ws.send(json.dumps({'type': 'session.created'}))  # 握手即发
        async for msg in ws:
            ev = json.loads(msg)
            self.received.append(ev)
            for trigger, events in self.script:
                if ev.get('type') == trigger:
                    for e in events:
                        await ws.send(json.dumps(e, ensure_ascii=False))
                    break

    async def start(self):
        self.server = await websockets.serve(self.handler, '127.0.0.1', 0)
        self.port = self.server.sockets[0].getsockname()[1]
        return self.port

    async def stop(self):
        self.server.close()
        await self.server.wait_closed()

    def types(self):
        return [e.get('type') for e in self.received]
