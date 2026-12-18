"""duck-voice 喇叭音量控制：逻辑 0–100，持久化到 /var/lib/duck-voice/volume.json。

真机声学环路实测（2026-12-20 duck-a060，1 kHz 正弦＋麦克风回录）：喇叭功放 PAM8406D 挂在
codec 的 Line 输出（LEFT_LOP/RIGHT_LOP），只有 Line 这一路控件会改变实际响度——
HP/HPCOM 那组归零，回录幅值 6955→6960（没变）；Line 这组归零，6955→13.5（掉约 48 dB）。
所以音量只写真正在链路上的三个控件：

    PCM Playback Volume        0..127（0.5 dB/步，127 = 0 dB）  数字级，恒设最大
    Line DAC Playback Volume   0..118（0.5 dB/步，118 = 0 dB）  逻辑 0–100 → 0..118
    Line Playback Volume       0..9  （1 dB/步，0 = 0 dB，9 = +9 dB）逻辑 0–100 → 0..9

逻辑 100 就是这三者的硬件上限（0 dB + 9 dB），等于开机脚本 aic3104-init.sh 的默认值；再想更响
只能给播放 PCM 加数字增益，mixer 里已经没余量。

红线：只碰喇叭输出，绝不修改 PGA Capture Volume 或任何麦克风采集控件。
显式操作失败返回 accepted: false；硬件或状态写入失败时回滚，不谎报成功、不破坏旧状态文件。
"""
import json
import math
import os
import subprocess
import tempfile
import threading

HARD_MAX_LINE_DAC = 118
HARD_MAX_LINE_GAIN = 9
PCM_VOLUME_MAX = 127
LEVEL_MIN = 0
LEVEL_MAX = 100
LEVEL_STEP = 10
DEFAULT_LEVEL = 100
DEFAULT_STATE_PATH = '/var/lib/duck-voice/volume.json'
STATE_VERSION = 1
# 只碰喇叭输出；PGA Capture Volume 属麦克风链，任何情况下都不能出现在这里。
PLAYBACK_CONTROLS = ('PCM Playback Volume', 'Line DAC Playback Volume', 'Line Playback Volume')
ACTIONS = ('set', 'up', 'down', 'mute', 'unmute')


class VolumeError(RuntimeError):
    """音量硬件或状态持久化失败。"""


def _env_int(env, name, default, hard_max):
    raw = env.get(name)
    if raw is None:
        return default
    try:
        value = int(float(raw))
    except (TypeError, ValueError):
        return default
    return max(0, min(hard_max, value))


def default_state():
    return {'version': STATE_VERSION, 'level': DEFAULT_LEVEL,
            'muted': False, 'before_mute': DEFAULT_LEVEL}


def _valid_level(value):
    return isinstance(value, int) and not isinstance(value, bool) and LEVEL_MIN <= value <= LEVEL_MAX


def mapping(level, dac_max=HARD_MAX_LINE_DAC, gain_max=HARD_MAX_LINE_GAIN):
    """逻辑 0–100 → (Line DAC, Line 末级增益)（与 set_playback_volume 的口径一致）。"""
    level = max(LEVEL_MIN, min(LEVEL_MAX, int(level)))
    return (int(round(dac_max * level / 100.0)), int(round(gain_max * level / 100.0)))


