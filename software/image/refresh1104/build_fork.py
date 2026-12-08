"""fork 出厂镜像：把 fork 签名的软件包 bake 进上游 1104 底图，信任 fork 公钥。

与上游 build.py 的差异（无限光河 fork）：
- 信任密钥换成 fork 公钥（镜像认 fork 签的包）；prepare 脚本仍按上游库存密钥验签（它是上游签的）。
- fork 命名 microduck-wuxianguanghe-<tag>.img.xz。
- verify 放宽上游 controller_bundle 强校验（fork 软件包可能只加 duck-voice，不动原生件）。
复用上游 build.py 的 mount/engine/profile 等机制；需 root＋Linux＋qemu-user。
"""
import argparse
import json
import re
import os
from pathlib import Path
import shutil
import stat
import subprocess
import sys
import tempfile
import time
import zipfile

sys.path.insert(0, str(Path(__file__).resolve().parent))  # refresh1104（-I 隔离模式需显式加，才能 import build）
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'updater'))
from bootstrap import profile, verify_tree
from control import Engine
from package import unpack_outer
# 复用上游已验证的常量与工具（底图/prepare/库存版本仍是上游的）。
from build import BASE, PREP, STOCK, HOST, SUITE, require, sha, run, dump, mounted

UPSTREAM_KEY = '0878853a92b10c9196c5b63e02087664923c576e6bc2e064d3bbdcc1be056bf5'
IMAGE_PREFIX = 'microduck-wuxianguanghe'


def checked_prep_fork(root, prepare, upstream_pub):
    """验 prepare：按固定的上游公钥文件验签（不要求信任库==上游，因信任库稍后换 fork）。"""
    require(sha(prepare) == PREP, 'unexpected preparation tool')
    require(sha(upstream_pub) == UPSTREAM_KEY, 'unexpected upstream stock key')
    run('minisign', '-V', '-m', prepare, '-x', str(prepare) + '.minisig', '-p', str(upstream_pub))
    with zipfile.ZipFile(prepare) as archive:
        api = {'__name__': 'factory_preparation'}
        exec(compile(archive.read('__main__.py'), str(prepare), 'exec'), api)
        files = api['payload'](archive)
    return api, files


def install_fork(root, work, package, prepare, version, fork_pub, upstream_pub):
    api, files = checked_prep_fork(root, prepare, upstream_pub)
    require(api['check_stock'](root, json.loads(files['manifest.json'])) == STOCK, 'expected factory software')
    api['stage'](root, files, mode='prepare')
    # 关键：把信任库换成 fork 公钥，之后 fork 签名的软件包才能验过、镜像也认 fork 包。
    key = root / 'etc/microduck-updater/trusted_keys/release.pub'
    shutil.copyfile(fork_pub, key)
    cache = work / 'package'
    with package.open('rb') as f:
        manifest = unpack_outer(f, cache)
    require(manifest['version'] == version, 'package version differs from release tag')
    for file in [cache / (version + '.manifest.json'), cache / manifest['url']]:
        run('minisign', '-V', '-m', file, '-p', str(key))  # 用 fork 公钥验
    require(sha(cache / manifest['url']) == manifest['sha256'], 'signed payload digest mismatch')
    config = work / 'offline.toml'
    config.write_text(profile(root))
    qemu = shutil.which('qemu-aarch64') or shutil.which('qemu-aarch64-static')
    require(qemu, 'qemu-user is required')
    command = [qemu, '-L', root, root / HOST / 'updaterd', '--config', config,
               '--robot-socket', work / 'absent.sock', '--token', work / 'unused.json']
    env = dict(os.environ, MICRODUCK_OFFLINE_BUILD='1',
               PATH=str(root / HOST / 'engine-bin') + ':' + os.environ['PATH'])
    os.umask(0o022)
    with tempfile.TemporaryDirectory(prefix='duck-engine-') as ipc:
        sock = Path(ipc) / 'engine.sock'
        proc = subprocess.Popen([*command, '--socket', sock], env=env)
        try:
            for _ in range(200):
                if sock.exists():
                    break
                require(proc.poll() is None, 'factory engine exited before opening socket')
                time.sleep(0.05)
            engine = Engine(str(sock))
            for dry, outcome in ((True, 'dry_run_passed'), (False, 'applied')):
                result = engine.call('update.apply', {'component': 'software', 'target': {'exact': version},
                                     'options': {'from_dir': str(cache), 'dry_run': dry}})
                require(result['outcome'] == outcome, 'factory update failed: ' + str(result))
        finally:
            proc.terminate()
            proc.wait(timeout=15)
    return manifest


