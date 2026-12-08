"""麦克风降噪：管线命令构造/参数校验/可用性，＋AlsaIO 降噪采集（假进程）。"""
import io
import unittest
from unittest import mock

import voice_denoise as vd
import voice_runtime as vr


class DenoiseCommandTests(unittest.TestCase):
    def test_command_has_webrtcdsp_and_mono_output(self):
        cmd = vd.denoise_command(channel=1, rate=16000, level='high')
        self.assertEqual(cmd[0], 'gst-launch-1.0')
        joined = ' '.join(cmd)
        self.assertIn('webrtcdsp', joined)
        self.assertIn('noise-suppression-level=high', joined)
        self.assertIn('high-pass-filter=true', joined)
        self.assertIn('d.src_1', joined)               # 取右声道
        self.assertIn('rate=16000,channels=1', joined)  # 输出单声道 16k

    def test_levels_and_channel(self):
        for lvl in vd.DENOISE_LEVELS:
            self.assertIn('noise-suppression-level=%s' % lvl, ' '.join(vd.denoise_command(level=lvl)))
        self.assertIn('d.src_0', ' '.join(vd.denoise_command(channel=0)))

    def test_invalid_params_raise(self):
        with self.assertRaises(ValueError):
            vd.denoise_command(channel=2)
        with self.assertRaises(ValueError):
            vd.denoise_command(level='bogus')

    def test_available_checks_gst(self):
        with mock.patch.object(vd.subprocess, 'run') as run:
            run.return_value.returncode = 0
            self.assertTrue(vd.denoise_available())
            run.return_value.returncode = 1
            self.assertFalse(vd.denoise_available())
        with mock.patch.object(vd.subprocess, 'run', side_effect=OSError):
            self.assertFalse(vd.denoise_available())


class FakeProc:
    def __init__(self, stdout_data):
        self.stdout = io.BytesIO(stdout_data)
        self.stdin = None
        self.terminated = False
        self.killed = False
    def terminate(self):
        self.terminated = True
    def wait(self, timeout=None):
        return 0
    def kill(self):
        self.killed = True


class AlsaDenoiseCaptureTests(unittest.TestCase):
    def test_denoise_reads_cleaner_mono_and_cleans_both(self):
        # 降噪模式：arecord 立体声 → cleaner 输出单声道；读 cleaner.stdout，结束停两个进程。
        arecord = FakeProc(b'')           # arecord 输出交给 cleaner（stdin）
        cleaner = FakeProc(b'\x01\x00\x02\x00')  # 降噪后单声道
        with mock.patch.object(vr.subprocess, 'Popen', side_effect=[arecord, cleaner]) as popen:
            audio = vr.AlsaIO(denoise=vd.denoise_command())
            chunks = list(audio.capture_stream())
        self.assertEqual(chunks, [b'\x01\x00\x02\x00'])
        self.assertEqual(popen.call_count, 2)
        self.assertIs(popen.call_args_list[1][1]['stdin'], arecord.stdout)  # cleaner 接 arecord 输出
        self.assertTrue(arecord.terminated and cleaner.terminated)

    def test_stop_capture_terminates_procs(self):
        # 会话关闭 stop_capture：置停止标志＋终止 arecord/降噪，防跨会话泄漏占麦。
        arecord = FakeProc(b'')
        cleaner = FakeProc(b'\x01\x00\x02\x00')
        with mock.patch.object(vr.subprocess, 'Popen', side_effect=[arecord, cleaner]):
            audio = vr.AlsaIO(denoise=vd.denoise_command())
            gen = audio.capture_stream()
            next(gen)
            audio.stop_capture()
            self.assertTrue(audio._stop)
            self.assertTrue(arecord.terminated and cleaner.terminated)
            gen.close()

    def test_raw_extracts_right_channel(self):
        # 无降噪：立体声帧抽右声道（每 4 字节取后 2）。
        stereo = b'\x00\x00\x01\x00\x00\x00\x02\x00'  # 左0 右1, 左0 右2
        arecord = FakeProc(stereo)
        with mock.patch.object(vr.subprocess, 'Popen', return_value=arecord):
            audio = vr.AlsaIO(denoise=None)
            chunks = list(audio.capture_stream())
        self.assertEqual(b''.join(chunks), b'\x01\x00\x02\x00')
        self.assertTrue(arecord.terminated)


if __name__ == '__main__':
    unittest.main()
