"""端到端语音的私有、原子化配置。凭据绝不进入快照/日志。

结构镜像 ai_connections.Connections（原子写、密钥脱敏、revision/stale 校验），
但面向实时语音桥 duck-voice。base_url 是不带查询串的 WSS 端点；model 单独成字段，
服务连接时再拼 ``?model=``。

provider 选「协议方言」，与 LLM 配置一个套路：
  - qwen_omni_realtime：千问，预填 QWEN_WSS（特定服务商，类比 doubao_ark）；
  - openai_realtime_compatible：任意 OpenAI Realtime 协议服务，地址/Key/模型全自由
    （类比 openai_compatible；千问/ OpenAI gpt-4o-realtime / 自托管都走这个协议）；
  - doubao_seeduplex：豆包，走火山 RTC（客户端不同，备选）。
"""
import copy
import ipaddress
import json
import os
import secrets
import tempfile
import threading
from pathlib import Path
from urllib.parse import urlsplit

# 千问北京公共端点（新型号需业务空间专属域名，用户在 base_url 自填）。
QWEN_WSS = 'wss://dashscope.aliyuncs.com/api-ws/v1/realtime'
# 协议方言枚举：特定预填（千问）＋通用兼容＋豆包 RTC。
PROVIDERS = ('qwen_omni_realtime', 'openai_realtime_compatible', 'doubao_seeduplex')
MODES = ('vad', 'manual')  # vad=服务端断句连续对话；manual=客户端按键提交
GATES = ('vad', 'wake', 'none')  # 云端会话门控：vad=本地人声检测(默认)；wake=本地唤醒词；none=常听
DENOISE_LEVELS = ('off', 'low', 'moderate', 'high', 'very-high')  # 麦克风降噪档（风扇/环境噪声）
# 一条连接的全部可配字段（id/revision 为内部字段，另计）。
FIELDS = {'name', 'provider', 'base_url', 'model', 'auth_mode', 'api_key',
          'system_prompt', 'voice', 'mode', 'wake_enabled', 'wake_word',
          'wake_sensitivity', 'idle_close_s', 'pad_active_window_s', 'fixed_phrase', 'denoise', 'gate'}
# 新建连接的默认值：默认千问预填、VAD 连续、本地唤醒开、运动固定短语开。
DEFAULTS = {'provider': 'qwen_omni_realtime', 'auth_mode': 'bearer', 'mode': 'vad',
            'voice': 'Tina', 'system_prompt': '', 'wake_enabled': True, 'wake_word': '鸭鸭',
            'wake_sensitivity': 0.6, 'idle_close_s': 30, 'pad_active_window_s': 1.0,
            'fixed_phrase': True, 'denoise': 'high', 'gate': 'vad'}


class VoiceError(ValueError):
    """带 code/status 的业务错误，供 API 层转成对应 HTTP 响应。"""
    def __init__(self, code, message, status=400):
        super().__init__(message)
        self.code, self.status = code, status


def local_host(host):
    """判断是否本机/私网主机——只有这类才允许明文 ws://（其余必须 wss://）。"""
    if host == 'localhost' or host.endswith('.localhost') or host.endswith('.local'):
        return True
    try:
        addr = ipaddress.ip_address(host)
        return (addr.is_private or addr.is_loopback) and not (addr.is_unspecified or addr.is_multicast)
    except ValueError:
        return False


def wss_url(value):
    """校验 WSS 端点：须 wss://（本地可 ws://），禁账号/查询/片段/控制字符。

    查询串禁止是因为 model 单独成字段、由服务拼接，避免地址里夹带参数。
    """
    if not isinstance(value, str) or len(value) > 500 or any(c.isspace() or ord(c) < 32 or ord(c) == 127 for c in value):
        raise VoiceError('validation', 'WSS 地址格式不正确')
    if not value:
        return ''
    try:
        u = urlsplit(value)
        _ = u.port  # 触发端口合法性校验
        if (u.scheme not in ('ws', 'wss') or not u.hostname or u.username is not None
                or u.password is not None or '?' in value or '#' in value or '\\' in value
                or (u.scheme == 'ws' and not local_host(u.hostname))):
            raise ValueError()
    except ValueError:
        raise VoiceError('validation', 'WSS 地址须为 wss://；仅本地服务可用 ws://，且不能带账号、查询或片段') from None
    return value.rstrip('/')


def text(value, limit, field):
    """字符串字段校验：类型/长度/控制字符，去首尾空白。"""
    if not isinstance(value, str) or len(value) > limit or any(ord(c) < 32 or ord(c) == 127 for c in value):
        raise VoiceError('validation', f'{field} 格式或长度不正确')
    return value.strip()


def number(value, lo, hi, field):
    """数值字段校验：拒布尔（bool 是 int 子类），限区间。"""
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not (lo <= value <= hi):
        raise VoiceError('validation', f'{field} 须在 {lo}~{hi} 之间')
    return float(value)


