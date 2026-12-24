"""duck-voice 真实运行时：ALSA 音频＋robotd JSON-RPC＋Vosk 唤醒＋千问 Realtime WSS 会话循环。

集成点落地（真机）：采集 aic3104 右声道 16k→上行；模型音频 24k→播放；工具经 robotd 执行；
本地唤醒词门控云会话；空闲超时关会话回唤醒。设计见 docs/端到端语音方案.md。
"""
import array
import asyncio
import base64
import json
import math
import os
import socket
import subprocess
import sys
import threading
import time
import wave
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
# websockets/vosk 在 asr-deps（与 duck-echo 共用），需显式加路径。
sys.path.insert(0, os.environ.get('ASR_DEPS', '/opt/microduck/resources/asr-deps'))
from duck_voice import load_config, session_update, audio_append, tool_result_item, route_response, pad_active
from voice_tools import ToolExecutor, tool_schemas
from voice_denoise import denoise_command, denoise_available
from voice_camera import capture_frame
from voice_avoid import (AvoidanceReflex, AvoidanceSupervisor, BLIND_MM, CENTER_AGREE_MM,
                         FEET_ROWS, GRADIENT_MM, GRADIENT_RATIO, STOP_MAX_MM,
                         SOLID_NEAR_MM, UPPER_ROWS,
                        CONFIRM_FRAMES, CONTRAST_MM, FRONT_CENTER, NEAR_MM,
                        RING_AROUND_FRONT)
from voice_tof import TOF_SOCK, tof_frames
from voice_gate import VoiceActivityGate, WakeHandoff
from voice_volume import PCM_VOLUME_MAX, VolumeController, mapping
import voice_battery

CAPTURE_DEV = os.environ.get('ECHO_CAPTURE', 'plughw:CARD=aic3104,DEV=0')
PLAYBACK_DEV = os.environ.get('ECHO_PLAYBACK', 'plughw:CARD=aic3104,DEV=0')
IN_RATE = 16000
OUT_RATE = 24000
ROBOT_SOCK = os.environ.get('ROBOT_SOCKET', '/run/robotd.sock')
# 播放软件补增益（dB）。真机 mixer 已顶满（PCM 127=0dB、Line DAC 118=0dB、Line 末级 +9dB），
# 再要更响只能给 PCM 做数字处理。千问 Tina 语音能量集中在 565Hz 附近，1–4kHz 比测试
# 波形低约 10dB；小喇叭上用高通＋两段 presence EQ、+10dB 补增益和软限幅后，真机声学回录
# 从 -23.5 LUFS 提升到 -18.3 LUFS。0 = 完全绕过处理。
DEFAULT_PLAY_GAIN_DB = 10.0
PLAY_CEILING = 32000
PLAY_LIMIT_KNEE_RATIO = 0.72
PLAY_HIGHPASS_HZ = 100.0
PLAY_PRESENCE_BANDS = ((1600.0, 0.8, 4.0), (3200.0, 1.0, 3.0))


def _play_gain_db():
    raw = os.environ.get('DUCK_VOICE_PLAY_GAIN_DB')
    if raw is None:
        return DEFAULT_PLAY_GAIN_DB
    try:
        value = float(raw)
    except ValueError:
        return DEFAULT_PLAY_GAIN_DB
    return max(0.0, min(12.0, value)) if value == value else DEFAULT_PLAY_GAIN_DB


def _highpass_coeffs(rate, f0, q):
    """RBJ 二阶高通；返回 [b0,b1,b2,a1,a2,x1,x2,y1,y2]（已除以 a0）。"""
    w0 = 2.0 * math.pi * f0 / rate
    c, s = math.cos(w0), math.sin(w0)
    alpha = s / (2.0 * q)
    b0, b1, b2 = (1.0 + c) / 2.0, -(1.0 + c), (1.0 + c) / 2.0
    a0, a1, a2 = 1.0 + alpha, -2.0 * c, 1.0 - alpha
    return [b0 / a0, b1 / a0, b2 / a0, a1 / a0, a2 / a0, 0.0, 0.0, 0.0, 0.0]


def _peaking_coeffs(rate, f0, q, gain_db):
    """RBJ 二阶 peaking EQ；返回 [b0,b1,b2,a1,a2,x1,x2,y1,y2]（已除以 a0）。"""
    amp = 10.0 ** (gain_db / 40.0)
    w0 = 2.0 * math.pi * f0 / rate
    c, s = math.cos(w0), math.sin(w0)
    alpha = s / (2.0 * q)
    b0, b1, b2 = 1.0 + alpha * amp, -2.0 * c, 1.0 - alpha * amp
    a0, a1, a2 = 1.0 + alpha / amp, -2.0 * c, 1.0 - alpha / amp
    return [b0 / a0, b1 / a0, b2 / a0, a1 / a0, a2 / a0, 0.0, 0.0, 0.0, 0.0]


class PlaybackDsp:
    """流式播放处理：高通 → presence EQ → 补增益 → 软限幅。

    滤波器状态跨 chunk 保留，避免分块边界产生咔嗒声。限幅在 72% ceiling 以上用 tanh
    平滑压峰，而不是把整块等比缩回去；这正是音量已经到 100% 后仍能提升听感响度、
    同时不硬削波的关键。gain_db=0 时完全绕过，输出与输入逐字节一致。
    """
    def __init__(self, gain_db=None, ceiling=PLAY_CEILING, eq=True, rate=OUT_RATE):
        if gain_db is None:
            gain_db = _play_gain_db()
        self.gain_db = max(0.0, float(gain_db)) if gain_db == gain_db else 0.0
        self.enabled = self.gain_db > 0.0
        self.ceiling = max(1.0, min(float(ceiling), 32767.0))
        self.knee = self.ceiling * PLAY_LIMIT_KNEE_RATIO
        self.gain = 10.0 ** (self.gain_db / 20.0) if self.enabled else 1.0
        self.filters = []
        if self.enabled and eq:
            self.filters.append(_highpass_coeffs(rate, PLAY_HIGHPASS_HZ, 0.707))
            self.filters.extend(_peaking_coeffs(rate, f0, q, gain)
                                for f0, q, gain in PLAY_PRESENCE_BANDS)

    def process(self, pcm):
        """处理一段 16-bit 小端单声道 PCM；奇数尾字节原样保留。"""
        if not self.enabled or len(pcm) < 2:
            return pcm
        even = len(pcm) - (len(pcm) % 2)
        samples = array.array('h')
        samples.frombytes(pcm[:even])
        if sys.byteorder != 'little':
            samples.byteswap()
        out = array.array('h')
        append = out.append
        filters = self.filters
        gain, knee, ceiling, width = self.gain, self.knee, self.ceiling, self.ceiling - self.knee
        for sample in samples:
            value = float(sample)
            for f in filters:
                y = (f[0] * value + f[1] * f[5] + f[2] * f[6]
                     - f[3] * f[7] - f[4] * f[8])
                f[6], f[5] = f[5], value
                f[8], f[7] = f[7], y
                value = y
            value *= gain
            magnitude = abs(value)
            if magnitude > knee:
                value = math.copysign(knee + width * math.tanh((magnitude - knee) / width), value)
            append(max(-32768, min(32767, int(round(value)))))
        if sys.byteorder != 'little':
            out.byteswap()
        return out.tobytes() + pcm[even:]


