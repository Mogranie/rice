"""跑一遍当前策略，输出"今天收盘后要挂的单"（JSON）。

给 run_daily 用：单子由程序决定，模型只负责解释。
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import engine as E  # noqa: E402

RICE = HERE.parent


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--src", default="", help="临时用某个策略文件（默认 current.py）")
    a = ap.parse_args()

    acc = json.loads((RICE / "trade" / "account.json").read_text(encoding="utf-8"))
    bars = [b for b in E.bars_from_cache(160) if b["date"] <= a.date]
    if not bars:
        raise SystemExit(f"日 K 里没有 {a.date}")

    acct = {
        "cash": float(acc["cash"]),
        "lots": int(acc["lots"]),
        "sellable": int(acc["lots"]),   # 明天能卖的就是今天收盘手上这些
        "avg_cost": acc.get("avg_cost"),
        "nav": float(acc["nav"]),
        "close": float(bars[-1]["close"]),
        # 这一步是**盘前**：为下一个交易日定底仓，此刻还没有任何盘中成交。
        # 显式给 clock 而不是靠"没有 clock 就默认盘前"——隐式默认在有人改
        # decide() 的默认值那天会静默变成"盘中"，那时候出的单是错的，还看不出来。
        "clock": {"session": 0, "minutes_left": 240},
        "lots_yesterday": int(acc["lots"]),
        "sold_today": 0,
        "bought_today": 0,
        "sold_avg_today": 0.0,
        "intraday": [],
    }
    src = (Path(a.src).read_text(encoding="utf-8") if a.src else E.load())
    try:
        orders = E.decide(src, bars, acct)
    except E.StrategyError as e:
        print(f"[strategy] ✗ {e}", file=sys.stderr)
        raise SystemExit(3)

    Path(a.out).write_text(json.dumps(orders, ensure_ascii=False, indent=2),
                           encoding="utf-8", newline="\n")
    print(f"[strategy] {a.date} 收盘定单 {len(orders)} 条（净值 {acct['nav']:,.2f}，"
          f"可卖 {acct['sellable']} 手）")
    for o in orders:
        if "cancel" in o:
            print(f"   撤单 {o['cancel']}")
        elif o.get("type") == "market":
            print(f"   {o['side']:4s} {o['lots']} 手 市价　{o.get('note', '')}")
        else:
            print(f"   {o['side']:4s} {o['lots']} 手 @ {o['price']:.3f}　{o.get('note', '')}")


if __name__ == "__main__":
    main()
