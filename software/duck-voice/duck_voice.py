"""duck-voice：端到端实时语音桥（千问 Qwen-Omni-Realtime / 任意 OpenAI Realtime 兼容服务）。

音频进/出经 ALSA（HAT aic3104，复用 duck-echo AlsaAudio）。云端 Realtime WSS 原生
完成听+想+说（板侧不拼 ASR/TTS）。运动工具经 robotd 执行；运动反馈用固定预录短语、
抑制模型自由音频，对话才用模型音频。本地唤醒词（Vosk）门控云会话。手柄按活跃仲裁。

纯逻辑（响应分流/固定短语/活跃仲裁/协议消息）可单测；音频/robotd/唤醒为集成点。
设计见 docs/端到端语音方案.md。
"""
import argparse
import base64
import json
import math
import time

# ---- 响应分流：运动工具 vs 对话 ----
# 这些工具会驱动鸭子运动/电源，反馈必须用确定短语，不能让模型自由发挥。
# duck_camera/duck_volume/duck_head 等非运动工具不在此列，走模型音频；
# duck_sound 成功由上层静默执行（不触发模型语音，避免盖住叫声）。
MOTION_TOOLS = frozenset({
    'duck_move', 'duck_step', 'duck_spin', 'duck_stand', 'duck_sit',
    'duck_start_walk', 'duck_stop', 'duck_skill', 'duck_relax', 'duck_shutdown',
})
# 步进方向→短语（duck_step 的 direction 参数）。
STEP_PHRASE = {'forward': '前进了', 'backward': '后退了', 'left': '左移了',
               'right': '右移了', 'turn_left': '转向了', 'turn_right': '转向了'}
# 其余运动工具→固定短语。
TOOL_PHRASE = {'duck_stand': '站好了', 'duck_sit': '坐下了', 'duck_start_walk': '开始走了',
               'duck_stop': '停下了', 'duck_spin': '转好了', 'duck_skill': '做好了',
               'duck_relax': '已卸力', 'duck_shutdown': '即将关机'}


def is_motion_tool(name):
    """是否运动/电源类工具（决定走固定短语还是模型音频）。"""
    return name in MOTION_TOOLS


def fixed_phrase_for(name, args):
    """运动工具→固定确认短语；非运动工具返回 None（走模型音频）。

    duck_move 按主导轴判方向：转向优先，其次前后/左右；全零兜底「动好了」。
    """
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
    """决定本轮反馈模式。

    有运动工具且开关开 → fixed（播固定短语、抑制模型音频）；否则 model（模型自由回复）。
    千问命中工具时本就不出音频，执行完回结果；fixed 模式下不再触发模型音频生成。
    返回 {'mode': 'fixed'|'model', 'phrase': str|None, 'motion': bool}。
    """
    motion = [c for c in (tool_calls or []) if is_motion_tool(c.get('name'))]
    if motion and fixed_phrase_enabled:
        c = motion[0]
        return {'mode': 'fixed', 'phrase': fixed_phrase_for(c.get('name'), c.get('arguments')), 'motion': True}
    return {'mode': 'model', 'phrase': None, 'motion': bool(motion)}


# ---- 手柄活跃仲裁（按活跃而非连接） ----
def pad_active(buttons, axes, activity_at, now, window, stick_active=0.15):
    """手柄是否「正在操作」。活跃时语音运动让位，但对话照常。

    判据（与 studio/pad.py TapState 一致）：有键按住、摇杆超死区、或最近 window 秒内动过。
    连着但 idle（键空、摇杆回中、activity_at 很旧）→ 不活跃 → 语音优先。
    """
    if any((buttons or {}).values()):
        return True
    a = axes or {}
    for x, y in (('lx', 'ly'), ('rx', 'ry')):  # 左/右摇杆
        if math.hypot(a.get(x, 0.0), a.get(y, 0.0)) > stick_active:
            return True
    if activity_at is not None and (now - activity_at) < window:
        return True
    return False


# ---- WSS 协议消息构造（OpenAI Realtime 兼容） ----
def realtime_url(base_url, model):
    """把 model 拼成查询参数（base_url 本身不含查询串）。"""
    base = (base_url or '').rstrip('/')
    sep = '&' if '?' in base else '?'
    return f'{base}{sep}model={model}' if model else base