def boost_pcm(pcm, gain_db=None, ceiling=PLAY_CEILING, eq=True):
    """单次播放的软件处理；流式回复由 ReplyStream 持有一个 PlaybackDsp 以保留滤波状态。"""
    return PlaybackDsp(gain_db=gain_db, ceiling=ceiling, eq=eq).process(pcm)


# 本地预录 WAV（随包发布，不用云端 TTS）。文件与 voice_runtime.py 同目录，安装脚本/更新包白名单同步。
PHRASE_WAV = {
    '已卸力': 'phrase_relaxed.wav',
    '即将关机': 'phrase_shutdown.wav',
    voice_battery.PHRASE_LOW: 'battery_low_15.wav',
    voice_battery.PHRASE_CRITICAL: 'battery_critical_10.wav',
}


def phrase_wav_path(phrase, base=None):
    """短语 key → WAV 路径；没有预录资产的返回 None（调用方回退 chirp 占位）。"""
    name = PHRASE_WAV.get(phrase)
    if not name:
        return None
    return Path(base or HERE) / name


def load_wav_pcm(path):
    """读 PCM16 单声道 WAV → (裸 PCM 字节, 采样率)。格式不对抛 ValueError（调用方只记日志）。"""
    with wave.open(str(path), 'rb') as w:
        if w.getcomptype() != 'NONE':
            raise ValueError('不是未压缩 PCM')
        if w.getnchannels() != 1:
            raise ValueError('不是单声道（%d 声道）' % w.getnchannels())
        if w.getsampwidth() != 2:
            raise ValueError('不是 16-bit（%d 字节/样本）' % w.getsampwidth())
        rate = w.getframerate()
        if rate <= 0:
            raise ValueError('采样率非法：%r' % rate)
        frames = w.readframes(w.getnframes())
    if not frames:
        raise ValueError('空音频')
    return frames, rate


PHRASE_PLAY_GRACE_S = 0.3   # 短语播完再静音这么久，防喇叭尾音/混响回录成自激


def load_phrase_pcm(phrase, base=None):
    """短语 key → (PCM16 单声道字节, 采样率)；没有资产/读不出来 → None（只记日志，不抛）。"""
    path = phrase_wav_path(phrase, base)
    if path is None:
        print('[duck-voice] 无预录短语资产:', phrase, flush=True)
        return None
    try:
        return load_wav_pcm(path)
    except Exception as e:  # 缺文件/格式不对：只记日志，让调用方回退 chirp，不炸 daemon
        print('[duck-voice] 短语 WAV 读取失败 %s: %s: %s' % (path.name, type(e).__name__, e), flush=True)
        return None


def pcm_seconds(frames, rate):
    """PCM16 单声道字节时长（秒）。"""
    return len(frames) / 2.0 / float(rate)


async def play_pcm(audio, frames, rate):
    """不阻塞事件循环地播 PCM16 单声道（放线程）。失败只记日志，返回 True/False。"""
    try:
        await asyncio.to_thread(audio.play, frames, rate)
        return True
    except Exception as e:
        print('[duck-voice] 播放失败: %s: %s' % (type(e).__name__, e), flush=True)
        return False


def session_ends_after(action):
    """处理完这条动作后是否结束本次云端会话、回本地 VAD 重开。

    摄像头回合：视觉回复播完（camera_end）或回合内出错（end_session）都关会话——
    同会话里旧图会留在上下文，模型下一问不调 duck_camera 就照旧图复述（真机复读事故）。
    """
    return action.get('action') == 'camera_end' or bool(action.get('end_session'))


def uplink_blocked(play_gate, sound_until, now, camera_pause=False):
    """上行麦克风这一帧要不要丢弃。

    三种情况：半双工静音窗（模型音频/本地短语播放中＋收尾 grace）、叫声静音窗、
    摄像头临时 manual 回合（capture_pause：上行缓冲只放那一帧图，别混进真实人声）。
    """
    return bool(camera_pause) or now < play_gate['mute_until'] or now < sound_until


async def announce_phrase(phrase, audio, robot, play_gate, base=None):
    """播一条本地预录短语 WAV（固定反馈/电量提醒）；播之前先把上行静音窗设好。

    没有资产/读不出来才退回 robot.sound chirp（不静默）。返回是否播了 WAV。
    play_gate['mute_until']：半双工静音闸门（单调时间），WAV 时长＋收尾 grace。
    """
    loaded = load_phrase_pcm(phrase, base)
    if loaded:
        frames, rate = loaded
        dur = pcm_seconds(frames, rate)
        play_gate['mute_until'] = max(play_gate['mute_until'],
                                      time.monotonic() + dur + PHRASE_PLAY_GRACE_S)
        if await play_pcm(audio, frames, rate):
            return True
    play_gate['mute_until'] = max(play_gate['mute_until'], time.monotonic() + 0.9)
    try:
        await robot.call('robot.sound', {'tag': 'chirp'})
    except Exception as e:
        print('[duck-voice] chirp 回退失败: %s: %s' % (type(e).__name__, e), flush=True)
    return False


