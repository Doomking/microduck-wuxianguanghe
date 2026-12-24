"""voice_runtime 真机组件单测：PGA 增益设置（防削顶）＋RobotClient 异步 RPC 接口。

不依赖真声卡/robotd：subprocess 与 socket 均打桩。半双工回声抑制在 session_once 内，
由真机集成验证（仿真台架见 test_voice_session）。
"""
import array
import asyncio
import math
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

import json
import voice_runtime as vr


class CaptureGainTests(unittest.TestCase):
    def test_enables_hpf_and_sets_gain(self):
        # 核心：启用 ADC HPF 去直流（根因修复）＋默认增益 60。两次 amixer 调用。
        with mock.patch.object(vr.subprocess, 'run') as run:
            vr.set_capture_gain()
            calls = [c[0][0] for c in run.call_args_list]
            hpf = next(a for a in calls if 'name=ADC HPF Cut-off' in a)
            self.assertEqual(hpf[-1], '1,1')  # 0.0045xFs，滤直流
            gain = next(a for a in calls if 'name=PGA Capture Volume' in a)
            self.assertEqual(gain[-1], '60,60')

    def test_custom_gain_value(self):
        with mock.patch.object(vr.subprocess, 'run') as run:
            vr.set_capture_gain(6)
            self.assertEqual(run.call_args[0][0][-1], '6,6')

    def test_swallows_missing_soundcard(self):
        # 无声卡/控件时不抛异常（不致命）。
        with mock.patch.object(vr.subprocess, 'run', side_effect=OSError('no card')):
            vr.set_capture_gain()  # 不应抛出


class PlaybackVolumeTests(unittest.TestCase):
    def test_sets_speaker_path_controls(self):
        # 喇叭挂在 codec 的 Line 输出：兜底只设 PCM(127)＋Line DAC＋Line 末级，不碰 HP/HPCOM。
        with mock.patch.object(vr.subprocess, 'run') as run:
            vr.set_playback_volume(line_dac=100, line_gain=5)
            self.assertEqual(run.call_count, 3)
            names = [c[0][0][4] for c in run.call_args_list]
            self.assertEqual(names, ['name=PCM Playback Volume', 'name=Line DAC Playback Volume',
                                     'name=Line Playback Volume'])
            self.assertFalse(any('HP' in name for name in names))
            self.assertEqual(run.call_args_list[0][0][0][-1], '127,127')
            self.assertEqual(run.call_args_list[1][0][0][-1], '100,100')
            self.assertEqual(run.call_args_list[2][0][0][-1], '5,5')

    def test_default_is_hardware_max(self):
        with mock.patch.object(vr.subprocess, 'run') as run:
            vr.set_playback_volume()
            values = [c[0][0][-1] for c in run.call_args_list]
            self.assertEqual(values, ['127,127', '118,118', '9,9'])

    def test_swallows_missing_control(self):
        with mock.patch.object(vr.subprocess, 'run', side_effect=OSError('no ctl')):
            vr.set_playback_volume()  # 不应抛出


