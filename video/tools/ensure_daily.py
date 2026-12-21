"""保证日K缓存里有指定交易日：缺了就用手上的 1 分钟数据合成。

已验证：由 1 分钟合成的日K 与新浪日线接口返回的 open/high/low/close/volume **完全一致**
（2026-11-03 对照，五个字段精确相等），所以合成值可以直接固化进缓存，
不需要每天为"当天那一根"去追日线接口（它当晚常常还没更新）。

用法：
  python ensure_daily.py --date 2026-11-04
"""

import argparse
import json
from pathlib import Path

DATA = Path(__file__).resolve().parents[1] / 'data'


def newest_cache():
    best, key = None, None
    for p in DATA.glob('588000_daily_*.json'):
        try:
            rows = json.loads(p.read_text(encoding='utf-8'))
        except Exception:
            continue
        if not rows:
            continue
        k = (rows[-1]['date'], len(rows))
        if key is None or k > key:
            best, key = (p, rows), k
    return best


def synth(date: str):
    m1 = DATA / f'588000_m1_{date}.json'
    if not m1.exists():
        return None
    bars = json.loads(m1.read_text(encoding='utf-8'))
    if not bars:
        return None
    return {
        'date': date,
        'open': float(bars[0]['open']),
        'high': max(float(b['high']) for b in bars),
        'low': min(float(b['low']) for b in bars),
        'close': float(bars[-1]['close']),
        'volume': int(sum(float(b['volume']) for b in bars)),
    }


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument('--date', required=True)
    a = ap.parse_args()

    got = newest_cache()
    if not got:
        raise SystemExit('没有日K缓存')
    p, rows = got

    if any(r['date'] == a.date for r in rows):
        print(f'[ensure] {a.date} 已在缓存里（{p.name}，{len(rows)} 根）')
        return

    row = synth(a.date)
    if not row:
        raise SystemExit(f'[ensure] {a.date} 既不在缓存、也没有 1 分钟数据可合成')

    if rows[-1]['date'] > a.date:
        raise SystemExit(f'[ensure] 缓存已到 {rows[-1]["date"]}，比 {a.date} 还新，不插')

    rows.append(row)
    p.write_text(json.dumps(rows, ensure_ascii=False), encoding='utf-8', newline='\n')
    print(f'[ensure] {a.date} 由 1 分钟合成并固化 → {p.name}（{len(rows)} 根）')


if __name__ == '__main__':
    main()