class VolumeController:
    """线程安全的喇叭音量状态机＋持久化。

    runner 可注入（默认 subprocess.run）；dac_max/gain_max 可注入，但硬上限仍是 118/9。
    state_path 可注入（默认 env DUCK_VOICE_VOLUME_STATE 或 /var/lib/duck-voice/volume.json）。
    """
    def __init__(self, state_path=None, dac_max=None, gain_max=None, runner=None, env=None):
        env = os.environ if env is None else env
        self.state_path = state_path or env.get('DUCK_VOICE_VOLUME_STATE') or DEFAULT_STATE_PATH
        if dac_max is None:
            dac_max = _env_int(env, 'DUCK_VOICE_PLAY_LINE_DAC', HARD_MAX_LINE_DAC, HARD_MAX_LINE_DAC)
        if gain_max is None:
            gain_max = _env_int(env, 'DUCK_VOICE_PLAY_LINE_GAIN', HARD_MAX_LINE_GAIN, HARD_MAX_LINE_GAIN)
        self.dac_max = max(0, min(HARD_MAX_LINE_DAC, int(dac_max)))
        self.gain_max = max(0, min(HARD_MAX_LINE_GAIN, int(gain_max)))
        self._runner = runner or subprocess.run
        self._lock = threading.Lock()
        self._state = default_state()
        self.load_error = None

    # ---- 状态读取/硬件应用 ----
    def load(self):
        """读取持久化状态；缺失/损坏时回退默认 100 且不覆盖原文件。"""
        with self._lock:
            self._state = self._read_state_locked()
            return dict(self._state)

    def _read_state_locked(self):
        path = os.path.abspath(self.state_path)
        try:
            with open(path, encoding='utf-8') as f:
                data = json.load(f)
        except FileNotFoundError:
            self.load_error = None
            return default_state()
        except Exception as error:
            self.load_error = '状态文件读取失败：%s' % error
            return default_state()
        keys = {'version', 'level', 'muted', 'before_mute'}
        if (not isinstance(data, dict) or set(data) != keys or data.get('version') != STATE_VERSION
                or not _valid_level(data.get('level')) or not isinstance(data.get('muted'), bool)
                or not _valid_level(data.get('before_mute'))):
            self.load_error = '状态文件格式无效'
            return default_state()
        self.load_error = None
        return {'version': STATE_VERSION, 'level': data['level'],
                'muted': data['muted'], 'before_mute': data['before_mute']}

    def state(self):
        with self._lock:
            return dict(self._state)

    def _effective_level(self, state):
        return 0 if state.get('muted') else state.get('level', DEFAULT_LEVEL)

    def _write_hardware(self, level):
        dac, gain = mapping(level, self.dac_max, self.gain_max)
        for name, value in (('PCM Playback Volume', PCM_VOLUME_MAX),
                            ('Line DAC Playback Volume', dac), ('Line Playback Volume', gain)):
            command = ['amixer', '-c', 'aic3104', 'cset', 'name=%s' % name, '%d,%d' % (value, value)]
            try:
                result = self._runner(command, stdout=subprocess.DEVNULL,
                                      stderr=subprocess.DEVNULL, timeout=5)
            except Exception as error:
                raise VolumeError('设置 %s 失败：%s' % (name, error))
            if isinstance(result, int):
                code = result
            elif result is None:
                code = 0
            else:
                code = getattr(result, 'returncode', 0)
            if code != 0:
                raise VolumeError('设置 %s 失败（amixer 返回 %s）' % (name, code))

    def apply(self, state=None):
        """把给定/当前状态应用到硬件（启动时用）；失败抛 VolumeError。"""
        with self._lock:
            target = dict(self._state) if state is None else dict(state)
            self._write_hardware(self._effective_level(target))
            self._state = target
            return dict(target)

    def prepare(self):
        """启动入口：加载状态并应用硬件，返回状态。失败抛 VolumeError，由调用方记日志。"""
        state = self.load()
        return self.apply(state)

    def _persist_locked(self, state):
        path = os.path.abspath(self.state_path)
        directory = os.path.dirname(path) or '.'
        tmp = None
        try:
            os.makedirs(directory, exist_ok=True)
            fd, tmp = tempfile.mkstemp(prefix='.volume-', suffix='.tmp', dir=directory)
            with os.fdopen(fd, 'w', encoding='utf-8') as f:
                json.dump(state, f, ensure_ascii=False)
                f.write('\n')
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp, path)
            tmp = None
            try:
                dfd = os.open(directory, os.O_RDONLY)
                try:
                    os.fsync(dfd)
                finally:
                    os.close(dfd)
            except OSError:
                pass  # 目录 fsync 是尽力而为；数据文件已经原子替换成功
        except Exception as error:
            raise VolumeError('状态文件写入失败：%s' % error)
        finally:
            if tmp is not None:
                try:
                    os.unlink(tmp)
                except OSError:
                    pass

    def _ok(self, action):
        state = dict(self._state)
        effective = self._effective_level(state)
        dac, gain = mapping(effective, self.dac_max, self.gain_max)
        return {'accepted': True, 'action': action, 'level': state['level'],
                'muted': state['muted'], 'before_mute': state['before_mute'],
                'effective_level': effective, 'line_dac': dac, 'line_gain': gain}

    @staticmethod
    def _reject(action, reason):
        return {'accepted': False, 'action': action, 'reason': str(reason)}

    def _commit_locked(self, new_state, action):
        """锁内两阶段提交：先硬件、再持久化；文件失败则回滚硬件和内存状态。"""
        old_state = dict(self._state)
        try:
            self._write_hardware(self._effective_level(new_state))
        except VolumeError as error:
            # 写入到一半失败（如末级失败而 DAC 已变）：尽力写回旧电平，保持硬件与状态一致。
            try:
                self._write_hardware(self._effective_level(old_state))
            except VolumeError:
                pass
            return self._reject(action, error)
        try:
            self._persist_locked(new_state)
        except VolumeError as error:
            try:
                self._write_hardware(self._effective_level(old_state))
            except VolumeError:
                pass  # 旧状态文件仍在，下次启动会按旧状态重设硬件
            return self._reject(action, error)
        self._state = dict(new_state)
        return self._ok(action)

    def execute(self, action, level=None):
        """执行 set/up/down/mute/unmute，返回 accepted 结果字典。"""
        if action not in ACTIONS:
            return self._reject(action if isinstance(action, str) else 'unknown', '未知音量操作')
        if action == 'set':
            if isinstance(level, bool) or not isinstance(level, (int, float)) or not math.isfinite(level):
                return self._reject(action, '音量必须是 0–100 的数字')
            level = int(round(level))
            if level < LEVEL_MIN or level > LEVEL_MAX:
                return self._reject(action, '音量超出范围 0–100')
        with self._lock:
            cur = dict(self._state)
            if action == 'set':
                new_state = {'version': STATE_VERSION, 'level': level,
                             'muted': False, 'before_mute': level}
            elif action == 'up':
                new_level = min(LEVEL_MAX, cur['level'] + LEVEL_STEP)
                new_state = {'version': STATE_VERSION, 'level': new_level,
                             'muted': False, 'before_mute': new_level}
            elif action == 'down':
                new_level = max(LEVEL_MIN, cur['level'] - LEVEL_STEP)
                new_state = {'version': STATE_VERSION, 'level': new_level,
                             'muted': False, 'before_mute': new_level}
            elif action == 'mute':
                new_state = {'version': STATE_VERSION, 'level': cur['level'],
                             'muted': True, 'before_mute': cur['level']}
            else:  # unmute
                restore = cur['level'] if not cur['muted'] else cur['before_mute']
                new_state = {'version': STATE_VERSION, 'level': restore,
                             'muted': False, 'before_mute': restore}
            return self._commit_locked(new_state, action)

    def set_level(self, level):
        return self.execute('set', level)

    def mute(self):
        return self.execute('mute')

    def unmute(self):
        return self.execute('unmute')
