"""本地意图解析：用户原话 → (tool, params)。用于模型不执行/参数坏时的确定性兜底。

覆盖音量、叫声与常见运动口令；只匹配明确祈使口令，排除否定、引用和疑问。
仿 duck-echo voice_commands 的保守规则。
"""
import re

from voice_confirm import danger_tool_for

# 方向参数（duck_move）。前进默认 vx=0.15/5 秒（模型高频漏给 vx 的地方）。
MOTION_MAP = (
    (('前进', '向前走', '往前走', '向前', '走', '往前'), 'duck_move', {'vx': 0.15, 'vy': 0, 'vyaw': 0, 'seconds': 5}),
    (('后退', '往后走', '向后', '倒退'), 'duck_move', {'vx': -0.15, 'vy': 0, 'vyaw': 0, 'seconds': 5}),
    (('左转', '向左转'), 'duck_move', {'vx': 0, 'vy': 0, 'vyaw': 0.6, 'seconds': 3}),
    (('右转', '向右转'), 'duck_move', {'vx': 0, 'vy': 0, 'vyaw': -0.6, 'seconds': 3}),
    (('坐下', '坐下来', '坐'), 'duck_sit', {}),
    (('站起来', '站起', '站'), 'duck_stand', {}),
)

NEGATIVE_WORDS = ('不', '别', '甭', '勿', '不要', '不用', '不准', '禁止')
QUOTED_PREFIXES = ('复读', '他说', '她说', '我说', '你说')
QUESTION_WORDS = ('怎么', '如何', '为什么', '多少', '什么', '吗', '呢')
QUOTE_CHARS = ('"', "'", '“', '”', '‘', '’', '「', '」', '『', '』')

# 叫声：每次只叫一声，不循环（wheee 是手柄按住的长音，语音不提供）。
SOUND_CHIRP = ('叫一声儿', '叫一声', '叫一下', '叫唤', '嘎一声', '嘎一下')
SOUND_ALARM = ('喊一声', '喊一下', '喊叫', '大喊一声', '大喊', '大叫', '吼一声', '吼一下')

VOLUME_SET = re.compile(r'(?:音量|声音).*?(\d{1,3})(?:%|％)?')
VOLUME_UP = ('大声一点', '大声点', '大点声', '音量调大', '调大音量', '音量加大', '加大音量',
             '声音大一点', '声音大点', '音量高一点', '音量调高', '声音调大', '声音加大')
VOLUME_DOWN = ('小声一点', '小声点', '小点声', '音量调小', '调小音量', '音量减小', '减小音量',
               '声音小一点', '声音小点', '音量低一点', '音量调低', '声音调小', '声音减小')
VOLUME_MUTE = ('静音', '关掉声音', '关闭声音', '把声音关掉', '声音关掉', '关闭音量', '关掉音量',
               '把音量关掉', '音量关掉')
VOLUME_UNMUTE = ('取消静音', '解除静音', '恢复声音', '打开声音', '开启声音', '把声音打开', '声音打开')


def _contains(text, words):
    return any(word in text for word in sorted(words, key=len, reverse=True))


def _normalize(text):
    if not isinstance(text, str) or not text.strip():
        return None
    t = text.strip().replace(' ', '').replace('\t', '')
    if any(q in t for q in QUOTE_CHARS) or any(q in t for q in ('？', '?')):
        return None
    if any(w in t for w in NEGATIVE_WORDS):
        return None
    if t.startswith(QUOTED_PREFIXES):
        return None
    if any(w in t for w in QUESTION_WORDS):
        return None
    return t


def from_text(text):
    """解析明确指令；非明确口令/否定/引用/疑问返回 None。

    危险操作（卸力/关机）只认整句「确认卸力」/「确认关机」——普通「卸力」「关机」仍然返回 None，
    不会因为模型没调工具就被本地兜底执行。命中后仍要过 VoiceSession 的确认票校验。
    """
    t = _normalize(text)
    if t is None:
        return None
    confirm_tool = danger_tool_for(text)
    if confirm_tool:
        return confirm_tool, {}
    # 音量与叫声优先于运动词，避免带「走/站」等字的音量口令被误判成运动。
    if _contains(t, VOLUME_UNMUTE):
        return 'duck_volume', {'action': 'unmute'}
    if _contains(t, VOLUME_MUTE):
        return 'duck_volume', {'action': 'mute'}
    match = VOLUME_SET.search(t)
    if match:
        level = int(match.group(1))
        if 0 <= level <= 100:
            return 'duck_volume', {'action': 'set', 'level': level}
        return None
    if _contains(t, VOLUME_UP):
        return 'duck_volume', {'action': 'up'}
    if _contains(t, VOLUME_DOWN):
        return 'duck_volume', {'action': 'down'}
    # 先判 alarm：「大叫一声」也含「叫一声」，不能被误判成 chirp。
    if _contains(t, SOUND_ALARM):
        return 'duck_sound', {'tag': 'alarm'}
    if _contains(t, SOUND_CHIRP):
        return 'duck_sound', {'tag': 'chirp'}
    for words, tool, params in MOTION_MAP:
        if _contains(t, words):
            return tool, dict(params)
    return None
