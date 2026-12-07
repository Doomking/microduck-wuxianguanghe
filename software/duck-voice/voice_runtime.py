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
from voice_tools import ToolExecutor

CAPTURE_DEV = os.environ.get('ECHO_CAPTURE', 'plughw:CARD=aic3104,DEV=0')
PLAYBACK_DEV = os.environ.get('ECHO_PLAYBACK', 'plughw:CARD=aic3104,DEV=0')
IN_RATE = 16000
OUT_RATE = 24000
ROBOT_SOCK = os.environ.get('ROBOT_SOCKET', '/run/robotd.sock')


class AlsaIO:
    """采集：arecord 立体声 16k，取右声道(index1)→单声道 PCM16。播放：单声道→立体声 24k。"""
    def capture_stream(self):
        proc = subprocess.Popen(['arecord', '-q', '-D', CAPTURE_DEV, '-t', 'raw',
                                 '-f', 'S16_LE', '-c', '2', '-r', str(IN_RATE)],
                                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        try:
            while True:
                block = proc.stdout.read(4096)  # 立体声帧
                if not block:
                    break
                # 取右声道：每 4 字节帧取后 2 字节
                mono = b''.join(block[i + 2:i + 4] for i in range(0, len(block) - 3, 4))
                yield mono
        finally:
            proc.terminate()
            try:
                proc.wait(timeout=3)
            except Exception:
                proc.kill()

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


class RobotClient:
    """robotd Unix socket JSON-RPC（每次新开连接，类比 duck-echo）。"""
    def __init__(self, sock=ROBOT_SOCK):
        self.sock = sock

    def call(self, method, params=None):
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


class WakeGate:
    """本地 Vosk 唤醒词 spotting：听到唤醒词返回 True。复用 asr-deps＋模型。"""
    def __init__(self, word, sensitivity=0.6):
        self.word = word
        self.sensitivity = sensitivity
        sys.path.insert(0, '/opt/microduck/resources/asr-deps')
        from vosk import Model, KaldiRecognizer
        self.rec = KaldiRecognizer(Model('/opt/microduck/resources/models/vosk-model-small-cn-0.22'), IN_RATE)

    def listens_for_wake(self, audio: AlsaIO, timeout=60):
        deadline = time.monotonic() + timeout
        gen = audio.capture_stream()
        try:
            for mono in gen:
                if time.monotonic() > deadline:
                    return False
                if self.rec.AcceptWaveform(mono):
                    text = json.loads(self.rec.Result()).get('text', '')
                    if self.word in text.replace(' ', ''):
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
    audio = AlsaIO()
    robot = RobotClient()
    executor = ToolExecutor(robot)
    wake = WakeGate(config.get('wake_word', '鸭鸭'), config.get('wake_sensitivity', 0.6)) if config.get('wake_enabled', True) else None
    tools = [{'type': 'function', 'name': n, 'description': n, 'parameters': {'type': 'object', 'properties': {}}}
             for n in ('duck_move', 'duck_stand', 'duck_sit', 'duck_stop', 'duck_sound')]

    async def session_once():
        url = config['base_url'].rstrip('/') + ('&' if '?' in config['base_url'] else '?') + 'model=' + config['model']
        client = RealtimeClient(url, {'Authorization': 'Bearer ' + config.get('api_key', '')})
        phrases, audios = [], []
        vs = VoiceSession(client, executor, config, audios.append, phrases.append, tools=tools)
        await vs.setup()
        last = time.monotonic()
        # 上行麦克风
        async def pump():
            for mono in audio.capture_stream():
                await client.send(audio_append(base64.b64encode(mono).decode()))
        pump_task = asyncio.create_task(pump())
        try:
            while time.monotonic() - last < config.get('idle_close_s', 30):
                ev = await asyncio.wait_for(client.recv(), timeout=config.get('idle_close_s', 30))
                last = time.monotonic()
                action = await vs.handle_event(ev)
                if action.get('action') == 'play_audio':
                    audio.play(base64.b64decode(ev.get('delta', '')))
                elif action.get('action') == 'fixed_phrase':
                    robot.call('robot.sound', {'tag': 'chirp'})  # 固定短语暂用 chirp 占位（WAV 资产待补）
        except asyncio.TimeoutError:
            pass
        finally:
            pump_task.cancel()
            await client.close()

    async def main():
        while True:
            if wake:
                print('[duck-voice] 等待唤醒词:', config.get('wake_word'), flush=True)
                if not wake.listens_for_wake(audio):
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
