"""duck-voice：端到端实时语音桥（千问 Qwen-Omni-Realtime）。

音频进/出经 ALSA（HAT aic3104，复用 duck-echo AlsaAudio）。云端 Realtime WSS 原生
完成听+想+说（板侧不拼 ASR/TTS）。运动工具经 robotd 执行；运动反馈用固定预录短语、
抑制模型自由音频，对话才用模型音频。本地唤醒词（Vosk）门控云会话。手柄按活跃仲裁。

纯逻辑（响应分流/固定短语/活跃仲裁/协议消息）可单测；音频/robotd/唤醒为集成点。
设计见 docs/端到端语音方案.md。
"""
import argparse
import json
import math
import time

# ---- 响应分流：运动工具 vs 对话 ----
MOTION_TOOLS = frozenset({
    'duck_move', 'duck_step', 'duck_spin', 'duck_stand', 'duck_sit',
    'duck_start_walk', 'duck_stop', 'duck_skill', 'duck_relax', 'duck_shutdown',
})
STEP_PHRASE = {'forward': '前进了', 'backward': '后退了', 'left': '左移了',
               'right': '右移了', 'turn_left': '转向了', 'turn_right': '转向了'}
TOOL_PHRASE = {'duck_stand': '站好了', 'duck_sit': '坐下了', 'duck_start_walk': '开始走了',
               'duck_stop': '停下了', 'duck_spin': '转好了', 'duck_skill': '做好了',
               'duck_relax': '已卸力', 'duck_shutdown': '即将关机'}


def is_motion_tool(name):
    return name in MOTION_TOOLS


def fixed_phrase_for(name, args):
    """运动工具→固定确认短语；非运动工具返回 None（走模型音频）。"""
    if not is_motion_tool(name):
        return None
    args = args or {}
    if name == 'duck_step':
        return STEP_PHRASE.get(args.get('direction'), '动好了')
    if name == 'duck_move':
        vx, vy, vyaw = args.get('vx', 0), args.get('vy', 0), args.get('vyaw', 0)
        if abs(vyaw) >= max(abs(vx), abs(vy)) and vyaw:
            return '转向了'
        if abs(vx) >= abs(vy) and vx:
            return '前进了' if vx > 0 else '后退了'
        if vy:
            return '左移了' if vy > 0 else '右移了'
        return '动好了'
    return TOOL_PHRASE.get(name, '动好了')


def route_response(tool_calls, fixed_phrase_enabled=True):
    """决定本轮反馈：有运动工具且开关开→固定短语（抑制模型音频）；否则模型音频。

    返回 {'mode': 'fixed'|'model', 'phrase': str|None, 'motion': bool}。
    """
    motion = [c for c in (tool_calls or []) if is_motion_tool(c.get('name'))]
    if motion and fixed_phrase_enabled:
        c = motion[0]
        return {'mode': 'fixed', 'phrase': fixed_phrase_for(c.get('name'), c.get('arguments')), 'motion': True}
    return {'mode': 'model', 'phrase': None, 'motion': bool(motion)}


# ---- 手柄活跃仲裁（按活跃而非连接） ----
def pad_active(buttons, axes, activity_at, now, window, stick_active=0.15):
    """有键按住、摇杆超死区、或最近 window 秒内动过 → 活跃（语音运动让位）。"""
    if any((buttons or {}).values()):
        return True
    a = axes or {}
    for x, y in (('lx', 'ly'), ('rx', 'ry')):
        if math.hypot(a.get(x, 0.0), a.get(y, 0.0)) > stick_active:
            return True
    if activity_at is not None and (now - activity_at) < window:
        return True
    return False


# ---- WSS 协议消息构造 ----
def realtime_url(base_url, model):
    base = (base_url or '').rstrip('/')
    sep = '&' if '?' in base else '?'
    return f'{base}{sep}model={model}' if model else base


def session_update(config, tools):
    """session.update：modalities/voice/instructions/tools/turn_detection。"""
    mode = config.get('mode', 'vad')
    session = {
        'modalities': ['text', 'audio'],
        'voice': config.get('voice', 'Tina'),
        'instructions': config.get('system_prompt', ''),
        'tools': tools or [],
        'turn_detection': {'type': 'server_vad'} if mode == 'vad' else None,
    }
    return {'type': 'session.update', 'session': session}


def audio_append(pcm_b64):
    return {'type': 'input_audio_buffer.append', 'audio': pcm_b64}


def tool_result_item(call_id, output):
    """工具结果回模型上下文（不触发模型音频由调用方控制 response.create）。"""
    return {'type': 'conversation.item.create', 'item': {
        'type': 'function_call_output', 'call_id': call_id, 'output': json.dumps(output, ensure_ascii=False)}}


def load_config(path):
    """读 Studio voice-realtime.json，取 current_id 连接（含密钥，仅服务内部用）。"""
    with open(path, encoding='utf-8') as f:
        state = json.load(f)
    ident = state.get('current_id')
    if not ident:
        return None
    return next((c for c in state.get('connections', []) if c.get('id') == ident), None)


class RealtimeSession:
    """WSS 会话骨架：连接→session.update→送音频→收事件→工具调用。

    真实 websockets 连接与音频泵在集成时接入（需 API Key 与硬件）；此处固化协议时序。
    """
    def __init__(self, config, tools, on_tool, on_audio, on_event=None):
        self.config, self.tools = config, tools
        self.on_tool, self.on_audio, self.on_event = on_tool, on_audio, on_event
        self.url = realtime_url(config.get('base_url'), config.get('model'))
        self.headers = {'Authorization': f"Bearer {config.get('api_key', '')}"}

    def handle_event(self, ev):
        """分发服务端事件；返回需客户端动作的描述（供测试与集成）。"""
        t = ev.get('type')
        if t == 'response.function_call_arguments.done':
            return {'action': 'execute_tool', 'call_id': ev.get('call_id'),
                    'name': ev.get('name'), 'arguments': json.loads(ev.get('arguments') or '{}')}
        if t == 'response.audio.delta':
            return {'action': 'play_audio', 'audio': ev.get('delta')}
        if t == 'error':
            return {'action': 'error', 'error': ev.get('error')}
        return {'action': 'none', 'type': t}


class VoiceDaemon:
    """守护骨架：配置→本地唤醒门→云会话→音频桥→工具执行→响应分流。

    集成点：AlsaAudio（duck-echo）、robotd JSON-RPC、Vosk 唤醒、mediad 抽帧、
    固定短语 WAV 播放、pad 活跃状态读取。
    """
    def __init__(self, config_path):
        self.config_path = config_path

    def run(self):
        config = load_config(self.config_path)
        if not config:
            raise SystemExit('未选择端到端语音连接（先在 Studio 设置里保存并设为当前）')
        # 集成：唤醒门 → RealtimeSession → 音频泵 → 工具执行 → route_response 分流
        raise NotImplementedError('集成阶段接入音频/robotd/唤醒/云端')


def main():
    ap = argparse.ArgumentParser(description='duck-voice 端到端语音桥')
    ap.add_argument('--config', default='/var/lib/microduck-studio/voice-realtime.json')
    ap.add_argument('action', nargs='?', default='daemon', choices=['daemon'])
    args = ap.parse_args()
    VoiceDaemon(args.config).run()


if __name__ == '__main__':
    main()
