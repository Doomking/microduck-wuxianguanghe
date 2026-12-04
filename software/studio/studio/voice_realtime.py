"""Private, atomic end-to-end voice configuration. No credentials enter snapshots.

Mirrors ai_connections.Connections (atomic write, key redaction, revision/stale
checks) but for the realtime speech-to-speech bridge (duck-voice). The base_url
is a WSS endpoint without query; the model id is a separate field and the service
appends ``?model=`` when connecting.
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

QWEN_WSS = 'wss://dashscope.aliyuncs.com/api-ws/v1/realtime'
PROVIDERS = ('qwen_omni_realtime', 'doubao_seeduplex')
MODES = ('vad', 'manual')
FIELDS = {'name', 'provider', 'base_url', 'model', 'auth_mode', 'api_key',
          'system_prompt', 'voice', 'mode', 'wake_enabled', 'wake_word',
          'wake_sensitivity', 'idle_close_s', 'pad_active_window_s', 'fixed_phrase'}
DEFAULTS = {'provider': 'qwen_omni_realtime', 'auth_mode': 'bearer', 'mode': 'vad',
            'voice': 'Tina', 'system_prompt': '', 'wake_enabled': True, 'wake_word': '鸭鸭',
            'wake_sensitivity': 0.6, 'idle_close_s': 30, 'pad_active_window_s': 1.0,
            'fixed_phrase': True}


class VoiceError(ValueError):
    def __init__(self, code, message, status=400):
        super().__init__(message)
        self.code, self.status = code, status


def local_host(host):
    if host == 'localhost' or host.endswith('.localhost') or host.endswith('.local'):
        return True
    try:
        addr = ipaddress.ip_address(host)
        return (addr.is_private or addr.is_loopback) and not (addr.is_unspecified or addr.is_multicast)
    except ValueError:
        return False


def wss_url(value):
    if not isinstance(value, str) or len(value) > 500 or any(c.isspace() or ord(c) < 32 or ord(c) == 127 for c in value):
        raise VoiceError('validation', 'WSS 地址格式不正确')
    if not value:
        return ''
    try:
        u = urlsplit(value)
        _ = u.port
        if (u.scheme not in ('ws', 'wss') or not u.hostname or u.username is not None
                or u.password is not None or '?' in value or '#' in value or '\\' in value
                or (u.scheme == 'ws' and not local_host(u.hostname))):
            raise ValueError()
    except ValueError:
        raise VoiceError('validation', 'WSS 地址须为 wss://；仅本地服务可用 ws://，且不能带账号、查询或片段') from None
    return value.rstrip('/')


def text(value, limit, field):
    if not isinstance(value, str) or len(value) > limit or any(ord(c) < 32 or ord(c) == 127 for c in value):
        raise VoiceError('validation', f'{field} 格式或长度不正确')
    return value.strip()


def number(value, lo, hi, field):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not (lo <= value <= hi):
        raise VoiceError('validation', f'{field} 须在 {lo}~{hi} 之间')
    return float(value)


def boolean(value, field):
    if not isinstance(value, bool):
        raise VoiceError('validation', f'{field} 须为布尔值')
    return value


class VoiceRealtime:
    def __init__(self, state_dir):
        self.path = Path(state_dir) / 'voice-realtime.json' if state_dir else None
        self._lock = threading.RLock()

    def _read(self):
        if self.path is None:
            raise VoiceError('state', '语音设置存储目录尚未配置', 503)
        try:
            if not self.path.exists():
                return {'version': 1, 'generation': 0, 'current_id': None, 'connections': []}
            if self.path.stat().st_size > 100000:
                raise ValueError()
            state = json.loads(self.path.read_text(encoding='utf-8'))
            if (not isinstance(state, dict) or set(state) != {'version', 'generation', 'current_id', 'connections'}
                    or state['version'] != 1 or type(state['generation']) is not int
                    or state['generation'] < 0 or not isinstance(state['connections'], list)
                    or len(state['connections']) > 10):
                raise ValueError()
            ids = set()
            for item in state['connections']:
                if not isinstance(item, dict) or set(item) != {'id', 'revision'} | FIELDS:
                    raise ValueError()
                if (not isinstance(item['id'], str) or len(item['id']) != 24 or item['id'] in ids
                        or type(item['revision']) is not int or item['revision'] < 1):
                    raise ValueError()
                ids.add(item['id'])
                self._fields({k: v for k, v in item.items() if k not in ('id', 'revision')})
            if state['current_id'] is not None and state['current_id'] not in ids:
                raise ValueError()
            return state
        except (OSError, ValueError, TypeError, KeyError, RecursionError):
            raise VoiceError('state', '语音配置无法读取，原文件已保留；请检查私有配置文件', 503) from None

    def _write(self, state):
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
        if not isinstance(value, dict) or set(value) - (FIELDS | {'id', 'clear_key'}):
            raise VoiceError('validation', '语音连接字段不正确')
        provider = value.get('provider', DEFAULTS['provider'])
        mode = value.get('auth_mode', DEFAULTS['auth_mode'])
        if provider not in PROVIDERS or mode not in ('bearer', 'none'):
            raise VoiceError('validation', '提供商或认证方式不正确')
        url = wss_url(value.get('base_url', QWEN_WSS if provider == 'qwen_omni_realtime' else ''))
        if provider == 'qwen_omni_realtime' and not url:
            url = QWEN_WSS
        key = text(value.get('api_key', ''), 4096, 'API Key')
        dialog = value.get('mode', DEFAULTS['mode'])
        if dialog not in MODES:
            raise VoiceError('validation', '对话模式须为 vad 或 manual')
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
                'fixed_phrase': boolean(value.get('fixed_phrase', DEFAULTS['fixed_phrase']), '固定短语开关')}

    @staticmethod
    def redact(value, state):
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
        fields = self._fields(values)
        with self._lock:
            state = self._read()
            ident = values.get('id')
            old = next((i for i in state['connections'] if i['id'] == ident), None)
            if ident is not None and old is None:
                raise VoiceError('missing', '连接不存在', 404)
            if old is None and len(state['connections']) >= 10:
                raise VoiceError('limit', '最多保存 10 个连接')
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
        """For the duck-voice service only; never serialize this return value to a response/log."""
        with self._lock:
            state = self._read()
            item = next((i for i in state['connections'] if i['id'] == ident), None)
            if not item:
                raise VoiceError('missing', '连接不存在', 404)
            if type(revision) is not int or item['revision'] != revision:
                raise VoiceError('stale', '连接已更改，请重新读取设置', 409)
            return copy.deepcopy(item), state['generation']