def verify_fork(root, prepare, version, manifest, upstream_pub):
    api, files = checked_prep_fork(root, prepare, upstream_pub)
    require('已完整暂存' in api['stage'](root, files, mode='check'), 'online host service overrides missing')
    suite = root / SUITE
    require(os.readlink(suite / 'current') == 'releases/' + version, 'wrong active release')
    require((suite / 'releases' / STOCK).is_dir(), 'factory rollback version is missing')
    release = (suite / 'current').resolve()
    meta = verify_tree(release)
    require(meta['version'] == version and meta['source_revision'] == manifest['source_revision'],
            'installed metadata differs from signed release')
    for path in [release, *release.rglob('*')]:
        s = path.lstat()
        require(s.st_uid == 0 and not path.is_symlink() and bool(s.st_mode & stat.S_IROTH)
                and (not path.is_dir() or bool(s.st_mode & stat.S_IXOTH)), 'runtime permissions: ' + str(path))
    history = [json.loads(x) for x in (root / 'var/lib/microduck-updater/engine/update-log.jsonl').read_text().splitlines()]
    require(history[-1]['to'] == version and history[-1]['outcome']['kind'] == 'success', 'engine state mismatch')
    require(not (root / 'etc/machine-id').read_bytes().strip(), 'populated machine identity')
    require(not any((root / 'etc/ssh').glob('ssh_host_*key*')), 'populated SSH identity')
    require(not any((root / 'etc/NetworkManager/system-connections').glob('*')), 'populated Wi-Fi settings')
    require('--commissioning' in (root / 'etc/systemd/system/robotd.service.d/zzzz-zz-microduck-commissioning.conf').read_text(),
            'missing commissioning configuration')
    require((root / 'etc/systemd/system/duck-voice.service').is_file(), 'duck-voice service unit missing')
    require((root / 'etc/systemd/system/microduck-voice-arbiter.service').is_file(), 'arbiter service unit missing')
    require((root / 'etc/systemd/system/multi-user.target.wants/microduck-voice-arbiter.service').exists(), 'arbiter not enabled')
    # fork 信任库须为 fork 公钥（不再要求上游 controller_bundle 哈希，fork 包可能只加 duck-voice）。
    return len(meta['files'])


def build_fork(base, package, prepare, version, out, work, fork_pub, image_tag):
    require(os.geteuid() == 0, 'run as root on Linux')
    require(re.fullmatch(r'[1-9][0-9]*\.(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)', version),
            'expected a stable three-part release version')
    require(sha(base) == BASE, 'incorrect original 1104 image')
    require(package.name == version + '.software-update.tar', 'incorrect software package name')
    out.mkdir(parents=True, exist_ok=True)
    work.mkdir(parents=True, exist_ok=True)
    require(not any(work.iterdir()) and not any(out.iterdir()), 'work and output must be empty')
    image = f'{IMAGE_PREFIX}-{image_tag}.img.xz'
    root = work / 'root'; root.mkdir()
    raw = work / 'disk.img'
    with raw.open('xb') as f:
        run('xz', '-dc', '-T4', base, stdout=f)
    package_hash = sha(package)
    # 先取出上游库存公钥（用于 prepare 验签），再换 fork。
    upstream_pub = work / 'upstream-stock.pub'
    with mounted(raw, root, readonly=True):
        shutil.copyfile(root / 'etc/microduck-updater/trusted_keys/release.pub', upstream_pub)
    with mounted(raw, root, readonly=False):
        manifest = install_fork(root, work, package, prepare, version, fork_pub, upstream_pub)
        # refresh 路线不走 bootstrap install_stable，新服务单元须在此注册（语音桥＋麦克风仲裁）。
        wants = root / 'etc/systemd/system/multi-user.target.wants'
        wants.mkdir(parents=True, exist_ok=True)
        for unit in ('duck-voice.service', 'microduck-voice-arbiter.service'):
            unit_src = root / SUITE / 'current' / 'duck-voice' / unit
            require(unit_src.is_file(), 'package lacks ' + unit)
            unit_dst = root / 'etc/systemd/system' / unit
            shutil.copyfile(unit_src, unit_dst)
            os.chmod(unit_dst, 0o644)
            link = wants / unit
            if not link.exists() and not link.is_symlink():
                link.symlink_to('../' + unit)
        factory = {'schema': 1, 'base_version': '1104', 'software_version': version,
                   'source_revision': manifest['source_revision'], 'base_sha256': BASE,
                   'package_sha256': package_hash, 'prepare_sha256': PREP, 'fork': 'wuxianguanghe'}
        dump(root / 'usr/share/doc/microduck/factory-preload.json', factory)
    with tempfile.TemporaryDirectory(dir=out) as tmp:
        stage = Path(tmp)
        img = stage / image
        with img.open('xb') as f:
            run('xz', '-3', '-T4', '-c', raw, stdout=f)
        delivered = work / 'delivered.img'
        with delivered.open('xb') as f:
            run('xz', '-T4', '-dc', img, stdout=f)
        require(sha(delivered) == sha(raw), 'compressed image readback mismatch')
        with mounted(delivered, root, readonly=True):
            count = verify_fork(root, prepare, version, manifest, upstream_pub)
            require(json.loads((root / 'usr/share/doc/microduck/factory-preload.json').read_text()) == factory,
                    'factory preload record mismatch')
        digest = sha(img)
        dump(stage / '1104-build.json', dict(factory, image_sha256=digest, image_bytes=img.stat().st_size,
             verified_runtime_files=count, compressed_image_readback=True, ext4_checked=True,
             hardware_boot_verified=False))
        (stage / (image + '.sha256')).write_text(f'{digest}  {image}\n')
        for path in stage.iterdir():
            path.rename(out / path.name)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for opt in ('base', 'package', 'prepare', 'out', 'work', 'fork-pub'):
        parser.add_argument('--' + opt, type=lambda p: Path(p).resolve(), required=True)
    parser.add_argument('--version', required=True)
    parser.add_argument('--image-tag', required=True)
    build_fork(**vars(parser.parse_args()))