def session_update(config, tools):
    """构造 session.update：modalities/voice/instructions/tools/turn_detection。

    vad=服务端断句（连续对话，默认）；manual=turn_detection 置 null（客户端按键提交）。
    instructions 即系统 Prompt（含危险操作确认规则）；tools 即受控机器人工具。
    """
    mode = config.get('mode', 'vad')
    # 运动类指令硬规则：模型必须调用工具执行，禁止只口头回应（真机反复出现「前进」只答不调工具）。
    tool_rule = ('\n【运动指令硬规则】用户要求身体动作时必须立即调用工具真正执行，禁止只说话回应。'
                 '站=duck_stand{}；坐=duck_sit{}；停=duck_stop{}；'
                 '技能=duck_skill{skill}。方向参数照抄：前进 duck_move{vx:0.15,vy:0,vyaw:0,seconds:5}；'
                 '后退 duck_move{vx:-0.15,vy:0,vyaw:0,seconds:5}；左转 duck_move{vx:0,vy:0,vyaw:0.6,seconds:3}；'
                 '右转 duck_move{vx:0,vy:0,vyaw:-0.6,seconds:3}。执行结果由系统告诉你，再据结果回复。')
    # 危险操作（卸力/关机）的确认规则：本地代码还会二次校验，这里只交代模型该怎么说话。
    confirm_rule = ('\n【危险操作确认硬规则】卸力（duck_relax）和关机（duck_shutdown）只有用户本人完整说出'
                    '「确认卸力」或「确认关机」这一整句时才能调用工具，不能由你代替用户确认：'
                    '用户只说了「卸力/关机」或「确认/好/确定/确认一下/可以」，或者是在提问（「确认卸力吗」「要不要关机」）、'
                    '否定（「不要卸力」）、引用别人的话（「他说确认关机」），一律不要调用 duck_relax/duck_shutdown，'
                    '只用一句话请用户原话完整说「确认卸力」或「确认关机」。'
                    '后端会二次校验：用户这一句不是完整的「确认卸力/确认关机」时，你调了也会被拒绝。')
    vision_rule = ('\n【看画面硬规则】只要用户的话是在问眼前/画面/摄像头里有什么、是什么，'
                   '就必须立即调用 duck_camera 取当前画面再回答，禁止不调工具直接回答。说法不固定，按语义判断，'
                   '不要等固定说法（下面是举例，不限于此）：「你看到什么」「你看到了什么」「你看见什么」'
                   '「你现在看到什么」「现在看到了什么」「你前面是什么」「你面前是什么」「前面有什么」'
                   '「这是什么」「这是什么东西」「我手里是什么」「你认得出这是什么吗」「看看周围」「看看前面」'
                   '「当前的画面是什么」「现在的画面是什么」「画面里有什么」「你能看到什么」「帮我看看这是什么」。'
                   '禁止凭对话里之前出现过的画面或之前的描述复述（换东西后再问，旧描述一定不对）。'
                   'duck_camera 每张图都只是「此刻这一帧」：只描述这一帧，认不出是谁就说「一个人/没看清」，'
                   '禁止猜名字。')
    voice_rule = ('\n【声音与音量硬规则】用户要求调节音量或静音时必须调用 duck_volume，禁止只口头回复：'
                  '说「音量调到 N/音量 N」→ duck_volume{action:"set",level:N}（0–100）；'
                  '「大声一点/音量调大」→ duck_volume{action:"up"}；「小声一点/音量调小」→ duck_volume{action:"down"}；'
                  '「静音/关掉声音」→ duck_volume{action:"mute"}；「取消静音/恢复声音」→ duck_volume{action:"unmute"}。'
                  'duck_volume 只控制喇叭，不影响麦克风。'
                  '用户说「叫一声/叫一下/嘎一声」→ 调用一次 duck_sound{tag:"chirp"}；'
                  '说「喊一声/喊一下/喊叫/大叫/吼一声」→ 调用一次 duck_sound{tag:"alarm"}。'
                  '每次只调用一次，禁止连续叫或循环，禁止使用 wheee。执行结果由系统告诉你，再据结果回复。')
    session = {
        'modalities': ['text', 'audio'],
        'voice': config.get('voice', 'Tina'),
        'instructions': ((config.get('system_prompt', '') or '') + tool_rule + confirm_rule
                         + vision_rule + voice_rule),
        'tools': tools or [],
        'audio': {'input': {'format': {'type': 'pcm', 'sample_rate': 16000}},
                  'output': {'format': {'type': 'pcm', 'sample_rate': 24000}}},
        'turn_detection': {'type': 'server_vad', 'threshold': 0.1, 'silence_duration_ms': 900} if mode == 'vad' else None,
    }
    return {'type': 'session.update', 'session': session}


