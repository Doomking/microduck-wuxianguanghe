"""duck-voice ToF 读取：订阅 tofd 的 tof.stream，持续产出 8×8 距离帧（避障监督用）。

协议复用 Studio sensors（JSON-RPC over unix socket：tof.stream 请求→元数据响应→tof.frame 通知）。
独立于 Studio，纯本地、断网可用。
"""
import asyncio
import json

TOF_SOCK = '/run/tofd/tof.sock'
LINE_LIMIT = 64 * 1024


async def _readline(reader):
    raw = await reader.readline()
    if not raw or not raw.endswith(b'\n') or len(raw) > LINE_LIMIT:
        raise ConnectionError('tofd 连接断开或消息异常')
    return json.loads(raw)


async def tof_frames(addr=TOF_SOCK, open_conn=None):
    """异步生成器：持续产出 distance_mm 列表（64 区，mm）。open_conn 可注入便于测试。"""
    opener = open_conn or asyncio.open_unix_connection
    reader, writer = await opener(addr, limit=LINE_LIMIT)
    try:
        writer.write((json.dumps({'jsonrpc': '2.0', 'id': 1, 'method': 'tof.stream', 'params': {}}) + '\n').encode())
        await writer.drain()
        await _readline(reader)  # 订阅响应（几何/频率元数据）
        while True:
            msg = await _readline(reader)
            if msg.get('method') == 'tof.frame':
                params = msg.get('params', {})
                dist = params.get('distance_mm', [])
                status = params.get('status', [])
                # 仅 status∈(5,9) 且 mm>=30 为有效测距（照 Studio sensors）；<30mm 多为传感器盲区
                # 自遮挡（实测列 7 恒 2~25mm），无效置 0 避免误判障碍。
                yield [mm if (i < len(status) and status[i] in (5, 9) and mm >= 30) else 0
                       for i, mm in enumerate(dist)]
    finally:
        writer.close()
