"""duck-voice ToF 读取：订阅 tofd 的 tof.stream，持续产出 8×8 距离帧（避障监督用）。

协议复用 Studio sensors（JSON-RPC over unix socket：tof.stream 请求→元数据响应→tof.frame 通知）。
独立于 Studio，纯本地、断网可用。

有效性过滤照 Studio sensors：仅 status∈(5,9) 的测距可用；再把 <=blind_mm 的近场读数置 0，
因为真机（duck-a060，2026-12-09）实测第 8 列上半恒 32/47/55/68mm——那是脸壳和排线挡在
传感器近场，鸭子自己遮自己。旧版硬编码 <30mm，正好整列漏进来变成「有效近距」→ 误报障碍。
blind_mm 由调用方从避障配置传入（voice_runtime），保证读侧和判定侧同一套盲区口径。

──── 静默看门狗（STALL_S）────
真机（duck-a060，2026-12-09 12:23~12:31）坐实 tofd 有一个「订阅被忘掉」的状态：守护进程
这条连接收到首帧后再没动过，而同一时刻另开一条连接照样 14.9Hz 出帧、60 秒 895 帧不间断；
`ss -xp` 两端 Recv-Q 都是 0——数据没到内核，不是我们没读。tofd 全程在测距（帧号按 15Hz
往前推能对上开机时间），只是把这条连接从广播名单里摘了：像极了 tokio 对「订阅后没及时读」
的慢订阅者的静默淘汰（守护进程订阅那一刻正忙着加载模型/唤醒库，事件循环 1 秒没转）。
tofd 是签名镜像里的上游二进制，不能改，所以读侧自己兜底：超过 stall_s 秒没有新帧就抛
ConnectionError，让上层重订阅一条新连接。重订阅实测立刻恢复 15Hz，避障不会再停在僵尸态。
"""
import asyncio
import json

from voice_avoid import BLIND_MM

TOF_SOCK = '/run/tofd/tof.sock'
LINE_LIMIT = 64 * 1024
STALL_S = 3.0    # 15Hz 下 3 秒 = 少 45 帧，不可能是抖动；调到 0/None 关闭看门狗


async def _readline(reader, timeout=None):
    """读一行 JSON；timeout 秒内没等到任何字节 = 这条订阅哑了。"""
    try:
        raw = (await reader.readline() if timeout is None
               else await asyncio.wait_for(reader.readline(), timeout))
    except asyncio.TimeoutError:
        raise ConnectionError('tofd 订阅静默 >%.0fs（连接被服务端遗忘，重订阅）' % timeout) from None
    if not raw or not raw.endswith(b'\n') or len(raw) > LINE_LIMIT:
        raise ConnectionError('tofd 连接断开或消息异常')
    return json.loads(raw)


async def tof_frames(addr=TOF_SOCK, open_conn=None, blind_mm=BLIND_MM, stall_s=STALL_S):
    """异步生成器：持续产出 distance_mm 列表（64 区，mm，无效/盲区置 0）。

    open_conn 可注入便于测试；blind_mm 以下（含）当自身遮挡剔除；
    stall_s 秒内读不到下一行就抛 ConnectionError（上层据此重订阅），None 关闭该保护。
    """
    opener = open_conn or asyncio.open_unix_connection
    reader, writer = await opener(addr, limit=LINE_LIMIT)
    try:
        writer.write((json.dumps({'jsonrpc': '2.0', 'id': 1, 'method': 'tof.stream', 'params': {}}) + '\n').encode())
        await writer.drain()
        await _readline(reader, stall_s)  # 订阅响应（几何/频率元数据）
        while True:
            msg = await _readline(reader, stall_s)
            if msg.get('method') == 'tof.frame':
                params = msg.get('params', {})
                dist = params.get('distance_mm', [])
                status = params.get('status', [])
                yield [mm if (i < len(status) and status[i] in (5, 9) and mm > blind_mm) else 0
                       for i, mm in enumerate(dist)]
    finally:
        writer.close()