class AlsaIO:
    """采集：arecord 立体声 16k →(可选 webrtcdsp 降噪)→单声道 PCM16。播放：单声道→立体声 24k。

    denoise：降噪管线命令（voice_denoise.denoise_command）；None=原始抽右声道(index1)。
    降噪管线输出已是单声道，直接读；原始模式每 4 字节帧取后 2 字节（右声道）。
    """
    def __init__(self, denoise=None):
        self.denoise = denoise
        self._procs = []      # 当前采集进程（arecord＋降噪），stop_capture 终止它们
        self._stop = False

    def _terminate(self):
        for p in self._procs:  # 先停降噪再停 arecord，避免泄漏占麦
            try:
                p.terminate()
                p.wait(timeout=3)
            except Exception:
                try:
                    p.kill()
                except Exception:
                    pass
        self._procs = []

    def stop_capture(self):
        """会话关闭时调用：终止 arecord/降噪→阻塞 read 返回 EOF→采集线程退出，防跨会话泄漏占麦。"""
        self._stop = True
        self._terminate()

    def capture_stream(self):
        self._stop = False
        proc = subprocess.Popen(['arecord', '-q', '-D', CAPTURE_DEV, '-t', 'raw',
                                 '-f', 'S16_LE', '-c', '2', '-r', str(IN_RATE)],
                                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        cleaner = None
        self._procs = [proc]
        try:
            if self.denoise:
                cleaner = subprocess.Popen(self.denoise, stdin=proc.stdout,
                                           stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
                self._procs.append(cleaner)
                proc.stdout.close()  # 让降噪进程独占 arecord 输出
                src = cleaner.stdout
                while not self._stop:
                    block = src.read(4096)  # 降噪后单声道
                    if not block:
                        break
                    yield block
            else:
                while not self._stop:
                    block = proc.stdout.read(4096)  # 立体声帧
                    if not block:
                        break
                    mono = b''.join(block[i + 2:i + 4] for i in range(0, len(block) - 3, 4))
                    yield mono
        finally:
            self._terminate()

    def play(self, pcm_mono, rate=OUT_RATE):
        # 单声道→立体声（每样本重复到 L/R）；先过软件增益＋限幅
        pcm_mono = boost_pcm(pcm_mono)
        stereo = b''.join(pcm_mono[i:i + 2] * 2 for i in range(0, len(pcm_mono), 2))
        proc = subprocess.Popen(['aplay', '-q', '-D', PLAYBACK_DEV, '-t', 'raw',
                                 '-f', 'S16_LE', '-c', '2', '-r', str(rate)],
                                stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            proc.stdin.write(stereo)
            proc.stdin.close()
            proc.wait(timeout=30)
        except Exception:
            proc.kill()


class CaptureFeed:
    """把采集流搬进 asyncio 队列：阻塞读放线程，async pump 收帧上行。

    有 handoff（唤醒交接）时用流里还没读完的那条，并把触发前的预录块先按序入队；
    没有就新起一条采集流。**建会话之前就 start()**：WSS 握手＋session.update 的 1–3 秒里
    说的语音先攒在队列里，session.updated 之后立刻补发，不丢触发唤醒的那句话。
    """
    def __init__(self, audio, queue, loop, handoff=None):
        self.audio = audio
        self.queue = queue
        self.loop = loop
        self.handoff = handoff
        self._stop = threading.Event()
        self._thread = None

    def start(self):
        if self.handoff is not None:
            for mono in self.handoff.pre:
                self.queue.put_nowait(mono)
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()
        return self

    def _run(self):
        src = self.handoff.stream if self.handoff is not None else self.audio.capture_stream()
        try:
            for mono in src:
                if self._stop.is_set():
                    break
                self.loop.call_soon_threadsafe(self.queue.put_nowait, mono)
        except Exception as e:
            print('[duck-voice] 采集线程异常: %s: %s' % (type(e).__name__, e), flush=True)
        finally:
            try:
                src.close()
            except Exception:
                pass

    def stop(self, timeout=4):
        """停采集：终止 arecord/降噪→阻塞 read 返回 EOF→采集线程退出，防跨会话泄漏占麦。"""
        self._stop.set()
        self.audio.stop_capture()
        if self._thread is not None:
            self._thread.join(timeout=timeout)


class ReplyStream:
    """One ALSA process per reply, 150 ms startup buffer, bounded pipe backpressure."""
    def __init__(self):
        self.pending = bytearray()
        self.proc = None
        self.dsp = PlaybackDsp()
        self.frames = self.chunks = 0
        self.last = self.gap = 0

    async def feed(self, data):
        import asyncio
        now = time.monotonic()
        if self.last:
            self.gap = max(self.gap, now - self.last)
        self.last = now
        self.chunks += 1
        self.pending.extend(data)
        if self.proc is None and len(self.pending) < OUT_RATE * 2 * 150 // 1000:
            return
        await self.flush()

    async def flush(self):
        import asyncio
        count = len(self.pending) // 2
        if not count:
            return
        if self.proc is None:
            self.proc = await asyncio.create_subprocess_exec(
                'aplay', '-D', PLAYBACK_DEV, '-t', 'raw', '-f', 'S16_LE',
                '-c', '2', '-r', str(OUT_RATE), '--buffer-time=120000',
                stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.DEVNULL)
        mono = self.dsp.process(bytes(self.pending[:count*2]))  # 跨块滤波＋增益＋软限幅
        del self.pending[:count*2]
        stereo = bytearray(count * 4)
        stereo[0::4] = mono[0::2]
        stereo[2::4] = mono[0::2]
        stereo[1::4] = mono[1::2]
        stereo[3::4] = mono[1::2]
        self.proc.stdin.write(stereo)
        await asyncio.wait_for(self.proc.stdin.drain(), 5)
        self.frames += count

    async def finish(self):
        import asyncio
        await self.flush()
        if self.proc:
            self.proc.stdin.close()
            rc = await asyncio.wait_for(self.proc.wait(), 6)
            if rc:
                raise RuntimeError('aplay exited %s' % rc)
            print('[duck-voice] stream chunks=%d pcm_ms=%d max_feed_gap_ms=%d' %
                  (self.chunks, self.frames*1000//OUT_RATE, self.gap*1000), flush=True)
        if self.pending:
            print('[duck-voice] incomplete PCM sample', flush=True)
        self.__init__()

    async def abort(self):
        if self.proc and self.proc.returncode is None:
            try:
                self.proc.kill()
            except ProcessLookupError:
                pass
            await self.proc.wait()
        self.__init__()


def set_capture_gain(value=60):
    """启动时配置麦克风采集：启用 ADC HPF（关键）＋设 PGA 增益（默认 60≈30dB）。

    真机教训（核心根因）：ADC HPF Cut-off 若为 Disabled，外接/板载咪头的直流偏置（实测约 12000）
    会饱和输入级、淹没人声，云端 VAD 永远不触发；启用 HPF（0.0045xFs）滤掉直流后语音立刻清晰。
     codec 复位/alsa-restore 可能把 HPF 关回 Disabled，故每次启动强制启用，不依赖保存状态。
    增益过高（如 +20dB 以上近讲）会削顶，60 配合 HPF 与降噪 gain-control 电平合适。
    """
    def _cset(name, val):
        subprocess.run(['amixer', '-c', 'aic3104', 'cset', f'name={name}', val],
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=5)
    try:
        # 路由固化：默认板载 Mic3R（已验证识别可靠），不依赖排查时遗留的手动 mixer 状态。
        # 外接 J2/J9 有 40Hz 电气干扰会损坏识别，待硬件治本后再启用。
        _cset('Right PGA Mixer Mic3R Switch', 'on')
        _cset('Right PGA Mixer Line1R Switch', 'off')
        _cset('Right PGA Mixer Line1L Switch', 'off')
        # ADC HPF：1 = 0.0045xFs，滤直流＋低频 hum（之前 Disabled 是「突然不响应」的根因）。
        _cset('ADC HPF Cut-off', '1,1')
        _cset('PGA Capture Volume', f'{value},{value}')
    except Exception:
        pass  # 无声卡/控件时不致命，沿用当前电平


def set_playback_volume(line_dac=118, line_gain=9):
    """启动兜底：把喇叭输出设到 Line 路径音量（真机声学实测唯一驱动喇叭的那一路）。

    喇叭功放 PAM8406D 挂 codec 的 LEFT_LOP/RIGHT_LOP：PCM 127（0 dB 数字级）
    ＋ 'Line DAC Playback Volume' 118（0 dB）＋ 'Line Playback Volume' 9（+9 dB 末级）
    = 这台机器的硬件上限，与开机脚本 aic3104-init.sh 的默认值一致。
    HP/HPCOM 那组控件不在喇叭链路上（全归零回录音量不变），不再碰。
    """
    for name, val in [('PCM Playback Volume', PCM_VOLUME_MAX),
                      ('Line DAC Playback Volume', line_dac), ('Line Playback Volume', line_gain)]:
        try:
            subprocess.run(['amixer', '-c', 'aic3104', 'cset', f'name={name}', f'{val},{val}'],
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=5)
        except Exception:
            pass


class RobotClient:
    """robotd Unix socket JSON-RPC（每次新开连接，类比 duck-echo）。"""
    def __init__(self, sock=ROBOT_SOCK):
        self.sock = sock

    def _call_sync(self, method, params=None):
        # 阻塞式 Unix socket JSON-RPC（放线程里跑，避免卡死 asyncio 事件循环）。
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:
            s.settimeout(5)
            s.connect(self.sock)
            req = json.dumps({'jsonrpc': '2.0', 'id': 1, 'method': method, 'params': params or {}}) + '\n'
            s.sendall(req.encode())
            buf = b''
            while not buf.endswith(b'\n'):
                chunk = s.recv(65536)
                if not chunk:
                    break
                buf += chunk
        resp = json.loads(buf or b'{}')
        return resp.get('result', resp)

    async def call(self, method, params=None):
        # ToolExecutor 约定 robot.call 为 async；阻塞 IO 经 to_thread 下放，保持 recv 循环响应。
        import asyncio
        return await asyncio.to_thread(self._call_sync, method, params)

    def _notify_sync(self, method, params=None):
        # robot.mouth / robot.head 是通知（不带 id、不回话；robotd 通知路径处理，见 pad.RobotPort）。
        line = json.dumps({'jsonrpc': '2.0', 'method': method, 'params': params or {}}) + '\n'
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:
            s.settimeout(2)
            s.connect(self.sock)
            s.sendall(line.encode())

    async def notify(self, method, params=None):
        import asyncio
        await asyncio.to_thread(self._notify_sync, method, params)


def wake_grammar(word):
    """唤醒词 spotting 语法：只认唤醒词＋[unk]。限定词表大幅提升唤醒准确率（全词表易误识/漏识）。"""
    return json.dumps([word, '[unk]'], ensure_ascii=False)


def wake_match(text, word):
    """识别文本是否含唤醒词（去空格匹配）。纯函数，便于单测。"""
    if not text or not word:
        return False
    return word in text.replace(' ', '')


class WakeGate:
    """本地 Vosk 唤醒词 spotting：听到唤醒词返回 True。

    用语法限定识别器（wake_grammar）只认唤醒词＋[unk]，比全词表 spotting 稳得多。
    rec 可注入（测试用假识别器）；默认复用 asr-deps＋small-cn 模型。
    """
    def __init__(self, word, sensitivity=0.6, rec=None,
                 model_path='/opt/microduck/resources/models/vosk-model-small-cn-0.22'):
        self.word = word
        self.sensitivity = sensitivity
        if rec is not None:
            self.rec = rec
        else:
            sys.path.insert(0, '/opt/microduck/resources/asr-deps')
            from vosk import Model, KaldiRecognizer
            self.rec = KaldiRecognizer(Model(model_path), IN_RATE, wake_grammar(word))

    def wait_for_speech(self, audio: AlsaIO, timeout=60, should_stop=None):
        """听到唤醒词 → WakeHandoff（采集流保持打开），没听到 → None。

        与 VoiceActivityGate.wait_for_speech 同名统一（唤醒词在语义上是「特定人声」）。触发时
        不关流：会话在 WSS 握手期间接着读同一条流，唤醒词后面那半句（「鸭鸭，往前走」的
        「往前走」）才不会被丢掉。
        """
        deadline = time.monotonic() + timeout if timeout else None
        gen = audio.capture_stream()
        try:
            for mono in gen:
                if should_stop is not None and should_stop():
                    return None
                if deadline is not None and time.monotonic() > deadline:
                    return None
                # 端点结果与_partial 都查，唤醒词一出现即触发（不必等说完）。
                if self.rec.AcceptWaveform(mono):
                    text = json.loads(self.rec.Result()).get('text', '')
                else:
                    text = json.loads(self.rec.PartialResult()).get('partial', '')
                if wake_match(text, self.word):
                    handoff = WakeHandoff(gen)
                    gen = None
                    return handoff
            return None
        finally:
            if gen is not None:
                gen.close()  # 没交接成：关流触发 finally，终止 arecord，避免泄漏占麦

    def listens_for_wake(self, audio: AlsaIO, timeout=60, should_stop=None):
        """旧接口：只返回 True/False（触发即关流）。"""
        handoff = self.wait_for_speech(audio, timeout, should_stop)
        if handoff is None:
            return False
        handoff.close()
        return True

    def listens_for_speech(self, audio, timeout=60, should_stop=None):
        return self.listens_for_wake(audio, timeout, should_stop)


def avoidance_params(config=None):
    """避障参数：优先级 环境变量 > 配置 avoidance 段 > 代码默认。

    真机调参（尤其分区索引 front_zones/ring_zones 和 contrast_mm）不必回头改 Studio 代码：
    首选在配置 JSON 里加一段
    "avoidance": {"near_mm": 420, "contrast_mm": 80, "blind_mm": 100,
                  "front_zones": [27,28,35,36], "ring_zones": [...],
                  "confirm_frames": 3, "stale_s": 2.0, "enable": true}；
    临时试验用环境变量（service 进程环境，用 drop-in 给）：
    `sudo systemctl edit duck-voice` 写 `[Service]` + `Environment=DUCK_AVOID_NEAR=420` 再 restart。
    返回 (reflex 参数, supervisor 参数)。
    """
    av = (config or {}).get('avoidance') or {}

    def num(key, env, default):
        raw = os.environ.get(env)
        if raw not in (None, ''):
            try:
                return float(raw)
            except ValueError:
                pass
        val = av.get(key)
        try:
            return default if val is None else float(val)
        except (TypeError, ValueError):
            return default

    def flag(key, env, default):
        raw = os.environ.get(env)
        if raw not in (None, ''):
            return raw.strip().lower() not in ('0', 'false', 'off', 'no')
        val = av.get(key)
        return default if val is None else bool(val)

    def zone_list(key, env, default):
        """64 区索引表；接受 "27,28,35,36" 字符串或 JSON 数组，越界/非数字整表作废回默认。"""
        raw = os.environ.get(env)
        src = raw if raw not in (None, '') else av.get(key)
        if isinstance(src, str):
            src = src.replace(';', ',').split(',')
        if not isinstance(src, (list, tuple)) or not src:
            return list(default)
        try:
            out = sorted({int(float(x)) for x in src})
        except (TypeError, ValueError):
            return list(default)
        if not out or any(i < 0 or i > 63 for i in out):
            return list(default)
        return out

    reflex_kwargs = {
        'near_mm': num('near_mm', 'DUCK_AVOID_NEAR', NEAR_MM),
        'contrast_mm': num('contrast_mm', 'DUCK_AVOID_CONTRAST', CONTRAST_MM),
        'blind_mm': num('blind_mm', 'DUCK_AVOID_BLIND', BLIND_MM),
        'agree_mm': num('agree_mm', 'DUCK_AVOID_AGREE', CENTER_AGREE_MM),
        'grad_mm': num('grad_mm', 'DUCK_AVOID_GRAD', GRADIENT_MM),
        'grad_ratio': num('grad_ratio', 'DUCK_AVOID_GRAD_RATIO', GRADIENT_RATIO),
        'stop_max_mm': num('stop_max_mm', 'DUCK_AVOID_STOPMAX', STOP_MAX_MM),
        'solid_near_mm': num('solid_near_mm', 'DUCK_AVOID_SOLID', SOLID_NEAR_MM),
        'layout': {'front': zone_list('front_zones', 'DUCK_AVOID_FRONT', FRONT_CENTER),
                   'ring': zone_list('ring_zones', 'DUCK_AVOID_RING', RING_AROUND_FRONT),
                   'upper': zone_list('upper_rows', 'DUCK_AVOID_UPPER', UPPER_ROWS),
                   'feet': zone_list('feet_rows', 'DUCK_AVOID_FEET', FEET_ROWS)},
    }
    supervisor_kwargs = {
        'confirm': int(num('confirm_frames', 'DUCK_AVOID_CONFIRM', CONFIRM_FRAMES)),
        'stale_s': num('stale_s', 'DUCK_AVOID_STALE', 2.0),
        'enabled': flag('enable', 'DUCK_AVOID_ENABLE', True),
    }
    return reflex_kwargs, supervisor_kwargs


def avoidance_heartbeat_line(supervisor, decision):
    """避障心跳一行：帧龄＋票数＋急停次数＋tick 数＋当下毫米细节。

    真机 2026-12-09 的教训：日志只在「状态跳变」时打印，键 (action, reason, stale)
    六分钟不动，看着就像进程卡死——实际上票箱在动、帧在来，但没有一行日志能证明。
    所以这几个字段必须同时出现，用来一眼区分「数据没接上」和「接上了但判定不动」：
      帧龄 None → 一帧都没收到；帧龄很小而票数不动 → 判定侧问题；tick 不涨 → 循环死了。
    """
    votes = decision.get('votes')
    age = decision.get('frame_age_ms')
    return '避障心跳: %s 帧龄%s 票%s 急停%d次 tick%d  %s' % (
        decision.get('action'), '未知' if age is None else '%dms' % age,
        '%d/%d' % votes if votes else '-',
        supervisor.stops, supervisor.ticks, supervisor.last_debug or '')


def run_daemon(config_path):
    config = load_config(config_path)
    if not config:
        raise SystemExit('未选择端到端语音连接（先在 Studio 设置里保存并设为当前）')
    import asyncio
    import websockets
    from voice_client import RealtimeClient, VoiceSession
    set_capture_gain(int(os.environ.get('DUCK_VOICE_CAPTURE_GAIN', '60')))  # 启用 ADC HPF 去直流＋合适增益，保证 VAD 可识别
    # 喇叭音量：恢复上次用语音调好的档位（/var/lib/duck-voice/volume.json）并应用硬件；
    # 无状态文件时即默认 100（Line DAC 118 / 末级 +9 dB = 硬件上限）。写不进去/声卡失败只记日志、不挡语音。
    volume = VolumeController()
    try:
        vstate = volume.prepare()
        eff = 0 if vstate.get('muted') else vstate.get('level')
        print('[duck-voice] 音量: %s%%%s LineDAC=%d LineGain=%d' % (
            vstate.get('level'), '（静音）' if vstate.get('muted') else '',
            *mapping(eff, volume.dac_max, volume.gain_max)), flush=True)
    except Exception as e:
        print('[duck-voice] 恢复音量失败，退回默认上限电平:', e, flush=True)
        set_playback_volume(int(os.environ.get('DUCK_VOICE_PLAY_LINE_DAC', '118')),
                            int(os.environ.get('DUCK_VOICE_PLAY_LINE_GAIN', '9')))
    # 降噪：风扇/环境噪声会淹没原始麦克风致云端 VAD 失效；对齐 duck-echo 加 webrtcdsp。
    # 配置 denoise=off 或系统无 webrtcdsp 时回退原始采集。
    denoise_level = config.get('denoise', 'high')
    denoise = denoise_command(channel=1, rate=IN_RATE, level=denoise_level) \
        if denoise_level in ('low', 'moderate', 'high', 'very-high') and denoise_available() else None
    print('[duck-voice] 降噪:', denoise_level if denoise else 'off(原始)', flush=True)
    audio = AlsaIO(denoise=denoise)
    robot = RobotClient()
    # 避障监督：后台订阅 ToF，障碍时主动 robot.stop＋否决新运动命令（纯本地、断网可用）。
    # 否决必须用 decide_now（命令那一刻的这一帧）；用 last_decision 会把上一轮的滞後判定
    # 一直挂在执行器上——真机表现就是「前面没东西也不肯走」。
    tof_state = {'zones': []}
    # 姿态：地面梯度判据要区分「撞墙」和「坐着时身子糊住视场」，两者梯度都≈0。
    # None=还没读到/robotd 没答 → 不启用该判据（宁放行，也别把坐着变成走不了）。
    posture_state = {'moving': None, 'at': 0.0}
    reflex_kwargs, sup_kwargs = avoidance_params(config)
    reflex = AvoidanceReflex(**reflex_kwargs)
    supervisor = AvoidanceSupervisor(robot, lambda: (tof_state['zones'], None),
                                     reflex=reflex,
                                     posture=lambda: posture_state['moving'],
                                     **sup_kwargs)
    executor = ToolExecutor(robot, camera=capture_frame, avoidance=supervisor.decide_now, volume=volume)
    print('[duck-voice] 避障: %s 中心区=%s 邻域=%d格 near=%dmm 凸出>=%dmm 盲区=%dmm '
          '第2小±%dmm 确认=%d票/窗%d帧 断流>%.1fs放行' % (
        '开' if sup_kwargs['enabled'] else '关', reflex_kwargs['layout']['front'],
        len(reflex_kwargs['layout']['ring']), int(reflex.near_mm), int(reflex.contrast_mm),
        int(reflex.blind_mm), int(reflex.agree_mm), supervisor.confirm, supervisor.window,
        sup_kwargs['stale_s']), flush=True)
    print('[duck-voice] 避障-大件: 地面梯度<%dmm 且 上/脚比<%.2f 且 脚带与中心<%dmm '
          '且 姿态=行进 才判停（上带=%d格 脚带=%d格）' % (
        int(reflex.grad_mm), reflex.grad_ratio, int(reflex.stop_max_mm),
        len(reflex_kwargs['layout']['upper']), len(reflex_kwargs['layout']['feet'])), flush=True)
    gate_mode = config.get('gate', 'vad')  # none=云端常听; vad=人声门控(省额度); wake=本地唤醒词
    wake = None
    if gate_mode == 'wake' and config.get('wake_enabled', True):
        wake = WakeGate(config.get('wake_word', '鸭鸭'), config.get('wake_sensitivity', 0.6))
    elif gate_mode == 'vad':
        wake = VoiceActivityGate()  # 只判有人声，不识别内容
    tools = tool_schemas()  # 完整工具 schema：模型据此知道上电态可直接站起/启策略/走
    # 低电量语音提醒：robotd busStatus 的 15 颗舵机电压 → 本地状态机 → 本地 WAV（不调云端 TTS）。
    # 后台任务慢拍采样（稳态 5 分钟一拍；读到候选后 30 秒一拍复查），命中阈值把事件投进队列，
    # 由空闲监听/会话循环在空档播。别改回 1 Hz 常读：每拍要 sync_read 15 颗舵机。
    battery = voice_battery.BatteryWatcher()
    # 队列在 main() 里（事件循环已在跑）创建：Python 3.9 的 asyncio.Queue 构造时绑当前 loop。
    reminders = None
    # 上行静音闸门：模型音频/本地短语播放期间静音麦（半双工防自激）。{'mute_until': 单调时间}
    play_gate = {'mute_until': 0.0}

    def pop_reminder():
        """取一条排队中的电量提醒（没有 → None）。"""
        if reminders is None or reminders.empty():
            return None
        return reminders.get_nowait()

    async def announce(phrase):
        """本地预录短语 WAV（固定反馈/电量提醒）；没资产时 announce_phrase 自己退回 chirp。"""
        return await announce_phrase(phrase, audio, robot, play_gate)

    async def battery_reader():
        """慢拍读 robot.busStatus 的 15 颗电压 → 低电量状态机；到阈值把提醒事件放进队列。

        稳态 5 分钟一拍（`voice_battery.POLL_S`）；这拍读到低于阈值的候选，就 30 秒一拍复查，
        连续 30 秒都低才确认播报（防起身/走路瞬间压降误报）。节奏由 `battery.next_wait_s()` 给。
        """
        err = [None]
        while True:
            wait = voice_battery.POLL_S
            try:
                if voice_battery.preset_is_bench():
                    battery.reset()  # Studio 电池型号选了「台架电源」：不算电量，不提醒
                else:
                    try:
                        bus = await robot.call('robot.busStatus', {})
                    except Exception as e:
                        bus = None
                        msg = '%s: %s' % (type(e).__name__, e)
                        if msg != err[0]:
                            err[0] = msg
                            print('[duck-voice] 电量读取失败:', msg, flush=True)
                    event = battery.tick(time.monotonic(), bus)
                    if event:
                        print('[duck-voice] 电量: %s %.1f%% %.2fV' % (
                            event['level'], event['pct'], event['volts']), flush=True)
                        reminders.put_nowait(event)
                    elif err[0] is not None and bus is not None:
                        err[0] = None
                wait = battery.next_wait_s()
            except Exception as e:
                print('[duck-voice] 电量循环异常: %s: %s' % (type(e).__name__, e), flush=True)
            await asyncio.sleep(wait)

    async def session_once(handoff=None):
        url = config['base_url'].rstrip('/') + ('&' if '?' in config['base_url'] else '?') + 'model=' + config['model']
        client = RealtimeClient(url, {'Authorization': 'Bearer ' + config.get('api_key', '')})
        phrases, audios = [], []
        vs = VoiceSession(client, executor, config, audios.append, phrases.append, tools=tools)
        # 上行麦克风：采集放线程（阻塞读），经队列喂 async pump，避免占死事件循环饿死 recv。
        # 唤醒交接（WakeHandoff）在**建会话之前**就开始收：触发唤醒时采集流没关，WSS 握手＋
        # session.update 的 1–3 秒里继续读同一条流，语音先攒进队列，session.updated 后连同触发前
        # 的预录一起补发。先关流再起新 arecord/降噪的话，触发唤醒的那句话就丢了（2026-12-22 事故）。
        queue = asyncio.Queue()
        feed = CaptureFeed(audio, queue, asyncio.get_running_loop(), handoff=handoff).start()
        stream = ReplyStream()
        try:
            await vs.setup()
        except BaseException:
            feed.stop()          # 建会话失败：把 arecord 停掉，别占着麦克风
            await client.close()
            raise
        print('[duck-voice] session updated', flush=True)
        last = time.monotonic()
        # 半双工回声抑制：播放模型音频/鸭叫期间静音上行，避免鸭子听到自己的喇叭声自激循环。
        # mute_until 放在 play_gate 里：本地短语（固定反馈/电量提醒）播之前也要设它。
        sound_until = 0.0
        model_audio = False  # 模型这轮正在播语音：电量提醒等它说完再插播，不叠在一起

        async def pump():
            n = 0; t = time.monotonic()
            paused = False
            while True:
                mono = await queue.get()
                now = time.monotonic()
                # 播放/叫声中＋收尾 grace、摄像头 manual 回合：丢弃麦克风帧，不上行
                if uplink_blocked(play_gate, sound_until, now, vs.capture_pause):
                    paused = True
                    continue
                if paused:
                    # 暂停刚结束：把暂停期间排队采到的旧帧丢掉，恢复后用最新一帧
                    while True:
                        try:
                            mono = queue.get_nowait()
                        except asyncio.QueueEmpty:
                            break
                    paused = False
                await client.send(audio_append(base64.b64encode(mono).decode()))
                n += len(mono)
                if time.monotonic() - t > 2:
                    print('[duck-voice] sent audio bytes:', n, flush=True); t = time.monotonic()

        pump_task = asyncio.create_task(pump())
        recv_task = asyncio.create_task(client.recv())

        async def drain_reminders():
            """会话空档播电量提醒（本地 WAV）；模型正说话/叫声还没完就先不插嘴，下一拍再看。"""
            while not model_audio and time.monotonic() >= sound_until:
                event = pop_reminder()
                if not event:
                    return
                print('[duck-voice] 电量提醒: %s %.1f%% %.2fV' % (
                    event['level'], event['pct'], event['volts']), flush=True)
                await announce(event['phrase'])

        try:
            while time.monotonic() - last < config.get('idle_close_s', 30):
                await drain_reminders()
                # 不能 wait_for 取消 ws.recv（会弄坏连接）：只用 wait 的超时来轮询提醒/空闲超时。
                done, _ = await asyncio.wait({recv_task}, timeout=0.25)
                if recv_task not in done:
                    continue
                ev = recv_task.result()
                recv_task = asyncio.create_task(client.recv())
                last = time.monotonic()
                if ev.get('type') != 'response.audio.delta':
                    print('[duck-voice] ev:', ev.get('type'), flush=True)
                if ev.get('type') == 'conversation.item.input_audio_transcription.completed':
                    print('[duck-voice] 用户说:', ev.get('transcript'), flush=True)
                if ev.get('type') == 'response.audio_transcript.done':
                    print('[duck-voice] 鸭子答:', ev.get('transcript'), flush=True)
                action = await vs.handle_event(ev)
                if ev.get('type') == 'response.function_call_arguments.done':
                    detail = '摄像头取帧中（后台）' if action.get('action') == 'camera_pending' else action.get('result')
                    print('[duck-voice] tool:', ev.get('name'), '->', detail, flush=True)
                if action.get('action') == 'play_audio':
                    model_audio = True
                    play_gate['mute_until'] = float('inf')  # 开始播放→静音上行，防回声自激
                    await stream.feed(base64.b64decode(ev.get('delta', '')))
                elif ev.get('type') == 'error':
                    await stream.abort()
                    model_audio = False
                    play_gate['mute_until'] = time.monotonic() + 0.3
                elif action.get('action') == 'silent_action':
                    # 叫一声/喊叫：只播一次，期间静音上行防回声自激；不触发模型语音。
                    try:
                        mute_s = float(action.get('mute_s') or 0.6)
                    except (TypeError, ValueError):
                        mute_s = 0.6
                    sound_until = max(sound_until, time.monotonic() + max(0.0, mute_s))
                elif action.get('action') == 'fixed_phrase':
                    # 固定短语播本地预录 WAV（已卸力/即将关机…）；没资产/读不出来由 announce 退回 chirp。
                    await announce(action.get('phrase'))
                if ev.get('type') == 'response.done':
                    if ev.get('response', {}).get('status') in ('cancelled', 'failed'):
                        await stream.abort()
                    else:
                        await stream.finish()
                    last = time.monotonic()
                    model_audio = False
                    play_gate['mute_until'] = last + 0.3  # 一轮回复结束，留 0.3s 尾音 grace 再恢复上行
                if session_ends_after(action):
                    # 视觉回复已播完（或摄像头回合出错）：关掉本次云端会话回本地 VAD。
                    # 下句重新开会话 → 上下文里没有旧图 → 模型必须重新调 duck_camera 取当前帧。
                    print('[duck-voice] 结束本次会话，回本地 VAD 等下一句', flush=True)
                    break
        except asyncio.TimeoutError:
            pass
        finally:
            recv_task.cancel()
            pump_task.cancel()
            camera_task = getattr(vs, 'camera_task', None)   # 后台取帧任务别带出会话
            if camera_task is not None:
                camera_task.cancel()
                try:
                    await camera_task
                except BaseException:   # 取消/连不上都无所谓：会话要关了
                    pass
            await stream.abort()
            feed.stop()  # 终止 arecord/降噪→采集线程退出，防跨会话泄漏独占麦克风
            await client.close()

    tof_err = [None]
    tof_err_at = [0.0]
    tof_first = [True]
    tof_stall_s = float(os.environ.get('DUCK_TOF_STALL_S', 3.0))

    async def tof_reader():
        # 每轮订阅自己计数：首帧 + 前 30 帧的实测帧率，用来一眼区分
        # 「数据流好着、判定一直是 clear」和「订阅被 tofd 遗忘、日志当然不动」。
        # 真机 2026-12-09 就在这一句上绕了一整轮（见 voice_tof 模块头的看门狗说明）。
        print('[duck-voice] ToF 订阅中: %s (静默 %.0fs 重订阅)' % (TOF_SOCK, tof_stall_s), flush=True)
        while True:
            n = 0
            t_open = time.monotonic()
            try:
                async for zones in tof_frames(blind_mm=reflex.blind_mm, stall_s=tof_stall_s):
                    tof_state['zones'] = zones
                    n += 1
                    if tof_first[0]:
                        tof_first[0] = False
                        print('[duck-voice] ToF 数据流已接入（首帧有效 %d/64 格）'
                              % sum(1 for v in zones if v), flush=True)
                    elif n == 30:
                        dt = time.monotonic() - t_open
                        print('[duck-voice] ToF 帧率 %.1f/s（%d 帧 / %.1fs）'
                              % (n / dt if dt > 0 else 0.0, n, dt), flush=True)
            except Exception as e:
                tof_state['zones'] = []  # 断开清帧，避免拿旧距离误判
                msg = '%s: %s' % (type(e).__name__, e)
                now = time.monotonic()
                # 同一错误也只报一次，但每 30 秒再露一次脸：一路哑巴才是真难查
                if msg != tof_err[0] or now - tof_err_at[0] > 30:
                    print('[duck-voice] ToF 读取失败，重订阅:', msg, flush=True)
                    tof_err[0], tof_err_at[0] = msg, now
                await asyncio.sleep(1)   # tofd 重连
                tof_first[0] = True      # 重订阅成功后重新报一次「已接入」，日志能闭环

    last_avoid = None
    avoid_err = [None]
    # 心跳：状态没跳变也要定期把「帧龄/票数/急停次数」打出来。
    # 真机 2026-12-09 吃过哑巴日志的亏——键 (action, reason, stale) 六分钟不变，
    # 看上去像卡死，实际上票箱在动、帧在来，只是没有任何一行日志能证明。
    hb_s = 5.0
    try:
        hb_s = max(0.0, float(os.environ.get('DUCK_AVOID_HEARTBEAT_S', hb_s)))
    except ValueError:
        pass
    hb_next = [0.0]

    async def posture_reader():
        """1s 一次读 robot.policies.sitting → posture_state['moving']。

        读失败保持上一次的值但过期置 None：宁可不启用大件判据（放行），
        也不要拿一份陈旧的「坐着」把行进中的避障永久关掉，或反过来锁死指令。
        """
        while True:
            try:
                pol = await robot.call('robot.policies', {})
                if isinstance(pol.get('sitting'), bool):
                    posture_state['moving'] = not pol['sitting']
                    posture_state['at'] = time.monotonic()
                else:
                    posture_state['moving'] = None
            except Exception as e:
                posture_state['moving'] = None
                if (time.monotonic() - posture_state.get('err_at', 0)) > 30:
                    posture_state['err_at'] = time.monotonic()
                    print('[duck-voice] 避障-姿态读取失败: %s: %s（大件判据暂不启用）'
                          % (type(e).__name__, e), flush=True)
            await asyncio.sleep(1.0)

    async def avoidance_loop():
        nonlocal last_avoid
        while True:
            try:
                decision = await supervisor.tick()
                key = (decision.get('action'), decision.get('reason'),
                       bool(decision.get('stale')))
                now = time.monotonic()
                if key != last_avoid:
                    print('[duck-voice] 避障:', decision.get('action'),
                          decision.get('reason') or '-', supervisor.last_debug or '', flush=True)
                    last_avoid = key
                    hb_next[0] = now + hb_s
                elif hb_s and now >= hb_next[0]:
                    print('[duck-voice] ' + avoidance_heartbeat_line(supervisor, decision),
                          flush=True)
                    hb_next[0] = now + hb_s
            except Exception as e:
                msg = '%s: %s' % (type(e).__name__, e)
                if msg != avoid_err[0]:   # 静默吞异常曾让避障循环哑掉一整轮而日志毫无痕迹
                    print('[duck-voice] 避障循环异常:', msg, flush=True)
                    avoid_err[0] = msg
            await asyncio.sleep(0.1)

    async def main():
        nonlocal reminders
        reminders = asyncio.Queue()
        # 必须持有任务引用：事件循环对 task 只有弱引用，长期 await 在 future 上的
        # 后台任务会被 GC 中途回收（2026-12-09 真机 tof_reader 就在第一次会话启动时
        # 被销毁，避障从此停在「断流→放行」僵尸态，手挡也不会停）。
        bg = [asyncio.create_task(tof_reader()),        # 避障 ToF 订阅
              asyncio.create_task(posture_reader()),    # 避障姿态（地面梯度判据用）
              asyncio.create_task(avoidance_loop()),    # 避障监督反射
              asyncio.create_task(battery_reader())]    # 低电量语音提醒（稳态 5 分钟一拍）
        assert len(bg) == 4  # 列表本身就是为了持有强引用，main 不死任务就不死
        while True:
            event = pop_reminder()   # 空闲先播排队中的电量提醒；播完再听唤醒，免得喇叭声被听成人声
            if event:
                print('[duck-voice] 电量提醒: %s %.1f%% %.2fV' % (
                    event['level'], event['pct'], event['volts']), flush=True)
                await announce(event['phrase'])
                continue
            handoff = None
            if wake:
                print('[duck-voice] 等待人声/唤醒 (gate=%s)…' % gate_mode, flush=True)
                # 唤醒监听放线程（不阻塞事件循环，避障/ToF 后台任务照跑），**同一条采集流一直听**。
                # 不能每秒重开 arecord/gst 管线：重开会把 VAD 噪声基线重置到管线启动首块的响瞬态
                # （真机实测 RMS 400–1000 → 阈值 1000–2000，正常说话 RMS ~400 永远过不了，语音
                # 从此不响应，2026-12-23 事故）。电量提醒靠 should_stop 每块（≈128 ms）轮询提醒队列，
                # 排队就收流去播，播完再来新流重新听（新流头 ~1 s 的瞬态静默可接受）。
                # 听到 → 拿 WakeHandoff（流没关＋触发前预录）交给会话；没听到（被提醒打断）→ 重来。
                handoff = await asyncio.to_thread(
                    wake.wait_for_speech, audio, 0, lambda: not reminders.empty())
                if handoff is None:
                    continue
            print('[duck-voice] 唤醒， opening session', flush=True)
            try:
                await session_once(handoff)
            except Exception as e:
                print('[duck-voice] session error:', e, flush=True)
                await asyncio.sleep(2)
            finally:
                if handoff is not None:
                    handoff.close()   # 会话结束/失败：关流兜底，别泄漏 arecord
    asyncio.run(main())


if __name__ == '__main__':
    run_daemon(sys.argv[1] if len(sys.argv) > 1 else '/var/lib/microduck-studio/voice-realtime.json')
