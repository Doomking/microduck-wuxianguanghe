"""build_package._sign_file：无密码与带密码（MINISIGN_PASSWORD＋expect）两条签名路径。"""
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from build_package import _sign_file

HAVE = bool(shutil.which('minisign') and shutil.which('expect'))


def _gen_key(tmp, password):
    """生成测试密钥；带密码用 expect 喂两次密码提示。"""
    pub, key = tmp / 't.pub', tmp / 't.key'
    if password:
        script = tmp / 'gen.exp'
        script.write_text('set timeout 30\nspawn minisign -G -p $env(PUB) -s $env(KEY)\n'
                          'expect {\n -re "assword.*:" {send "$env(PW)\\r"; exp_continue}\n eof\n}\n')
        subprocess.run(['expect', str(script)], check=True, capture_output=True,
                       env=dict(os.environ, PUB=str(pub), KEY=str(key), PW=password))
    else:
        subprocess.run(['minisign', '-G', '-W', '-p', str(pub), '-s', str(key)],
                       check=True, capture_output=True)
    return pub, key


@unittest.skipUnless(HAVE, 'needs minisign+expect')
class SigningTests(unittest.TestCase):
    def _verify(self, pub, msg):
        r = subprocess.run(['minisign', '-V', '-p', str(pub), '-m', str(msg),
                            '-x', str(msg) + '.minisig'], capture_output=True)
        self.assertEqual(r.returncode, 0, r.stderr)

    def test_no_password_sign(self):
        with tempfile.TemporaryDirectory() as d:
            tmp = Path(d); pub, key = _gen_key(tmp, None)
            msg = tmp / 'm.txt'; msg.write_text('hello')
            os.environ.pop('MINISIGN_PASSWORD', None)
            _sign_file('minisign', key, msg)
            self._verify(pub, msg)

    def test_password_sign_via_env(self):
        with tempfile.TemporaryDirectory() as d:
            tmp = Path(d); pub, key = _gen_key(tmp, 'testpw123')
            msg = tmp / 'm.txt'; msg.write_text('hello')
            os.environ['MINISIGN_PASSWORD'] = 'testpw123'
            try:
                _sign_file('minisign', key, msg)
            finally:
                os.environ.pop('MINISIGN_PASSWORD', None)
            self._verify(pub, msg)


if __name__ == '__main__':
    unittest.main()