class PlaybackGainTests(unittest.TestCase):
    @staticmethod
    def pcm(samples):
        return array.array('h', samples).tobytes()

    @staticmethod
    def samples(pcm):
        out = array.array('h')
        out.frombytes(pcm)
        return list(out)

    def test_quiet_chunk_gets_the_gain(self):
        out = vr.boost_pcm(self.pcm([1000, -1000, 500]), gain_db=20 * 0.30103, eq=False)  # ×2
        self.assertEqual(self.samples(out), [2000, -2000, 1000])

    def test_loud_chunk_is_soft_limited_never_clipped(self):
        out = self.samples(vr.boost_pcm(self.pcm([32000, -32000]), gain_db=6.0, eq=False))
        self.assertTrue(all(abs(x) <= vr.PLAY_CEILING for x in out))
        self.assertTrue(all(abs(x) > 30000 for x in out))  # 压到上限附近，不是整块缩小
        self.assertEqual(out[0], -out[1])

    def test_zero_gain_bypasses_all_processing(self):
        pcm = self.pcm([1000, -1000, 32000, -32000, 500])
        self.assertEqual(vr.boost_pcm(pcm, gain_db=0), pcm)

    def test_silence_stays_silent(self):
        self.assertEqual(vr.boost_pcm(self.pcm([0, 0, 0, 0]), gain_db=10.0),
                         self.pcm([0, 0, 0, 0]))

    def test_presence_eq_lifts_speech_band(self):
        # 1.6kHz 是 Qwen Tina 语音最缺、小喇叭又最容易听清的频段；EQ 后应明显高于纯增益。
        sine = self.pcm([round(1000 * math.sin(2 * math.pi * 1600 * i / vr.OUT_RATE))
                         for i in range(450)])
        plain = self.samples(vr.boost_pcm(sine, gain_db=6.0, eq=False))
        shaped = self.samples(vr.boost_pcm(sine, gain_db=6.0, eq=True))
        rms = lambda xs: math.sqrt(sum(x * x for x in xs) / len(xs))
        self.assertGreater(rms(shaped), rms(plain) * 1.3)

    def test_streaming_dsp_keeps_filter_state_across_chunks(self):
        # 真机 reply 按网络 chunk 喂入；同一 DSP 分块处理必须与整段处理逐样本一致。
        samples = [round(6000 * math.sin(2 * math.pi * 440 * i / vr.OUT_RATE)
                         + 2500 * math.sin(2 * math.pi * 2800 * i / vr.OUT_RATE))
                   for i in range(1200)]
        pcm = self.pcm(samples)
        whole = vr.PlaybackDsp(gain_db=10.0).process(pcm)
        stream = vr.PlaybackDsp(gain_db=10.0)
        chunks = []
        for i in range(0, len(pcm), 158):  # 故意用非整周期/非对齐块
            chunks.append(stream.process(pcm[i:i + 158]))
        self.assertEqual(b''.join(chunks), whole)

    def test_default_gain_is_modest_and_switchable_by_env(self):
        with mock.patch.dict(vr.os.environ, {}, clear=True):
            self.assertEqual(vr._play_gain_db(), vr.DEFAULT_PLAY_GAIN_DB)
        self.assertEqual(vr.DEFAULT_PLAY_GAIN_DB, 10.0)
        with mock.patch.dict(vr.os.environ, {'DUCK_VOICE_PLAY_GAIN_DB': '0'}):
            self.assertEqual(vr._play_gain_db(), 0.0)
        with mock.patch.dict(vr.os.environ, {'DUCK_VOICE_PLAY_GAIN_DB': '99'}):
            self.assertEqual(vr._play_gain_db(), 12.0)
        with mock.patch.dict(vr.os.environ, {'DUCK_VOICE_PLAY_GAIN_DB': 'nan'}):
            self.assertEqual(vr._play_gain_db(), vr.DEFAULT_PLAY_GAIN_DB)


class RobotClientAsyncTests(unittest.TestCase):
    def test_call_is_async_and_returns_result(self):
        # ToolExecutor 约定 robot.call 为 async；验证返回 result 字段且可 await。
        client = vr.RobotClient(sock='/nonexistent.sock')
        with mock.patch.object(client, '_call_sync', return_value={'ok': True}) as m:
            result = asyncio.run(client.call('robot.busStatus', {}))
            self.assertEqual(result, {'ok': True})
            m.assert_called_once_with('robot.busStatus', {})

    def test_notify_is_async_and_does_not_wait_for_reply(self):
        client = vr.RobotClient(sock='/nonexistent.sock')
        with mock.patch.object(client, '_notify_sync') as m:
            asyncio.run(client.notify('robot.mouth', {'open': 0.5}))
            m.assert_called_once_with('robot.mouth', {'open': 0.5})

    def test_notify_line_is_json_rpc_notification_without_id_or_recv(self):
        sent = []

        class FakeSock:
            def __enter__(self):
                return self
            def __exit__(self, *a):
                return False
            def settimeout(self, timeout):
                self.timeout = timeout
            def connect(self, path):
                self.path = path
            def sendall(self, data):
                sent.append(data)
            def recv(self, *a):
                raise AssertionError('通知不应等回包')

        client = vr.RobotClient(sock='/run/robotd.sock')
        with mock.patch.object(vr.socket, 'socket', return_value=FakeSock()):
            client._notify_sync('robot.mouth', {'open': 0.5})
        self.assertEqual(len(sent), 1)
        self.assertTrue(sent[0].endswith(b'\n'))
        self.assertEqual(json.loads(sent[0].decode()),
                         {'jsonrpc': '2.0', 'method': 'robot.mouth', 'params': {'open': 0.5}})


