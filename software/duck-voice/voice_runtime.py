"""duck-voice 真实运行时：ALSA 音频＋robotd JSON-RPC＋Vosk 唤醒＋千问 Realtime WSS 会话循环。

集成点落地（真机）：采集 aic3104 右声道 16k→上行；模型音频 24k→播放；工具经 robotd 执行；
本地唤醒词门控云会话；空闲超时关会话回唤醒。设计见 docs/端到端语音方案.md。
"""
import base64
import json
import os
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
# websockets/vosk 在 asr-deps（与 duck-echo 共用），需显式加路径。
sys.path.insert(0, os.environ.get('ASR_DEPS', '/opt/microduck/resources/asr-deps'))
from duck_voice import load_config, session_update, audio_append, tool_result_item, route_response, pad_active
from voice_tools import ToolExecutor, tool_schemas
from voice_denoise import denoise_command, denoise_available
from voice_camera import capture_frame
from voice_avoid import AvoidanceSupervisor
from voice_tof import tof_frames
from voice_gate import VoiceActivityGate

CAPTURE_DEV = os.environ.get('ECHO_CAPTURE', 'plughw:CARD=aic3104,DEV=0')
PLAYBACK_DEV = os.environ.get('ECHO_PLAYBACK', 'plughw:CARD=aic3104,DEV=0')
IN_RATE = 16000
OUT_RATE = 24000
ROBOT_SOCK = os.environ.get('ROBOT_SOCKET', '/run/robotd.sock')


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
        # 单声道→立体声（每样本重复到 L/R）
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


def set_playback_volume(dac=90, hp=4):
    """启动时把喇叭输出音量设到舒适电平（持久化，防被 duck-echo 等改掉）。

    真机教训：HP 末级 'HP Playback Volume' 曾被设 0、DAC 音量过高导致过响。
    'HP DAC Playback Volume' min=-59dB/step0.5（90≈-14dB）；'HP Playback Volume' min=0dB/step1（4=+4dB），
    合计约 -10dB，语音清晰且不刺耳。HPCOM 同步设置保证单声道喇叭一致。
    """
    for name, val in [('HP DAC Playback Volume', dac), ('HPCOM DAC Playback Volume', dac),
                      ('HP Playback Volume', hp), ('HPCOM Playback Volume', hp)]:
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

    def listens_for_speech(self, audio, timeout=60):
        # 与 VoiceActivityGate 同名统一；唤醒词在语义上是「特定人声」。
        return self.listens_for_wake(audio, timeout)

    def listens_for_wake(self, audio: AlsaIO, timeout=60):
        deadline = time.monotonic() + timeout
        gen = audio.capture_stream()
        try:
            for mono in gen:
                if time.monotonic() > deadline:
                    return False
                # 端点结果与_partial 都查，唤醒词一出现即触发（不必等说完）。
                if self.rec.AcceptWaveform(mono):
                    text = json.loads(self.rec.Result()).get('text', '')
                else:
                    text = json.loads(self.rec.PartialResult()).get('partial', '')
                if wake_match(text, self.word):
                    return True
            return False
        finally:
            gen.close()  # 触发生成器 finally，终止 arecord，避免泄漏占麦


