"""危险语音操作（卸力/关机）的本地确认门：只认整句「确认卸力」/「确认关机」。

红线：危险操作不能只靠 Prompt。无论模型多聪明、转写多脏，执行 duck_relax / duck_shutdown
之前必须有一张由用户原话换来的**一次性票**：

    - 转写文本去掉空格/标点、可带开头唤醒词「鸭鸭」后，整句必须严格等于「确认卸力」或「确认关机」；
      任何子串、疑问句、否定句、引用（「他说确认关机」）、「确认/好/确定/确认一下」都不发票。
    - 票绑定到具体工具，TTL 20 秒，新用户转写到来立即作废旧票，执行前消费（只能用一次）。
    - 模型误调危险工具（没票/票不匹配/过期）时直接拒绝，executor 根本不会被调用。

纯逻辑：不依赖网络/音频/robotd，时钟可注入便于测试。
"""
import time

# 整句确认短语 → 对应危险工具
CONFIRM_PHRASES = {
    '确认卸力': 'duck_relax',
    '确认关机': 'duck_shutdown',
}
DANGEROUS_TOOLS = frozenset(CONFIRM_PHRASES.values())
PHRASE_FOR_TOOL = {tool: phrase for phrase, tool in CONFIRM_PHRASES.items()}
# 允许的开头唤醒词（「鸭鸭，确认卸力」跟「确认卸力」是同一句）。
WAKE_PREFIXES = ('鸭鸭',)
CONFIRM_TTL_S = 20.0


def normalize(text):
    """去掉空白和标点，只留文字/数字（中文算字母数字）。非字符串 → ''。"""
    if not isinstance(text, str):
        return ''
    return ''.join(ch for ch in text if ch.isalnum())


def danger_tool_for(text):
    """用户原话 → 危险工具名；不是严格的整句确认短语一律 None。"""
    t = normalize(text)
    if not t:
        return None
    changed = True
    while changed:  # 「鸭鸭，鸭鸭确认卸力」也当同一句；去掉前缀后必须整句等于目标短语
        changed = False
        for prefix in WAKE_PREFIXES:
            if t.startswith(prefix) and len(t) > len(prefix):
                t = t[len(prefix):]
                changed = True
    return CONFIRM_PHRASES.get(t)


def denial_reason(tool):
    """拒绝时给人/模型看的原因：说明必须说什么。"""
    phrase = PHRASE_FOR_TOOL.get(tool)
    if phrase:
        return '没有听到用户完整说出“%s”，%s 没有执行' % (phrase, tool)
    return '危险操作需要用户原话完整确认，没有执行'


class ConfirmationGate:
    """一次性确认票：note_user_text 发票，consume 校验并消费。

    clock 可注入（测试快进 TTL）；ttl<=0 表示票立即过期。
    """
    def __init__(self, ttl=CONFIRM_TTL_S, clock=time.monotonic):
        self.ttl = ttl
        self.clock = clock
        self._ticket = None  # {'tool': str, 'at': float, 'text': str}

    def note_user_text(self, text):
        """新用户转写到来：先作废旧票；只有整句「确认卸力/确认关机」才发新票。

        空转写/纯标点（识别不到的杂讯）不算一句新话，不清旧票。
        """
        if not normalize(text):
            return None
        self._ticket = None
        tool = danger_tool_for(text)
        if tool:
            self._ticket = {'tool': tool, 'at': self.clock(), 'text': text}
        return tool

    def pending(self):
        """当前有效票对应的工具名（无票/过期 → None）。只读，不消费。"""
        tk = self._ticket
        if not tk:
            return None
        if self.clock() - tk['at'] > self.ttl:
            self._ticket = None
            return None
        return tk['tool']

    def consume(self, tool):
        """执行前校验：票存在、未过期、且绑定同一工具 → 作废并返回 True。"""
        tk = self.pending()
        if tk != tool:
            return False
        self._ticket = None
        return True

    def clear(self):
        self._ticket = None