class FakeRec:
    """假 Vosk 识别器：按脚本返回 (是否端点, 文本)。"""
    def __init__(self, results):
        self.results = list(results); self.i = 0; self.endpoint = False; self.text = ''
    def AcceptWaveform(self, mono):
        if self.i < len(self.results):
            self.endpoint, self.text = self.results[self.i]; self.i += 1
        else:
            self.endpoint, self.text = False, ''
        return self.endpoint
    def Result(self):
        return json.dumps({'text': self.text if self.endpoint else ''})
    def PartialResult(self):
        return json.dumps({'partial': self.text if not self.endpoint else ''})


class FakeAudio:
    def __init__(self, chunks):
        self.chunks = chunks; self.closed = False
    def capture_stream(self):
        try:
            for c in self.chunks:
                yield c
        finally:
            self.closed = True


class WakeTests(unittest.TestCase):
    def test_wake_match(self):
        self.assertTrue(vr.wake_match('鸭 鸭', '鸭鸭'))
        self.assertTrue(vr.wake_match('你好鸭鸭', '鸭鸭'))
        self.assertFalse(vr.wake_match('你好', '鸭鸭'))
        self.assertFalse(vr.wake_match('', '鸭鸭'))
        self.assertFalse(vr.wake_match('鸭鸭', ''))

    def test_wake_grammar_limits_vocab(self):
        g = json.loads(vr.wake_grammar('鸭鸭'))
        self.assertEqual(g, ['鸭鸭', '[unk]'])

    def test_wake_detected_partial_and_releases_mic(self):
        audio = FakeAudio([b'x', b'y'])
        gate = vr.WakeGate('鸭鸭', rec=FakeRec([(False, '鸭鸭')]))
        self.assertTrue(gate.listens_for_wake(audio))
        self.assertTrue(audio.closed)  # 释放麦克风

    def test_wake_detected_endpoint(self):
        audio = FakeAudio([b'x'])
        gate = vr.WakeGate('鸭鸭', rec=FakeRec([(True, '鸭鸭')]))
        self.assertTrue(gate.listens_for_wake(audio))

    def test_wake_timeout_returns_false(self):
        audio = FakeAudio([b'x'] * 100)
        gate = vr.WakeGate('鸭鸭', rec=FakeRec([(False, '别的')]))
        self.assertFalse(gate.listens_for_wake(audio, timeout=0))
        self.assertTrue(audio.closed)


