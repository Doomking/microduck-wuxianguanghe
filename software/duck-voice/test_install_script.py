"""install-duck-voice.sh 干跑测试：只验证规划输出与参数校验，不连鸭子、无副作用。"""
import subprocess
import unittest
from pathlib import Path

SCRIPT = Path(__file__).parent / 'install-duck-voice.sh'


def run(*args):
    return subprocess.run(['sh', str(SCRIPT), *args], capture_output=True, text=True)


class InstallScriptTests(unittest.TestCase):
    def test_dry_run_with_pubkey_plans_trust_and_install(self):
        r = run('192.168.1.50', 'my.pub', '--dry-run')
        self.assertEqual(r.returncode, 0)
        self.assertIn('干跑', r.stdout)
        self.assertIn('duck_voice.py', r.stdout)
        self.assertIn('voice_arbiter.py', r.stdout)
        self.assertIn('voice_volume.py', r.stdout)
        # 危险操作确认门＋低电量语音提醒＋本地预录 WAV 都必须随包安装。
        for name in ('voice_confirm.py', 'voice_battery.py', 'phrase_relaxed.wav',
                     'phrase_shutdown.wav', 'battery_low_15.wav', 'battery_critical_10.wav'):
            self.assertIn(name, r.stdout)
        self.assertIn('microduck-voice-arbiter', r.stdout)
        self.assertIn('/opt/duck-voice/', r.stdout)
        self.assertIn('release-wuxianguanghe.pub', r.stdout)
        self.assertIn('daemon-reload', r.stdout)
        self.assertIn('未做任何改动', r.stdout)

    def test_dry_run_without_pubkey_skips_trust(self):
        r = run('192.168.1.50', '--dry-run')
        self.assertEqual(r.returncode, 0)
        self.assertIn('跳过信任库', r.stdout)

    def test_dry_run_start_flag(self):
        r = run('192.168.1.50', '--dry-run', '--start')
        self.assertEqual(r.returncode, 0)
        self.assertIn('start', r.stdout)

    def test_missing_ip_exits_usage(self):
        r = run('--dry-run')
        self.assertEqual(r.returncode, 2)
        self.assertIn('用法', r.stderr)


if __name__ == '__main__':
    unittest.main()
