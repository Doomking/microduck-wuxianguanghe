#!/usr/bin/env python3
"""ToF 分区标定探针（真机、stdlib only）：把「正前方到底是哪几格」一次问清楚。

避障的分区（中心 2×2 = 区 27/28/35/36）是按传感器几何推出来的，还没做过响应实测。
这个脚本先采一段「前方无物」的基线，再实时显示每格相对基线的变化，并直接给出可用参数：

    # 鸭子上的 /run/tofd/tof.sock（也可 --addr 指定）
    python3 tof_probe.py                 # 建基线后持续打印，Ctrl-C 退出
    python3 tof_probe.py --baseline 40 --dev-mm 100

用法：跑起来后把手（或一本书）放到鸭子正前方 20~30cm，别动，看哪几格被标 *。
脚本会按变化最大的格子打印建议：

    export DUCK_AVOID_FRONT="27,28,35,36"
    export DUCK_AVOID_RING="18,19,20,21,26,29,34,37,42,43,44,45"

把这两行贴进 /etc/duck-voice 环境或直接写进 voice-realtime.json 的 avoidance 段即可。
索引顺序与 Studio ToF 页一致：index = 行×8＋列（0-based），显示为「第 i//8+1 行 第 i%8+1 列」。
"""
import argparse
import asyncio
import json
import math
import statistics
import sys

from voice_avoid import BLIND_MM
from voice_tof import TOF_SOCK, tof_frames

W = 6  # 每格显示宽度


def fmt(v, flag=False):
    if not v:
        return '  --  ' if not flag else ' *--  '
    return ('*' if flag else ' ') + '%5d' % v


def grid(baseline, zones, flagged):
    lines = ['        列1   列2   列3   列4   列5   列6   列7   列8']
    for r in range(8):
        row = zones[r * 8:(r + 1) * 8]
        base = baseline[r * 8:(r + 1) * 8]
        cells = []
        for c in range(8):
            i = r * 8 + c
            show = row[c] if row[c] else base[c]   # 当前无效时显示基线，便于看「本该怎么亮」
            cells.append(fmt(show, i in flagged))
        lines.append('  行%d %s' % (r + 1, ''.join(cells)))
    return '\n'.join(lines)


def recommend(flagged):
    """变化最明显的格子 → front；其 4×4 邻域（减 front）→ ring。"""
    if not flagged:
        return None
    front = sorted(flagged)
    # 窗口取「簇左上角格」往外扩一格：中心 2×2（行3-4/列3-4）→ 4×4 邻域正好是行2-5/列2-5。
    cr = math.floor(statistics.mean([i // 8 for i in front]))
    cc = math.floor(statistics.mean([i % 8 for i in front]))
    ring = sorted(set(i for i in (
        (cr + dr) * 8 + (cc + dc)
        for dr in (-1, 0, 1, 2) for dc in (-1, 0, 1, 2)
        if 0 <= cr + dr < 8 and 0 <= cc + dc < 8) if i not in front))
    return {'front': front, 'ring': ring,
            'centroid': '第%d行第%d列' % (cr + 1, cc + 1)}


async def main():
    ap = argparse.ArgumentParser(description='VL53L5CX 8×8 分区响应探针')
    ap.add_argument('--addr', default=TOF_SOCK, help='tofd unix socket（默认 %s）' % TOF_SOCK)
    ap.add_argument('--baseline', type=int, default=30, help='建基线用的帧数（默认 30≈2s）')
    ap.add_argument('--dev-mm', type=float, default=80.0, help='比基线近这么多毫米算凸出（默认 80）')
    ap.add_argument('--blind-mm', type=float, default=BLIND_MM, help='自身遮挡盲区（默认 %d）' % BLIND_MM)
    ap.add_argument('--json', action='store_true', help='只输出最终建议的 JSON，不打印网格')
    args = ap.parse_args()

    samples = [[] for _ in range(64)]
    baseline = None
    best = None
    print('采集基线 %d 帧：请保持鸭子前方无物、姿态与平时走路一致…' % args.baseline, file=sys.stderr)
    try:
        async for zones in tof_frames(addr=args.addr, blind_mm=int(args.blind_mm)):
            if baseline is None:
                for i, v in enumerate(zones[:64]):
                    if v:
                        samples[i].append(v)
                if len([z for z in zones if z]) < 8:
                    print('  有效格子太少，继续等…（tofd 是否在跑？）', file=sys.stderr)
                    continue
                done = sum(1 for i in range(64) if len(samples[i]) >= max(5, args.baseline // 3))
                if done < 24:
                    print('  %d/%64 格稳定' % done, end='\r', file=sys.stderr)
                    continue
                baseline = [int(statistics.median(s)) if s else 0 for s in samples]
                valid = sum(1 for v in baseline if v)
                print('\n基线就绪：%d/64 格有效（0 = 无效或自遮挡盲区）。'
                      '现在把手放到鸭子正前方 20~30cm，看哪几格标 *。Ctrl-C 退出。' % valid,
                      file=sys.stderr)
                if not args.json:
                    print(grid(baseline, [0] * 64, set()))
                continue

            flagged = {i for i, v in enumerate(zones[:64])
                       if v and baseline[i] and (baseline[i] - v) >= args.dev_mm}
            rec = recommend(flagged)
            if rec and (best is None or len(rec['front']) >= len(best['front'])):
                best = rec
            if not args.json:
                print('\033[2J\033[H' + grid(baseline, zones, flagged))
                print('\n凸出格: %s' % (' '.join('%d(第%d行第%d列 −%dmm)' % (
                    i, i // 8 + 1, i % 8 + 1, baseline[i] - zones[i]) for i in sorted(flagged))
                    if flagged else '无'))
                if best:
                    print('建议: export DUCK_AVOID_FRONT="%s"' % ','.join(map(str, best['front'])))
                    print('      export DUCK_AVOID_RING="%s"' % ','.join(map(str, best['ring'])))
            elif best:
                print(json.dumps(best, ensure_ascii=False))
                return
    except ConnectionError as e:
        print('连接 %s 失败：%s（tofd 是否在跑？用户在 robot 组？）' % (args.addr, e), file=sys.stderr)
        sys.exit(1)
    except KeyboardInterrupt:
        pass
    if args.json:
        print(json.dumps(best or {}, ensure_ascii=False))
    elif best:
        print('\n最终建议：')
        print('  export DUCK_AVOID_FRONT="%s"' % ','.join(map(str, best['front'])))
        print('  export DUCK_AVOID_RING="%s"' % ','.join(map(str, best['ring'])))
        print('  # 或写进 voice-realtime.json: "avoidance": {"front_zones": %s, "ring_zones": %s}'
              % (json.dumps(best['front']), json.dumps(best['ring'])))
    else:
        print('\n没抓到凸出格子：手放正前方再跑一次，或调小 --dev-mm。')


if __name__ == '__main__':
    asyncio.run(main())