class AvoidanceParamsTests(unittest.TestCase):
    """避障参数：环境变量 > 配置 avoidance 段 > 默认，真机调参不用改 Studio。"""
    def setUp(self):
        self.env = mock.patch.dict(vr.os.environ, {}, clear=True)
        self.env.start()
        self.addCleanup(self.env.stop)

    def test_defaults(self):
        rk, sk = vr.avoidance_params({})
        self.assertEqual(rk['layout']['front'], [27, 28, 35, 36])
        self.assertEqual(len(rk['layout']['ring']), 12)
        self.assertEqual((rk['near_mm'], rk['contrast_mm'], rk['blind_mm']), (350.0, 100.0, 100.0))
        self.assertEqual(rk['agree_mm'], vr.CENTER_AGREE_MM)   # 第2小±此值才算「两格同意」
        self.assertEqual(sk, {'confirm': 3, 'stale_s': 2.0, 'enabled': True})

    def test_reflex_accepts_params(self):
        rk, sk = vr.avoidance_params({'avoidance': {'near_mm': 420, 'contrast_mm': 60,
                                                    'blind_mm': 80, 'front_zones': '26,27,34,35',
                                                    'confirm_frames': 2, 'stale_s': 1.5,
                                                    'enable': False}})
        r = vr.AvoidanceReflex(**rk)
        sup = vr.AvoidanceSupervisor(None, lambda: ([], None), reflex=r, **sk)
        self.assertEqual((r.near_mm, r.contrast_mm, r.blind_mm), (420.0, 60.0, 80.0))
        self.assertEqual(r.layout['front'], [26, 27, 34, 35])
        self.assertEqual((sup.confirm, sup.stale_s, sup.enabled), (2, 1.5, False))

    def test_env_overrides_config(self):
        with mock.patch.dict(vr.os.environ, {'DUCK_AVOID_NEAR': '250', 'DUCK_AVOID_ENABLE': '0',
                                             'DUCK_AVOID_FRONT': '18,19,26,27'}):
            rk, sk = vr.avoidance_params({'avoidance': {'near_mm': 999, 'enable': True,
                                                        'front_zones': [27, 28, 35, 36]}})
        self.assertEqual(rk['near_mm'], 250.0)
        self.assertFalse(sk['enabled'])
        self.assertEqual(rk['layout']['front'], [18, 19, 26, 27])

    def test_bad_zone_list_falls_back(self):
        rk, _ = vr.avoidance_params({'avoidance': {'front_zones': [27, 99]}})   # 越界整表作废
        self.assertEqual(rk['layout']['front'], [27, 28, 35, 36])
        rk, _ = vr.avoidance_params({'avoidance': {'front_zones': '27, 28, 35, 36'}})
        self.assertEqual(rk['layout']['front'], [27, 28, 35, 36])
        with mock.patch.dict(vr.os.environ, {'DUCK_AVOID_NEAR': 'abc'}):        # 坏数不炸，回配置/默认
            rk, _ = vr.avoidance_params({'avoidance': {'near_mm': 500}})
        self.assertEqual(rk['near_mm'], 500.0)

    def test_agree_mm_tunable(self):
        """单格毛刺阈值必须能从配置/环境变量调，真机换环境不用改代码。"""
        rk, _ = vr.avoidance_params({'avoidance': {'agree_mm': 90}})
        self.assertEqual(vr.AvoidanceReflex(**rk).agree_mm, 90.0)
        with mock.patch.dict(vr.os.environ, {'DUCK_AVOID_AGREE': '200'}):
            rk, _ = vr.avoidance_params({'avoidance': {'agree_mm': 90}})
        self.assertEqual(rk['agree_mm'], 200.0)

    def test_missing_avoidance_section(self):
        self.assertEqual(vr.avoidance_params(None)[1]['enabled'], True)
        self.assertEqual(vr.avoidance_params({})[0]['contrast_mm'], 100.0)