def audio_append(pcm_b64):
    """上行音频帧（PCM16/16kHz 单声道，base64）。"""
    return {'type': 'input_audio_buffer.append', 'audio': pcm_b64}


# 摄像头帧走「输入图像缓冲」：Qwen 实时接口只认 input_image_buffer.append（裸 base64），
# conversation.item.create + input_image 会被拒（Invalid video file）——真机实测。
# 这个缓冲只收图，提交时还要求音频缓冲非空，所以先塞 0.2s 静音（16kHz PCM16 = 6400 字节）。
CAMERA_SILENCE_PCM_B64 = base64.b64encode(bytes(6400)).decode('ascii')


def image_append(image):
    """把摄像头当前帧塞进输入图像缓冲（input_image_buffer.append）。

    image 可以是 data:image/jpeg;base64,… 或裸 base64，发出前剥掉 data URL 前缀（服务端不收前缀）。
    缓冲里的帧要等「临时 manual 回合」commit 后才并入本轮上下文，所以必须配合
    turn_detection=null → 静音 append → image append → input_audio_buffer.commit →
    等 input_audio_buffer.committed → response.create 的时序（见 voice_client 摄像头回合）。
    """
    if image.startswith('data:'):
        image = image.split(',', 1)[1]
    return {'type': 'input_image_buffer.append', 'image': image}


def tool_result_item(call_id, output):
    """工具结果回模型上下文（conversation.item.create）。

    是否触发模型音频由调用方控制 response.create：fixed 模式不发音频生成。
    """
    return {'type': 'conversation.item.create', 'item': {
        'type': 'function_call_output', 'call_id': call_id, 'output': json.dumps(output, ensure_ascii=False)}}


def load_config(path):
    """读 Studio voice-realtime.json，取 current_id 连接（含密钥，仅服务内部用）。

    未选当前连接返回 None（服务据此提示先去 Studio 配置）。
    """
    with open(path, encoding='utf-8') as f:
        state = json.load(f)
    ident = state.get('current_id')
    if not ident:
        return None
    return next((c for c in state.get('connections', []) if c.get('id') == ident), None)


class RealtimeSession:
    """WSS 会话骨架：连接→session.update→送音频→收事件→工具调用。

    真实 websockets 连接与音频泵在集成时接入（需 API Key 与硬件）；此处固化协议时序。
    鉴权走握手头 Authorization: Bearer <Key>。
    """
    def __init__(self, config, tools, on_tool, on_audio, on_event=None):
        self.config, self.tools = config, tools
        self.on_tool, self.on_audio, self.on_event = on_tool, on_audio, on_event
        self.url = realtime_url(config.get('base_url'), config.get('model'))
        self.headers = {'Authorization': f"Bearer {config.get('api_key', '')}"}

    def handle_event(self, ev):
        """分发服务端事件；返回需客户端动作的描述（供测试与集成）。

        function_call_arguments.done → 执行工具；audio.delta → 播放；error → 报错。
        """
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
        # 真实集成：唤醒门 → RealtimeSession → 音频泵 → 工具执行 → 响应分流（voice_runtime）。
        from voice_runtime import run_daemon
        run_daemon(self.config_path)


def main():
    ap = argparse.ArgumentParser(description='duck-voice 端到端语音桥')
    ap.add_argument('--config', default='/var/lib/microduck-studio/voice-realtime.json')
    ap.add_argument('action', nargs='?', default='daemon', choices=['daemon'])
    args = ap.parse_args()
    VoiceDaemon(args.config).run()


if __name__ == '__main__':
    main()