def boolean(value, field):
    if not isinstance(value, bool):
        raise VoiceError('validation', f'{field} 须为布尔值')
    return value


class VoiceRealtime:
    """语音连接存储：多连接＋current_id，原子写、密钥脱敏、revision 绑定。"""
    def __init__(self, state_dir):
        # 私有配置文件，0600；state_dir 未配置时延迟报错（不拖垮整个网页）。
        self.path = Path(state_dir) / 'voice-realtime.json' if state_dir else None
        self._lock = threading.RLock()

    def _read(self):
        """读取并严格校验私有状态；任何损坏都保留原文件、报 503，不静默重置。"""
        if self.path is None:
            raise VoiceError('state', '语音设置存储目录尚未配置', 503)
        try:
            if not self.path.exists():
                return {'version': 1, 'generation': 0, 'current_id': None, 'connections': []}
            if self.path.stat().st_size > 100000:  # 防异常大文件
                raise ValueError()
            state = json.loads(self.path.read_text(encoding='utf-8'))
            if (not isinstance(state, dict) or set(state) != {'version', 'generation', 'current_id', 'connections'}
                    or state['version'] != 1 or type(state['generation']) is not int
                    or state['generation'] < 0 or not isinstance(state['connections'], list)
                    or len(state['connections']) > 10):
                raise ValueError()
            ids = set()
            for item in state['connections']:
                if not isinstance(item, dict) or not ({'id', 'revision'} <= set(item) <= {'id', 'revision'} | FIELDS):
                    raise ValueError()
                # 老版本存下的条目缺后来新增的字段（如 denoise/gate）：按默认值补齐，不静默清空。
                item.update({k: v for k, v in DEFAULTS.items() if k not in item})
                if (not isinstance(item['id'], str) or len(item['id']) != 24 or item['id'] in ids
                        or type(item['revision']) is not int or item['revision'] < 1):
                    raise ValueError()
                ids.add(item['id'])
                item.update(self._fields({k: v for k, v in item.items() if k not in ('id', 'revision')}))
            if state['current_id'] is not None and state['current_id'] not in ids:
                raise ValueError()
            return state
        except (OSError, ValueError, TypeError, KeyError, RecursionError):
            raise VoiceError('state', '语音配置无法读取，原文件已保留；请检查私有配置文件', 503) from None

    def _write(self, state):
        """原子写：临时文件 0600 → fsync → os.replace，避免半截文件；失败清理临时文件。"""
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = None
        try:
            fd, tmp = tempfile.mkstemp(prefix='.voice-realtime-', suffix='.tmp', dir=self.path.parent)
            with os.fdopen(fd, 'w', encoding='utf-8') as out:
                os.chmod(tmp, 0o600)
                json.dump(state, out, ensure_ascii=False)
                out.flush()
                os.fsync(out.fileno())
            os.replace(tmp, self.path)
            tmp = None
        except OSError:
            raise VoiceError('state', '语音配置未能保存', 503) from None
        finally:
            if tmp is not None:
                try:
                    os.unlink(tmp)
                except OSError:
                    pass

    def _fields(self, value):
        """校验并归一化一条连接的全部字段；未知字段拒绝（schema 严格）。"""
        if not isinstance(value, dict) or set(value) - (FIELDS | {'id', 'clear_key'}):
            raise VoiceError('validation', '语音连接字段不正确')
        provider = value.get('provider', DEFAULTS['provider'])
        mode = value.get('auth_mode', DEFAULTS['auth_mode'])
        if provider not in PROVIDERS or mode not in ('bearer', 'none'):
            raise VoiceError('validation', '提供商或认证方式不正确')
        # 千问预填公共端点；通用兼容/豆包由用户自填地址。
        url = wss_url(value.get('base_url', QWEN_WSS if provider == 'qwen_omni_realtime' else ''))
        if provider == 'qwen_omni_realtime' and not url:
            url = QWEN_WSS
        key = text(value.get('api_key', ''), 4096, 'API Key')
        dialog = value.get('mode', DEFAULTS['mode'])
        if dialog not in MODES:
            raise VoiceError('validation', '对话模式须为 vad 或 manual')
        gate = value.get('gate', DEFAULTS['gate'])
        if gate not in GATES:
            raise VoiceError('validation', '会话门控须为 vad/wake/none')
        denoise = value.get('denoise', DEFAULTS['denoise'])
        if denoise not in DENOISE_LEVELS:
            raise VoiceError('validation', '降噪档须为 off/low/moderate/high/very-high')
        return {'name': text(value.get('name', ''), 80, '连接名称'), 'provider': provider,
                'base_url': url, 'model': text(value.get('model', ''), 200, 'Model ID'),
                'auth_mode': mode, 'api_key': key,
                'system_prompt': text(value.get('system_prompt', ''), 4000, '系统 Prompt'),
                'voice': text(value.get('voice', DEFAULTS['voice']), 80, '音色'),
                'mode': dialog,
                'wake_enabled': boolean(value.get('wake_enabled', DEFAULTS['wake_enabled']), '唤醒开关'),
                'wake_word': text(value.get('wake_word', DEFAULTS['wake_word']), 40, '唤醒词'),
                'wake_sensitivity': number(value.get('wake_sensitivity', DEFAULTS['wake_sensitivity']), 0.0, 1.0, '唤醒灵敏度'),
                'idle_close_s': number(value.get('idle_close_s', DEFAULTS['idle_close_s']), 5, 600, '空闲关闭秒数'),
                'pad_active_window_s': number(value.get('pad_active_window_s', DEFAULTS['pad_active_window_s']), 0.2, 5.0, '手柄活跃窗口'),
                'fixed_phrase': boolean(value.get('fixed_phrase', DEFAULTS['fixed_phrase']), '固定短语开关'),
                'denoise': denoise,
                'gate': gate}

    @staticmethod
    def redact(value, state):
        """把任何字符串里出现的密钥替换成 [已隐藏]，递归处理 list/dict。"""
        if isinstance(value, str):
            for item in state['connections']:
                if item['api_key']:
                    value = value.replace(item['api_key'], '[已隐藏]')
            return value
        if isinstance(value, list):
            return [VoiceRealtime.redact(item, state) for item in value]
        if isinstance(value, dict):
            return {key: VoiceRealtime.redact(item, state) for key, item in value.items()}
        return value

    def _public(self, item, state):
        """对外视图：去掉 api_key 明文，只留 key_configured；算 missing/ready；文本脱敏。"""
        result = {k: v for k, v in item.items() if k != 'api_key'}
        result['key_configured'] = bool(item['api_key'])
        result['missing'] = [k for k in ('name', 'base_url', 'model') if not item[k]]
        if item['auth_mode'] == 'bearer' and not item['api_key']:
            result['missing'].append('api_key')
        result['ready'] = not result['missing']
        for key in ('name', 'base_url', 'model', 'system_prompt', 'voice', 'wake_word'):
            result[key] = self.redact(result[key], state)
        return result

    def view(self):
        with self._lock:
            state = self._read()
            return {'connections': [self._public(i, state) for i in state['connections']], 'current_id': state['current_id']}

    def save(self, values):
        """新建/更新一条连接。空密钥且同提供商同地址时沿用旧密钥（避免改个别名就丢 Key）。"""
        fields = self._fields(values)
        with self._lock:
            state = self._read()
            ident = values.get('id')
            old = next((i for i in state['connections'] if i['id'] == ident), None)
            if ident is not None and old is None:
                raise VoiceError('missing', '连接不存在', 404)
            if old is None and len(state['connections']) >= 10:
                raise VoiceError('limit', '最多保存 10 个连接')
            # 留空密钥＝保持原 Key（仅限同提供商+同地址+bearer）；换地址则需重填。
            if (old and not fields['api_key'] and not values.get('clear_key')
                    and fields['provider'] == old['provider'] and fields['base_url'] == old['base_url']
                    and fields['auth_mode'] == 'bearer'):
                fields['api_key'] = old['api_key']
            if values.get('clear_key') or fields['auth_mode'] == 'none':
                fields['api_key'] = ''
            item = {'id': ident or secrets.token_hex(12), 'revision': old['revision'] + 1 if old else 1, **fields}
            if old:
                state['connections'][state['connections'].index(old)] = item
            else:
                state['connections'].append(item)
            state['generation'] += 1
            self._write(state)
            return self._public(item, state)

    def _mutate(self, ident, delete):
        with self._lock:
            state = self._read()
            if ident is not None and not any(i['id'] == ident for i in state['connections']):
                raise VoiceError('missing', '连接不存在', 404)
            if delete:
                state['connections'] = [i for i in state['connections'] if i['id'] != ident]
                if state['current_id'] == ident:
                    state['current_id'] = None
            else:
                state['current_id'] = ident
            state['generation'] += 1
            self._write(state)

    def select(self, ident):
        """设为当前连接；未补齐（not ready）的连接不允许选中。"""
        with self._lock:
            if ident is not None:
                state = self._read()
                item = next((i for i in state['connections'] if i['id'] == ident), None)
                if item and not self._public(item, state)['ready']:
                    raise VoiceError('incomplete', '请先补齐并保存配置，再设为当前连接')
            self._mutate(ident, False)

    def delete(self, ident):
        self._mutate(ident, True)

    def private(self, ident, revision):
        """仅供 duck-voice 服务取含密钥的完整配置；返回值绝不序列化进响应/日志。

        revision 绑定：配置已变则报 stale，避免服务用旧配置。
        """
        with self._lock:
            state = self._read()
            item = next((i for i in state['connections'] if i['id'] == ident), None)
            if not item:
                raise VoiceError('missing', '连接不存在', 404)
            if type(revision) is not int or item['revision'] != revision:
                raise VoiceError('stale', '连接已更改，请重新读取设置', 409)
            return copy.deepcopy(item), state['generation']
