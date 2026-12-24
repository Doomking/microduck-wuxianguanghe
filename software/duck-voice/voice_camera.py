"""duck-voice 摄像头取帧：经 mediad 信令（WS 8443）启动会话＋HTTP（8080 /frame）取 PNG，
再用本机 GStreamer（gst-launch-1.0）转成云端实时接口收的 JPEG（data:image/jpeg;base64,…）。

协议复用 Studio camera_capture（welcome→list→startSession→sessionStarted→取帧），
改用 duck-voice 已有的 websockets，独立于 Studio。按需识别：模型调 duck_camera 时取一帧发云端。
时序：startSession 后轮询 capture.json 等 active，再等约 1.0s 曝光收敛（不再固定 sleep 12s）。
"""
import asyncio
import base64
import http.client
import json
import struct
import subprocess
import time
from pathlib import Path

FRAME_LIMIT = 4 * 1024 * 1024
PNG_HEAD = b'\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR'
PNG_TAIL = b'\x00\x00\x00\x00IEND\xaeB\x60\x82'


def _http_frame(frame_port):
    conn = http.client.HTTPConnection('127.0.0.1', frame_port, timeout=5)
    try:
        conn.request('GET', '/frame')
        resp = conn.getresponse()
        if resp.status != 200:
            raise ValueError('snapshot unavailable')
        return resp.read(FRAME_LIMIT + 1)
    finally:
        conn.close()


def _already_active():
    try:
        return json.loads(Path('/run/mediad/capture.json').read_text()).get('active') is True
    except (OSError, ValueError, AttributeError):
        return False


# 真机实测（2026-12-22）：startSession 后 0.1–0.24s capture.json 变 active，t+0.77s 首帧偏暗，
# t+1.83s 画面稳定。固定 sleep 12s 是白等——轮询 active ＋ 等曝光收敛即可。
ACTIVE_POLL_S = 0.1
ACTIVE_WAIT_MAX_S = 2.0
# 离线抓帧对比（2026-12-22，同一场景 mean luma 0..255）：0.5s 111.6（还偏亮/没收敛）、
# 1.0s 98.7、1.5s 98.2、2.5s 97.3——1.0s 起亮度已与 1.5s 齐平，省 0.5s。
SETTLE_COLD_S = 1.0   # 冷启动（刚 startSession）：等曝光收敛
SETTLE_WARM_S = 0.5   # 本来就在出帧（Studio 预览开着）：只留握手余量


async def _wait_active(timeout=ACTIVE_WAIT_MAX_S, poll=ACTIVE_POLL_S):
    """等 mediad 真的在出帧（capture.json active=true）。超时不抛错：直接取帧，取不到会自己报。"""
    deadline = time.monotonic() + timeout
    while True:
        if _already_active():
            return True
        if time.monotonic() >= deadline:
            return False
        await asyncio.sleep(poll)


async def capture_frame(signaling_port=8443, frame_port=8080, ws_connect=None):
    """取一帧 PNG，返回 data:image/png;base64,… URL。ws_connect 可注入便于测试。"""
    import websockets
    connect = ws_connect or websockets.connect
    active = _already_active()
    async with connect(f'ws://127.0.0.1:{signaling_port}/', open_timeout=5) as ws:
        requested = False
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            msg = json.loads(await asyncio.wait_for(ws.recv(), timeout=5))
            kind = msg.get('type')
            if kind == 'welcome':
                await ws.send(json.dumps({'type': 'list'}))
            elif kind == 'list' and not requested:
                producers = [p for p in msg.get('producers', [])
                             if isinstance(p.get('id'), str) and 0 < len(p['id']) <= 256
                             and isinstance(p.get('meta'), dict)
                             and p['meta'].get('kind') in (None, 'microduck')]
                if len(producers) != 1:
                    raise ValueError('no unique local camera')
                requested = True
                await ws.send(json.dumps({'type': 'startSession', 'peerId': producers[0]['id']}))
            elif kind == 'sessionStarted' and requested and msg.get('sessionId'):
                break
            elif kind in ('error', 'sessionRejected', 'endSession'):
                raise ValueError('camera session refused')
        else:
            raise TimeoutError('camera signalling timed out')
        if not active:
            await _wait_active()  # 等采集真起来（file 里 active=true）
        await asyncio.sleep(SETTLE_WARM_S if active else SETTLE_COLD_S)  # 曝光收敛
        data = await asyncio.to_thread(_http_frame, frame_port)
    if len(data) > FRAME_LIMIT or not data.startswith(PNG_HEAD) or not data.endswith(PNG_TAIL):
        raise ValueError('invalid snapshot')
    jpeg = await asyncio.to_thread(to_jpeg, data)  # 实时接口只收 JPEG，整帧压到 ≤190KB
    return 'data:image/jpeg;base64,' + base64.b64encode(jpeg).decode('ascii')


# 千问实时接口的图片要求：JPEG，建议 480p/720p，编码前 ≤190KB（base64 后 ≤256KB）。
JPEG_MAX_BYTES = 190 * 1024
JPEG_HEAD = b'\xff\xd8'
JPEG_TAIL = b'\xff\xd9'
# (目标高度上限, 质量) 阶梯：真机转码逐档多一个 gst-launch（每档 ~0.7s），而且 1280 档
# 永远超 190KB（720x1280 转码还慢），所以直接 480p(360x640) q75 起步——真机实测 ~112KB、
# 一次到位只要 ~0.25s；真超限再降质量/降档。
JPEG_LADDER = ((640, 75), (640, 60), (480, 70), (480, 55))


def _png_size(png):
    """PNG IHDR 的 (width, height)。"""
    return struct.unpack('>II', png[16:24])


def _scaled(width, height, height_cap):
    """按高度上限等比缩放，宽高取偶数（jpeg 4:2:0 要求）。"""
    if height > height_cap:
        width = int(round(width * height_cap / height))
        height = height_cap
    return max(2, width - width % 2), max(2, height - height % 2)


def _gst_jpeg(png, width, height, quality, timeout=10):
    """本机 GStreamer 把 PNG 转成指定尺寸的 JPEG（板上没有 PIL/ffmpeg，系统自带 gst-launch-1.0）。"""
    cmd = ['gst-launch-1.0', '-q', 'fdsrc', 'fd=0', '!', 'pngdec', '!', 'videoconvert', '!',
           'videoscale', '!', f'video/x-raw,width={width},height={height}', '!',
           'jpegenc', f'quality={quality}', '!', 'fdsink', 'fd=1']
    proc = subprocess.run(cmd, input=png, capture_output=True, timeout=timeout)
    out = proc.stdout
    if proc.returncode != 0 or not out.startswith(JPEG_HEAD) or not out.endswith(JPEG_TAIL):
        raise RuntimeError('jpeg encode failed: ' + proc.stderr.decode('utf-8', 'replace')[:200])
    return out


def to_jpeg(png, max_bytes=JPEG_MAX_BYTES):
    """PNG → JPEG：按阶梯挑第一张 ≤ max_bytes 的；全超就退回最小那张。"""
    width, height = _png_size(png)
    best = None
    for cap, quality in JPEG_LADDER:
        w, h = _scaled(width, height, cap)
        data = _gst_jpeg(png, w, h, quality)
        if best is None or len(data) < len(best):
            best = data
        if len(data) <= max_bytes:
            return data
    return best