class AvoidanceHeartbeatLogTests(unittest.TestCase):
    """心跳行必须自带「数据流到底接上没有」的证据（真机哑巴日志的回归防线）。"""

    class Sup:
        stops = 1
        ticks = 200
        last_debug = '中心415mm(区36 第5行第5列 [394, 415, 427, 464] 一致4格) 邻域中位408mm'

    def test_line_has_age_votes_counts(self):
        d = {'action': 'clear', 'frame_age_ms': 63, 'votes': (0, 5), 'stale': False}
        line = vr.avoidance_heartbeat_line(self.Sup(), d)
        for frag in ('避障心跳', 'clear', '帧龄63ms', '票0/5', '急停1次', 'tick200', '中心415mm'):
            self.assertIn(frag, line)

    def test_stale_shows_unknown_age(self):
        """一帧没到时打「帧龄未知」，别打 0ms 让人以为数据是新的。"""
        line = vr.avoidance_heartbeat_line(self.Sup(), {'action': 'clear', 'stale': True})
        self.assertIn('帧龄未知', line)
        self.assertIn('票-', line)

    @staticmethod
    def frame():
        z = [0] * 64
        for i in (27, 28, 35, 36):
            z[i] = 900
        for i in (18, 19, 20, 21, 26, 29, 34, 37, 42, 43, 44, 45):
            z[i] = 1000
        return z

    def test_tick_count_grows_while_state_quiet(self):
        """状态不跳变时 tick/票数仍在涨——这正是靠心跳才能看出来的差别。"""
        state = {'zones': []}
        sup = vr.AvoidanceSupervisor(None, lambda: (state['zones'], None),
                                     clock=lambda: 0.0, confirm=3)
        lines = []
        for _ in range(3):
            state['zones'] = self.frame()
            d = asyncio.run(sup.tick())
            lines.append(vr.avoidance_heartbeat_line(sup, d))
        self.assertEqual(sup.ticks, 3)
        self.assertIn('票0/3', lines[-1])
        self.assertEqual(len({ln.split('tick')[1] for ln in lines}), 3)   # 每行 tick 数不同



class FakePlayAudio:
    """假声卡：只记录 play 调用；raise_on_play 可模拟声卡忙。"""
    def __init__(self, raise_on_play=False):
        self.played = []
        self.raise_on_play = raise_on_play

    def play(self, frames, rate):
        if self.raise_on_play:
            raise OSError('声卡忙')
        self.played.append((len(frames), rate))


class FakeSoundRobot:
    """只关心 robot.sound 的假 robot。"""
    def __init__(self, fail=False):
        self.calls = []
        self.fail = fail

    async def call(self, method, params=None):
        self.calls.append((method, params or {}))
        if self.fail:
            raise RuntimeError('robotd 不通')
        return {'accepted': True}

    def methods(self):
        return [m for m, _ in self.calls]


class PhraseWavTests(unittest.TestCase):
    def test_known_phrases_map_to_bundled_files(self):
        import voice_battery as vb
        for phrase, name in (('已卸力', 'phrase_relaxed.wav'), ('即将关机', 'phrase_shutdown.wav'),
                             (vb.PHRASE_LOW, 'battery_low_15.wav'),
                             (vb.PHRASE_CRITICAL, 'battery_critical_10.wav')):
            path = vr.phrase_wav_path(phrase)
            self.assertEqual(path.name, name)
            self.assertEqual(path.parent, vr.HERE)
            self.assertTrue(path.exists(), path)   # 随包资产必须在

    def test_unknown_phrase_has_no_file(self):
        self.assertIsNone(vr.phrase_wav_path('前进了'))
        self.assertIsNone(vr.phrase_wav_path(None))

    def test_base_override(self):
        self.assertEqual(vr.phrase_wav_path('已卸力', base='/tmp').parent, Path('/tmp'))

    def test_real_assets_are_playable_mono_pcm16_16k(self):
        import voice_battery as vb
        for phrase in ('已卸力', '即将关机', vb.PHRASE_LOW, vb.PHRASE_CRITICAL):
            loaded = vr.load_phrase_pcm(phrase)
            self.assertIsNotNone(loaded, phrase)
            frames, rate = loaded
            self.assertEqual(rate, 16000)
            self.assertGreater(len(frames), 16000)      # 至少 0.5 秒
            self.assertEqual(len(frames) % 2, 0)

    def test_wav_reader_rejects_wrong_format(self):
        import wave
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / 'bad.wav'
            with wave.open(str(p), 'wb') as w:
                w.setnchannels(2)          # 立体声
                w.setsampwidth(2)
                w.setframerate(16000)
                w.writeframes(b'\x00' * 400)
            with self.assertRaises(ValueError) as cm:
                vr.load_wav_pcm(p)
            self.assertIn('单声道', str(cm.exception))

            with wave.open(str(p), 'wb') as w:
                w.setnchannels(1)
                w.setsampwidth(1)          # 8-bit
                w.setframerate(16000)
                w.writeframes(b'\x00' * 400)
            with self.assertRaises(ValueError) as cm:
                vr.load_wav_pcm(p)
            self.assertIn('16-bit', str(cm.exception))

            with wave.open(str(p), 'wb') as w:
                w.setnchannels(1)
                w.setsampwidth(2)
                w.setframerate(16000)
                w.writeframes(b'')         # 空音频
            with self.assertRaises(ValueError) as cm:
                vr.load_wav_pcm(p)
            self.assertIn('空', str(cm.exception))

    def test_missing_file_returns_none_without_raising(self):
        with tempfile.TemporaryDirectory() as td:
            self.assertIsNone(vr.load_phrase_pcm('已卸力', base=td))
            self.assertIsNone(vr.load_phrase_pcm('没这个短语', base=td))


