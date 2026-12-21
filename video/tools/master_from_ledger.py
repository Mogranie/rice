"""把她的真实交易记录"投影"成一段猜测（操作层机制，别给她看）。

真实记录 → 模糊化 → 换一个叙述者（她）→ 变成她的记忆。

三层模糊，缺一层就露馅：
    时间  真实成交时刻 → **那一刻的时钟**（"13:10 那根"，颗粒度到 5 分钟）
    价格  成交价       → **不给**
    数量  手数         → **不给**
    方向  买 / 卖      → 给（盘面本身看得出来）

三条红线：
    1. 别把秒级时间写进 facts——多给十分钟，她就会说"下午一点零六分二十三秒"；
    2. 别把价格、手数写进 facts——拿到就会念，那不是猜，是念数据；
    3. 别在角色层提"记录""账本""真实"——她那边只有一个前提：这盘她看了三个月。

把主人的真实成交（期权账本）翻成 master_fills。

数据源：`D:\\deepseek_workspace\\invest\\期权账本\\data\\positions.db`

**方向不看 B/S，看他对标的的判断**：
  开仓买购(C) → 看多 → buy
  开仓买沽(P) → 看空 → sell
  平仓卖购(C) → 平掉多头 → sell
  平仓卖沽(P) → 平掉空头 → buy
空头持仓（positions.side='S'）则整体反过来。

时间挨得近的同向动作合并成一笔——他 14:12 卖购、14:17 买沽，
在他眼里是同一件事：掉头看空。

只输出**那一刻的时钟 + 方向**，数量价格在接口层截断。

序号（1 分钟 / 5 分钟两套）只在代码内部流动：5 分钟那套给图上的 B/S 三角，
1 分钟那套用来对齐真实成交时刻。

**不判他对错。**（2026-11-17 删掉了原来的"躲对了 / 卖飞了"判据）
那个判据拿「成交那一根的收盘价」和「当日收盘价」比——可主人可能**收盘前就平掉了**，
那样收盘价和这笔交易根本没有关系。用收盘价去判，等于假设他一定拿到收盘，
而那正是我们不知道的事。现在只给时刻和方向，对错交给她自己推（且只推由头，不下结论）。

**为什么不把序号发给她**：facts 的分 K 是 1 分钟的（240 根），图上的标记是 5 分钟的（48 根）。
说"第 26 根"，她会拿手上那 240 根去数，数到 09:56；2026-11-05 那期她就自己
推成了"13:06 那根"（5 分钟那组的起点）。时钟标签是唯一两边都对得上的锚，
而且她本来就在盯盘——知道"午后刚砸完那根"不需要谁告诉。

用法：
  python master_from_ledger.py --date 2026-11-04
"""

import argparse
import json
import sqlite3
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from intraday_grid import grid, m1_of_m5, time_of   # noqa: E402  两套网格的唯一换算处

sys.stdout.reconfigure(encoding="utf-8", errors="replace")   # 父进程按 utf-8 读

# 期权账本 2026-12 重构后挪进了 option_quant_platform；两个都找一遍，
# 让它在旧机器/旧盘上也能跑。路径写死过一次就出过这种问题（2026-12-18）。
_DB_CANDS = [
    Path(r'D:\deepseek_workspace\invest\option_quant_platform\期权账本\data\positions.db'),
    Path(r'D:\deepseek_workspace\invest\期权账本\data\positions.db'),
]
DB = next((_p for _p in _DB_CANDS if _p.exists()), _DB_CANDS[0])
OUT = Path(__file__).resolve().parents[1] / 'data'
MERGE_MINUTES = 0   # 不合并：他做了什么就是什么


