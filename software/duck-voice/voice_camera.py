"""duck-voice 摄像头取帧：经 mediad 信令（WS 8443）启动会话＋HTTP（8080 /frame）取 PNG。

协议复用 Studio camera_capture（welcome→list→startSession→sessionStarted→取帧），
改用 duck-voice 已有的 websockets，独立于 Studio。按需识别：模型调 duck_camera 时取一帧发云端。
首次曝光预热约 12s、已活跃约 3s。
"""
import asyncio
import base64
import http.client
import json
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
        await asyncio.sleep(3 if active else 12)  # 曝光预热
        data = await asyncio.to_thread(_http_frame, frame_port)
    if len(data) > FRAME_LIMIT or not data.startswith(PNG_HEAD) or not data.endswith(PNG_TAIL):
        raise ValueError('invalid snapshot')
    data = fit_png(data)  # 缩小到服务端单帧可收（约 <256KB b64）
    return 'data:image/png;base64,' + base64.b64encode(data).decode('ascii')


import struct
import zlib


def _chunks(data):
    """拆 PNG 成 (type, payload) 序列。"""
    out = []
    i = 8
    while i < len(data):
        length = struct.unpack('>I', data[i:i+4])[0]
        ctype = data[i+4:i+8]  # bytes，别 decode；下方按 b'IHDR'/b'IDAT' 查找
        payload = data[i+8:i+8+length]
        out.append((ctype, payload))
        i += 12 + length
    return out


def _scale_png_half(data):
    """纯 Python 把 8-bit RGB/灰度 PNG 缩小一半。依赖 zlib 标准库，适合 Linux 无 PIL。"""
    chunks = _chunks(data)
    ihdr = dict((t, p) for t, p in chunks)[b'IHDR']
    width, height, bitdepth, colortype, _, _, interlace = struct.unpack('>IIBBBBB', ihdr)
    if bitdepth != 8 or colortype not in (2, 6) or interlace != 0:
        return None  # 非预期格式，调用方保持原图
    bpp = 4 if colortype == 6 else 3
    idat = b''.join(p for t, p in chunks if t == b'IDAT')
    raw = zlib.decompress(idat)
    stride = width * bpp
    # 去 PNG 行 filter
    rows = []
    prev = bytearray(stride)
    pos = 0
    for _ in range(height):
        f = raw[pos]; pos += 1
        line = bytearray(raw[pos:pos+stride]); pos += stride
        for x in range(stride):
            a = line[x-bpp] if x >= bpp else 0
            b = prev[x]
            c = prev[x-bpp] if x >= bpp else 0
            if f == 1: line[x] = (line[x] + a) & 255
            elif f == 2: line[x] = (line[x] + b) & 255
            elif f == 3: line[x] = (line[x] + (a + b)//2) & 255
            elif f == 4:
                p = a + b - c; pa = abs(p-a); pb = abs(p-b); pc = abs(p-c)
                pr = a if (pa <= pb and pa <= pc) else (b if pb <= pc else c)
                line[x] = (line[x] + pr) & 255
        rows.append(line); prev = line
    nw, nh = width//2, height//2
    out = bytearray()
    for y in range(nh):
        out.append(0)  # filter 0
        for x in range(nw):
            for ch in range(bpp):
                v = (rows[y*2][x*2*bpp+ch] + rows[y*2][x*2*bpp+bpp+ch] +
                     rows[y*2+1][x*2*bpp+ch] + rows[y*2+1][x*2*bpp+bpp+ch]) // 4
                out.append(v)
    def chunk(t, payload):
        return struct.pack('>I', len(payload)) + t + payload + struct.pack('>I', zlib.crc32(t + payload) & 0xffffffff)
    return (b'\x89PNG\r\n\x1a\n'
            + chunk(b'IHDR', struct.pack('>IIBBBBB', nw, nh, 8, colortype, 0, 0, 0))
            + chunk(b'IDAT', zlib.compress(bytes(out), 9))
            + chunk(b'IEND', b''))


def fit_png(data, max_bytes=180 * 1024):
    """PNG 太大就反复减半，直到 < max_bytes（服务端 WSS 单帧约 256KB，base64 后约增 1/3）。"""
    while len(data) > max_bytes:
        smaller = _scale_png_half(data)
        if smaller is None or len(smaller) >= len(data):
            break
        data = smaller
    return data