def run_daemon(config_path):
    config = load_config(config_path)
    if not config:
        raise SystemExit('未选择端到端语音连接（先在 Studio 设置里保存并设为当前）')
    import asyncio
    import websockets
    from voice_client import RealtimeClient, VoiceSession
    set_capture_gain(int(os.environ.get('DUCK_VOICE_CAPTURE_GAIN', '60')))  # 启用 ADC HPF 去直流＋合适增益，保证 VAD 可识别
    set_playback_volume(int(os.environ.get('DUCK_VOICE_PLAY_DAC', '90')), int(os.environ.get('DUCK_VOICE_PLAY_HP', '4')))  # 舒适输出音量
    # 降噪：风扇/环境噪声会淹没原始麦克风致云端 VAD 失效；对齐 duck-echo 加 webrtcdsp。
    # 配置 denoise=off 或系统无 webrtcdsp 时回退原始采集。
    denoise_level = config.get('denoise', 'high')
    denoise = denoise_command(channel=1, rate=IN_RATE, level=denoise_level) \
        if denoise_level in ('low', 'moderate', 'high', 'very-high') and denoise_available() else None
    print('[duck-voice] 降噪:', denoise_level if denoise else 'off(原始)', flush=True)
    audio = AlsaIO(denoise=denoise)
    robot = RobotClient()
    # 避障监督：后台订阅 ToF，障碍/落差主动 robot.stop＋否决新运动命令（纯本地、断网可用）。
    tof_state = {'zones': []}
    supervisor = AvoidanceSupervisor(robot, lambda: (tof_state['zones'], None))
    executor = ToolExecutor(robot, camera=capture_frame, avoidance=lambda: supervisor.last_decision)
    gate_mode = config.get('gate', 'vad')  # none=云端常听; vad=人声门控(省额度); wake=本地唤醒词
    wake = None
    if gate_mode == 'wake' and config.get('wake_enabled', True):
        wake = WakeGate(config.get('wake_word', '鸭鸭'), config.get('wake_sensitivity', 0.6))
    elif gate_mode == 'vad':
        wake = VoiceActivityGate()  # 只判有人声，不识别内容
    tools = tool_schemas()  # 完整工具 schema：模型据此知道上电态可直接站起/启策略/走

    async def session_once():
        url = config['base_url'].rstrip('/') + ('&' if '?' in config['base_url'] else '?') + 'model=' + config['model']
        client = RealtimeClient(url, {'Authorization': 'Bearer ' + config.get('api_key', '')})
        phrases, audios = [], []
        vs = VoiceSession(client, executor, config, audios.append, phrases.append, tools=tools)
        await vs.setup()
        print('[duck-voice] session updated', flush=True)
        last = time.monotonic()
        # 上行麦克风：采集放线程（阻塞读），经队列喂 async pump，避免占死事件循环饿死 recv。
        queue = asyncio.Queue()
        loop = asyncio.get_running_loop()
        capture_stop = threading.Event()
        def capture_thread():
            for mono in audio.capture_stream():
                if capture_stop.is_set():
                    break
                loop.call_soon_threadsafe(queue.put_nowait, mono)
        cap_thread = threading.Thread(target=capture_thread, daemon=True)
        cap_thread.start()
        # 半双工回声抑制：播放模型音频期间静音上行，避免鸭子听到自己的喇叭声自激循环。
        mute_until = 0.0
        async def pump():
            n = 0; t = time.monotonic()
            while True:
                mono = await queue.get()
                if time.monotonic() < mute_until:  # 播放中/收尾 grace：丢弃麦克风帧，不上行
                    continue
                await client.send(audio_append(base64.b64encode(mono).decode()))
                n += len(mono)
                if time.monotonic() - t > 2:
                    print('[duck-voice] sent audio bytes:', n, flush=True); t = time.monotonic()
        pump_task = asyncio.create_task(pump())
        try:
            while time.monotonic() - last < config.get('idle_close_s', 30):
                ev = await asyncio.wait_for(client.recv(), timeout=config.get('idle_close_s', 30))
                last = time.monotonic()
                if ev.get('type') != 'response.audio.delta':
                    print('[duck-voice] ev:', ev.get('type'), flush=True)
                if ev.get('type') == 'conversation.item.input_audio_transcription.completed':
                    print('[duck-voice] 用户说:', ev.get('transcript'), flush=True)
                if ev.get('type') == 'response.audio_transcript.done':
                    print('[duck-voice] 鸭子答:', ev.get('transcript'), flush=True)
                action = await vs.handle_event(ev)
                if ev.get('type') == 'response.function_call_arguments.done':
                    print('[duck-voice] tool:', ev.get('name'), '->', action.get('result'), flush=True)
                if action.get('action') == 'play_audio':
                    mute_until = float('inf')  # 开始播放→静音上行，防回声自激
                    # 播放下放线程，避免阻塞事件循环饿死 recv/pump（仍按序串行播放）。
                    await asyncio.to_thread(audio.play, base64.b64decode(ev.get('delta', '')))
                elif action.get('action') == 'fixed_phrase':
                    mute_until = time.monotonic() + 0.5
                    await robot.call('robot.sound', {'tag': 'chirp'})  # 固定短语暂用 chirp 占位（WAV 资产待补）
                if ev.get('type') == 'response.done':
                    mute_until = time.monotonic() + 0.3  # 一轮回复结束，留 0.3s 尾音 grace 再恢复上行
        except asyncio.TimeoutError:
            pass
        finally:
            pump_task.cancel()
            capture_stop.set()
            audio.stop_capture()  # 终止 arecord/降噪→采集线程退出，防跨会话泄漏独占麦克风
            cap_thread.join(timeout=4)
            await client.close()

    async def tof_reader():
        while True:
            try:
                async for zones in tof_frames():
                    tof_state['zones'] = zones
            except Exception:
                tof_state['zones'] = []  # 断开清帧，避免拿旧距离误判
                await asyncio.sleep(1)   # tofd 重连

    last_avoid = None
    async def avoidance_loop():
        nonlocal last_avoid
        while True:
            try:
                decision = await supervisor.tick()
                key = (decision.get('action'), decision.get('reason'))
                if key != last_avoid:
                    print('[duck-voice] 避障:', decision.get('action'), decision.get('reason'), flush=True)
                    last_avoid = key
            except Exception:
                pass
            await asyncio.sleep(0.1)

    async def main():
        asyncio.create_task(tof_reader())      # 避障 ToF 订阅
        asyncio.create_task(avoidance_loop())  # 避障监督反射
        while True:
            if wake:
                print('[duck-voice] 等待人声/唤醒 (gate=%s)…' % gate_mode, flush=True)
                # 唤醒监听放线程，避免阻塞事件循环（避障/ToF 后台任务仍需运行）。
                if not await asyncio.to_thread(wake.listens_for_speech, audio):
                    continue
            print('[duck-voice] 唤醒， opening session', flush=True)
            try:
                await session_once()
            except Exception as e:
                print('[duck-voice] session error:', e, flush=True)
                await asyncio.sleep(2)
    asyncio.run(main())


if __name__ == '__main__':
    run_daemon(sys.argv[1] if len(sys.argv) > 1 else '/var/lib/microduck-studio/voice-realtime.json')