def direction(cp: str, kind: str, pos_side: str) -> str:
    bullish = ((cp == 'C' and kind == 'open') or (cp == 'P' and kind == 'close'))
    if pos_side == 'S':
        bullish = not bullish
    return 'buy' if bullish else 'sell'


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument('--date', required=True)
    ap.add_argument('--db', default=str(DB))
    ap.add_argument('--merge-minutes', type=int, default=MERGE_MINUTES)
    ap.add_argument('--out', default='')
    a = ap.parse_args()

    db = Path(a.db)
    if not db.exists():
        raise SystemExit(f'账本不存在：{db}')

    con = sqlite3.connect(str(db))
    rows = list(con.execute(
        'select t.ts, t.kind, t.code, t.qty, t.price, p.cp, p.side, p.name '
        'from trades t left join positions p on p.code = t.code '
        'where substr(t.ts,1,10)=? order by t.ts', (a.date,)))
    con.close()

    acts = []
    for ts, kind, code, qty, price, cp, pos_side, name in rows:
        if not cp:
            continue
        acts.append({'ts': ts, 'dir': direction(cp, kind or '', pos_side or 'B'),
                     'kind': kind, 'cp': cp, 'code': code, 'name': name or code})

    # ── 第一步：同一秒、同一合约的两条记录 = 一个动作的两条腿 ──
    # 期权账本会把一笔操作拆成两条：多头持仓减 N、空头持仓减 N。
    # 2026-11-10 的 14:40 就是 "close P B 30张" + "close P S 30张"，
    # 业务上只是"平沽 30 张"一个动作。之前把它们当两个方向 → 判成"反向"整组丢掉，
    # 结果把她下午真实做过的动作全删了（那一天从 11 笔砍到 2 个，是错的）。
    # 方向取第一条腿（数据按 B 在前、S 在后写，B 是他主动的那一侧）。
    keyed = {}
    for x in acts:
        keyed.setdefault((x['ts'], x.get('code') or x.get('name')), []).append(x)
    legs = []
    for key in sorted(keyed):
        v = keyed[key]
        first = dict(v[0])
        first['n'] = len(v)
        legs.append(first)

    # ── 第二步：按 5 分钟 K 分组（2026-11-10 定）──
    # 同一根 K 里的动作：
    #   全部同向 → 合并成一个（时刻取组内最后一条，位置就是那根 K）
    #   出现反向 → 视为没有动作（同一根 K 里又买又卖，净零，投影出来没法讲）
    groups = {}
    for x in legs:
        g = grid(x['ts'])
        if g is None:
            continue
        m1, m5 = g
        groups.setdefault(m5, []).append({'ts': x['ts'], 'dir': x['dir'],
                                         'm1': m1, 'n': x.get('n', 1)})
    merged = []
    for m5 in sorted(groups):
        items = groups[m5]
        if len({i['dir'] for i in items}) > 1:
            continue
        last = items[-1]
        merged.append({'ts': last['ts'], 'dir': last['dir'], 'm1': last['m1'],
                       'm5': m5, 'n': sum(i['n'] for i in items)})

    # 序号两套都留（画图要 5 分钟、核对要 1 分钟），给她的文字**只取 5 分钟那根的时刻**。
    # 2026-11-10 定：讲他时的时间分辨率降到 5 分钟（10:42 → 10:45）——
    # 精确到分钟不是"凭印象看出来的"东西，而且 09:40 那种写法 TTS 会念成"零九四十"。
    # bar_m1 保留真实成交时刻，只用于核对与画图对齐；**不再用来判对错**（2026-11-17）。
    out = []
    for m in merged:
        _m1_txt = m1_of_m5(m['m5'])
        out.append({'bar_m1': m['m1'], 'bar_m5': m['m5'], 'time': time_of(_m1_txt),
                    'side': m['dir'], '_n': m['n']})

    dst = Path(a.out) if a.out else OUT / f'master_fills_{a.date}.json'
    dst.write_text(json.dumps([{k: v for k, v in o.items() if not k.startswith('_')}
                               for o in out], ensure_ascii=False, indent=2),
                   encoding='utf-8', newline='\n')

    print(f'[master] {a.date}  账本 {len(rows)} 笔 → 动作 {len(acts)} 个 → 合并后 {len(out)} 个')
    for o in out:
        print(f'   {o["time"]}  第 {o["bar_m5"]} 根 5 分钟（1 分钟第 {o["bar_m1"]} 根）  '
              f'{"买" if o["side"] == "buy" else "卖"}'
              + (f'（{o["_n"]} 笔合并）' if o['_n'] > 1 else ''))
    print(f'[master] → {dst.name}')


if __name__ == '__main__':
    main()