class AnnouncePhraseTests(unittest.TestCase):
    def test_plays_wav_and_mutes_uplink(self):
        audio, robot = FakePlayAudio(), FakeSoundRobot()
        gate = {'mute_until': 0.0}
        frames = b'\x00\x00' * 16000          # 1 秒 16k PCM16
        with mock.patch.object(vr, 'load_phrase_pcm', return_value=(frames, 16000)) as load:
            ok = asyncio.run(vr.announce_phrase('已卸力', audio, robot, gate))
        self.assertTrue(ok)
        load.assert_called_once_with('已卸力', None)
        self.assertEqual(audio.played, [(len(frames), 16000)])
        self.assertEqual(robot.calls, [])                 # 有 WAV 就不 chirp
        self.assertGreater(gate['mute_until'], time.monotonic() + 1.0)   # 时长＋收尾 grace

    def test_missing_wav_falls_back_to_single_chirp(self):
        audio, robot = FakePlayAudio(), FakeSoundRobot()
        gate = {'mute_until': 0.0}
        with mock.patch.object(vr, 'load_phrase_pcm', return_value=None):
            ok = asyncio.run(vr.announce_phrase('已卸力', audio, robot, gate))
        self.assertFalse(ok)
        self.assertEqual(audio.played, [])
        self.assertEqual(robot.calls, [('robot.sound', {'tag': 'chirp'})])
        self.assertGreater(gate['mute_until'], time.monotonic())

    def test_play_failure_falls_back_to_single_chirp(self):
        audio, robot = FakePlayAudio(raise_on_play=True), FakeSoundRobot()
        gate = {'mute_until': 0.0}
        frames = b'\x00\x00' * 8000
        with mock.patch.object(vr, 'load_phrase_pcm', return_value=(frames, 16000)):
            ok = asyncio.run(vr.announce_phrase('已卸力', audio, robot, gate))
        self.assertFalse(ok)
        self.assertEqual(robot.calls, [('robot.sound', {'tag': 'chirp'})])

    def test_chirp_failure_does_not_raise(self):
        audio, robot = FakePlayAudio(), FakeSoundRobot(fail=True)
        gate = {'mute_until': 0.0}
        with mock.patch.object(vr, 'load_phrase_pcm', return_value=None):
            ok = asyncio.run(vr.announce_phrase('已卸力', audio, robot, gate))
        self.assertFalse(ok)
        self.assertEqual(robot.methods(), ['robot.sound'])

    def test_mute_window_never_shrinks(self):
        audio, robot = FakePlayAudio(), FakeSoundRobot()
        gate = {'mute_until': time.monotonic() + 120.0}
        with mock.patch.object(vr, 'load_phrase_pcm', return_value=None):
            asyncio.run(vr.announce_phrase('已卸力', audio, robot, gate))
        self.assertGreater(gate['mute_until'], time.monotonic() + 100.0)


