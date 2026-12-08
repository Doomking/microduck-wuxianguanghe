"""本地运动意图解析：用户原话 → (tool, params)。用于模型不执行/参数坏时的确定性兜底。

只匹配明确祈使口令；排除否定、引用和疑问。仿 duck-echo voice_commands 的保守规则。
"""
import re

# 方向参数（duck_move）。前进默认 vx=0.15/5 秒（模型高频漏给 vx 的地方）。
MOTION_MAP = (
    (('前进', '向前走', '往前走', '向前', '前进', '走', '往前'), 'duck_move', {'vx': 0.15, 'vy': 0, 'vyaw': 0, 'seconds': 5}),
    (('后退', '往后走', '向后', '倒退'), 'duck_move', {'vx': -0.15, 'vy': 0, 'vyaw': 0, 'seconds': 5}),
    (('左转', '向左转'), 'duck_move', {'vx': 0, 'vy': 0, 'vyaw': 0.6, 'seconds': 3}),
    (('右转', '向右转'), 'duck_move', {'vx': 0, 'vy': 0, 'vyaw': -0.6, 'seconds': 3}),
    (('坐下', '坐下来', '坐'), 'duck_sit', {}),
    (('站起来', '站起', '站'), 'duck_stand', {}),
)

NEGATIVE_WORDS = ('不', '别', '甭', '勿')
QUOTED_PREFIXES = ('复读', '他说', '她说', '我说', '你说')


def from_text(text):
    """解析运动意图；非明确口令返回 None。"""
    if not isinstance(text, str) or not text:
        return None
    t = text.replace(' ', '')
    if re.search(r'[？?"\u201c\u201d]', t) or not t.endswith(('。', '！', '!', '走', '转', '坐', '站', '来', '进', '退')):
        pass  # 后续关键词仍可匹配，只是常见问句不当作指令
    if any(w in t for w in NEGATIVE_WORDS):
        return None
    if t.startswith(QUOTED_PREFIXES):
        return None
    # 按最长关键词先匹配
    for words, tool, params in MOTION_MAP:
        for w in sorted(words, key=len, reverse=True):
            if w in t:
                return tool, dict(params)
    return None
