"""按当日分钟 K 回放挂单：影线触及即成交。

挂单流交易者一天可以同时挂买单和卖单（上方减仓、下方接跌，或反过来）。
回放逐根遍历分钟 K，对每根检查所有未成交挂单：

    买单：bar.low  <= 挂单价   → 成交
    卖单：bar.high >= 挂单价   → 成交

成交价 = 挂单价（不吃滑点、不要求穿透）。
同一根 K 内多个挂单同时被触及 → 按「离该根开盘价的距离」由近到远依次成交
（价格通常先走最近的那个方向；这是同根内唯一可辩护的确定性规则）。

每条成交前都过 ledger.check_order——T+1 额度、现金、单日仓位上限全部由账本强制。

用法：
  python replay.py --date 2026-11-03 --plan plans/2026-11-03.json \
                   --bars ../video/data/588000_m1_2026-11-03.json [--dry-run]
"""

import argparse
import copy
import json
from pathlib import Path

import ledger as L

HERE = Path(__file__).resolve().parent


def load_bars(p: Path):
    rows = json.loads(p.read_text(encoding="utf-8"))
    out = []
    for r in rows:
        out.append({
            "dt": r["dt"],
            "open": float(r["open"]),
            "high": float(r["high"]),
            "low": float(r["low"]),
            "close": float(r["close"]),
        })
    out.sort(key=lambda x: x["dt"])
    return out


def ensure_day(acc: dict, date: str):
    """账本若还停在上一个交易日，先开盘。"""
    if acc.get("trading_date") != date:
        acc["trading_date"] = date
        acc["lots_yesterday"] = acc["lots"]
        acc["lots_open"] = acc["lots"]
        acc["sold_today"] = 0
        return True
    return False


def replay(date: str, plan: dict, bars: list, acc: dict, rules: dict, dry: bool):
    # lock-plan 存的是 {"date","hash","locked_at","plan":{"orders":[...]}}，
    # 裸计划则是 {"orders":[...]}。两种都认。
    orders = plan.get("orders") or (plan.get("plan") or {}).get("orders") or []
    pending = []
    for i, o in enumerate(orders):
        pending.append({
            "idx": i,
            "side": o["side"],
            "price": round(float(o["price"]), 4),
            "lots": int(o["lots"]),
            "note": o.get("note", ""),
        })

    cap_orders = rules.get("max_orders_per_day")
    if cap_orders is not None and len(orders) > int(cap_orders):
        raise SystemExit(
            f"挂单条数超限：{len(orders)} 条，她给自己定的是每天最多 {cap_orders} 条。"
            "要放宽得由她自己改 rules.json。")

    fills, missed = [], []

    for bar in bars:
        t = bar["dt"][11:16]
        hit = []
        for o in pending:
            if o["side"] == "buy" and bar["low"] <= o["price"]:
                hit.append(o)
            elif o["side"] == "sell" and bar["high"] >= o["price"]:
                hit.append(o)
        if not hit:
            continue
        hit.sort(key=lambda o: abs(o["price"] - bar["open"]))

        for o in hit:
            if o not in pending:
                continue
            # 限价单在更优价成交：买单取挂单价与开盘价的较小者，卖单取较大者。
            # 挂在 1.230、市场开在 1.216 → 成交 1.216，不是 1.230。
            if o["side"] == "buy":
                fill = min(o["price"], bar["open"])
            else:
                fill = max(o["price"], bar["open"])
            fill = round(float(fill), 4)
            try:
                L.check_order(acc, rules, o["side"], o["lots"], fill)
            except L.HardRuleError as e:
                fills.append({"time": t, "status": "rejected", **o, "reason": str(e)})
                pending.remove(o)
                continue
            # 在第一根 K 上按开盘价成交 = 开盘集合竞价成交，时间记 09:30
            t_fill = "09:30" if (t == bars[0]["dt"][11:16] and abs(fill - bar["open"]) < 1e-9) else t
            rec = L.execute(acc, rules, o["side"], o["lots"], o["price"], t_fill,
                            write_fill=not dry, fill_price=fill)
            fills.append({"time": t_fill, "status": "filled", **o,
                          "fill_price": rec["fill_price"], "fee": rec["fee"],
                          "lots_after": rec["lots_after"], "cash_after": rec["cash_after"]})
            pending.remove(o)

    missed = pending
    return fills, missed


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", required=True)
    ap.add_argument("--plan", required=True)
    ap.add_argument("--bars", required=True)
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()

    acc = L.default_state(L.load(L.ACCOUNT))
    rules = L.load(L.RULES)
    plan = json.loads(Path(a.plan).read_text(encoding="utf-8"))
    bars = load_bars(Path(a.bars))

    # 同一天只回放一次：重复跑会把同一批成交记两遍
    if not a.dry_run and L.FILLS.exists():
        done = [json.loads(x) for x in L.FILLS.read_text(encoding="utf-8").splitlines() if x.strip()]
        if any(r.get("date") == a.date for r in done):
            raise SystemExit(f"{a.date} 已经有成交记录，拒绝重复回放。"
                             "要重跑请先清空 fills.jsonl 并把账户状态退回该日之前。")

    if L.RULES.exists():
        rules = json.loads(L.RULES.read_text(encoding="utf-8"))
    # 单日仓位变动上限归她的策略管（写在 strategy/current.py 里、可回测），回放不再过问。
    # 回放只认 T+1、现金、整数手——这几条不是她能改的。

    opened = ensure_day(acc, a.date)
    if opened:
        print(f"开盘 {a.date}｜昨仓 {acc['lots_yesterday']} 手｜净值 {acc['nav']:.2f}")

    fills, missed = replay(a.date, plan, bars, acc, rules, a.dry_run)

    # 计划有两种存法：锁定的 {"date","hash","plan":{"orders":[…]}} 和裸的 {"orders":[…]}。
    # 只读顶层那一种会打印"挂单 0 条"，而实际上成交了三笔——排查时最误导人的就是这种。
    _n = len(plan.get("orders") or (plan.get("plan") or {}).get("orders") or [])
    print(f"\n回放 {a.date}｜{len(bars)} 根分钟 K｜挂单 {_n} 条")
    for f in fills:
        if f["status"] == "filled":
            print(f"  {f['time']}  {f['side']:<4} {f['lots']:>3} 手 @ {f['price']:.3f}"
                  f"  → 成交 {f['fill_price']:.3f}｜费 {f['fee']:.2f}"
                  f"｜余 {f['lots_after']} 手 / {f['cash_after']:.2f}")
        else:
            print(f"  {f['time']}  {f['side']:<4} {f['lots']:>3} 手 @ {f['price']:.3f}"
                  f"  → 拒单：{f['reason']}")
    for m in missed:
        print(f"  ——     {m['side']:<4} {m['lots']:>3} 手 @ {m['price']:.3f}  → 未触及")

    print(f"\n收盘｜{acc['lots']} 手｜现金 {acc['cash']:.2f}｜净值 {acc['nav']:.2f}"
          f"｜今日已卖 {acc['sold_today']} 手")

    if a.dry_run:
        print("（dry-run，未写账）")
    else:
        L.save(L.ACCOUNT, acc)


if __name__ == "__main__":
    main()