class FakeCapAudio:
    """假采集声卡：capture_stream 依次吐给定块，stop_capture 记账。"""
    def __init__(self, chunks=()):
        self.chunks = list(chunks)
        self.stopped = False
    def capture_stream(self):
        for c in self.chunks:
            yield c
    def stop_capture(self):
        self.stopped = True


class CaptureFeedTests(unittest.IsolatedAsyncioTestCase):
    """唤醒交接的采集桥（2026-12-22 回复一次后再也不回）：预录先入队，流继续读，不丢话。"""

    async def test_handoff_pre_roll_queued_first_then_live_stream(self):
        loop = asyncio.get_running_loop()
        queue = asyncio.Queue()
        release = threading.Event()
        closed = []

        def stream():
            try:
                yield b'l1'
                release.wait(2)
                yield b'l2'
            finally:
                closed.append(True)

        handoff = vr.WakeHandoff(stream(), [b'p1', b'p2'])
        audio = FakeCapAudio()
        feed = vr.CaptureFeed(audio, queue, loop, handoff=handoff).start()
        self.assertEqual(await asyncio.wait_for(queue.get(), 2), b'p1')
        self.assertEqual(await asyncio.wait_for(queue.get(), 2), b'p2')
        self.assertEqual(await asyncio.wait_for(queue.get(), 2), b'l1')
        release.set()
        self.assertEqual(await asyncio.wait_for(queue.get(), 2), b'l2')
        feed.stop()
        self.assertEqual(closed, [True])     # 流被关掉（释放 arecord）
        self.assertTrue(audio.stopped)

    async def test_capture_keeps_filling_while_session_setup_runs(self):
        # 模拟 session.setup() 的 1–3 秒：还没人取队列，采集线程照样读，块全攒在队列里
        loop = asyncio.get_running_loop()
        queue = asyncio.Queue()
        audio = FakeCapAudio([b'x', b'y', b'z'])
        feed = vr.CaptureFeed(audio, queue, loop).start()
        await asyncio.sleep(0.05)
        self.assertEqual([queue.get_nowait() for _ in range(3)], [b'x', b'y', b'z'])
        feed.stop()
        self.assertTrue(audio.stopped)

    def test_wake_handoff_keeps_stream_open_for_rest_of_command(self):
        # 唤醒词门控也一样：触发后流不关，后面那半句（「鸭鸭，往前走」）继续读得到
        audio = FakeAudio([b'x', b'y'])
        gate = vr.WakeGate('鸭鸭', rec=FakeRec([(False, '鸭鸭')]))
        handoff = gate.wait_for_speech(audio)
        self.assertIsNotNone(handoff)
        self.assertFalse(audio.closed)
        self.assertEqual(list(handoff.stream), [b'y'])
        self.assertTrue(audio.closed)

    def test_wake_handoff_none_on_timeout_closes_stream(self):
        audio = FakeAudio([b'x'] * 10)
        gate = vr.WakeGate('鸭鸭', rec=FakeRec([(False, '别的')]))
        self.assertIsNone(gate.wait_for_speech(audio, timeout=0))
        self.assertTrue(audio.closed)

class SessionEndTests(unittest.TestCase):
    """视觉回合收尾：把回复播完之后关掉整个云端会话、回本地 VAD 重开（旧图不留上下文）。"""

    def test_camera_end_closes_session(self):
        self.assertTrue(vr.session_ends_after({'action': 'camera_end'}))

    def test_camera_turn_error_closes_session(self):
        self.assertTrue(vr.session_ends_after({'action': 'error', 'end_session': True}))

    def test_ordinary_actions_keep_session(self):
        for action in ({'action': 'none'}, {'action': 'play_audio'}, {'action': 'camera_turn'},
                       {'action': 'camera_response'}, {'action': 'camera_submit'},
                       {'action': 'error', 'error': {'message': 'x'}},
                       {'action': 'fixed_phrase', 'phrase': '站好了'},
                       {'action': 'model_response'}):
            self.assertFalse(vr.session_ends_after(action), action)


if __name__ == '__main__':
    unittest.main()
