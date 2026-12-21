"""生成她的记忆文件 trade/journal.md。

这份文件是**她的**记忆，会被注入她的上下文——所以里面不能有任何操作层的字样。
新会话从它开始，长会话每天刷新它。

内容：现在、最近成交、最近几天的计划与结果、她给自己定的规矩。

用法：
  python journal.py            # 写 trade/journal.md
  python journal.py --days 7   # 计划回看天数
"""

import argparse
import json
from datetime import datetime, timezone, timedelta
from pathlib import Path

HERE = Path(__file__).resolve().parent
ACCOUNT = HERE / "account.json"
RULES = HERE / "rules.json"
FILLS = HERE / "fills.jsonl"
PLANS = HERE / "plans"
OUT = HERE / "journal.md"

CN = timezone(timedelta(hours=8))
START_NAV = 10000.0


def load_json(p: Path, default=None):
    if not p.exists():
        return default
    return json.loads(p.read_text(encoding="utf-8"))


def read_fills():
    if not FILLS.exists():
        return []
    out = []
    for line in FILLS.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line:
            out.append(json.loads(line))
    return out


def fmt_fill(f: dict) -> str:
    arrow = "买" if f["side"] == "buy" else "卖"
    # 报**成交价**，不是挂单价：限价单在更优价成交（1.230 挂的，开盘 1.216 → 成交 1.216），
    # 报挂单价等于在记忆里给她记了个没发生过的价。
    px = float(f.get("fill_price") or f["order_price"])
    return (f"{f['date']} {f['time']}  {arrow} {f['lots']} 手 "
            f"@ {px:.3f}　费 {f['fee']:.2f}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--days", type=int, default=5)
    a = ap.parse_args()

    acc = load_json(ACCOUNT, {}) or {}
    rules = load_json(RULES, {}) or {}
    fills = read_fills()

    lot_size = int(rules.get("lot_size", 100))
    lots = int(acc.get("lots", 0))
    cash = float(acc.get("cash", 0))
    nav = float(acc.get("nav", cash))
    last_price = float(acc.get("last_price", 0))

    L = []
    stamp = datetime.now(CN).strftime("%Y-%m-%d %H:%M")
    L.append("# 我的账")
    L.append("")
    L.append(f"> 更新于 {stamp}")
    L.append("")

    # ---- 现在 ----
    L.append("## 现在")
    L.append("")
    L.append(f"- 手上 **{lots} 手**（{lots * lot_size} 股），现金 **{cash:.2f} 元**")
    if last_price:
        L.append(f"- 最新价 {last_price:.3f}，净值 **{nav:.2f} 元**")
    else:
        L.append(f"- 净值 **{nav:.2f} 元**")
    diff = nav - START_NAV
    L.append(f"- 从接手时的一万块算起，累计 **{diff:+.2f} 元**"
             f"（{(diff / START_NAV * 100):+.2f}%）")
    L.append(f"- 距离一百万，差 **{1000000 - nav:.2f} 元**")
    L.append("")

    # ---- 全部成交（她要看完整记录，不是最近十笔） ----
    L.append(f"## 我一共成交过 {len(fills)} 笔（最新的在上面）")
    L.append("")
    if fills:
        for f in fills[::-1]:
            L.append(f"- {fmt_fill(f)}")
    else:
        L.append("- 还没有成交。")
    L.append("")

    # ---- 策略改过几次 ----
    slog = HERE.parent / "strategy" / "changelog.md"
    L.append("## 我的交易策略改过几次")
    L.append("")
    if slog.exists():
        body = slog.read_text(encoding="utf-8").strip()
        L.append(body if body else "- 还没改过。")
    else:
        L.append("- 还没有策略，也没改过。")
    L.append("")

    # ---- 最近几天的计划与结果 ----
    L.append(f"## 最近 {a.days} 天：我定了什么，结果如何")
    L.append("")
    plan_files = sorted(PLANS.glob("*.json"), reverse=True) if PLANS.exists() else []
    plan_files = [p for p in plan_files if not p.name.startswith("_")][: a.days]
    if plan_files:
        for p in plan_files:
            rec = load_json(p, {}) or {}
            date = rec.get("date") or p.stem
            plan = rec.get("plan", {}) or {}
            orders = plan.get("orders", [])
            L.append(f"### {date}")
            if plan.get("approach"):
                L.append(f"- 我留给明天的一句话：{plan['approach']}")
            if orders:
                L.append("- 我定的：")
                for o in orders:
                    arrow = "买" if o.get("side") == "buy" else "卖"
                    L.append(f"  - {float(o.get('price', 0)):.3f} {arrow} {o.get('lots')} 手"
                             + (f"（{o['note']}）" if o.get("note") else ""))
            else:
                L.append("- 我定的：没挂单，今天不动。")
            # 计划在 D 收盘时定下，成交发生在**下一个有成交的交易日**，不是 D 本身
            fill_dates = sorted({f.get("date") for f in fills if f.get("date")})
            nxt = next((x for x in fill_dates if x > date), None)
            day_fills = [f for f in fills if f.get("date") == nxt] if nxt else []
            if day_fills:
                L.append(f"- 实际成交（{nxt}）：")
                for f in day_fills:
                    L.append(f"  - {f['time']} {fmt_fill(f).split('  ', 1)[1]}")
            else:
                L.append("- 实际成交：还没有记录。")
            L.append("")
    else:
        L.append("- 还没有留下过计划。")
        L.append("")

    # ---- 规矩 ----
    L.append("## 规矩")
    L.append("")
    L.append("不能改的：")
    L.append("- 只做科创 50（588000），别的都不碰")
    L.append("- 当天能卖的手数，不超过昨天收盘时手上的手数")
    L.append("- 开盘前把单挂好，成交就成交在挂的那个价上")
    L.append("")
    cap = rules.get("max_daily_position_change_pct")
    size = rules.get("order_size_pct")
    maxord = rules.get("max_orders_per_day")
    why = rules.get("_style_why")

    cost = float(rules.get("daily_cost") or 0)
    paid = float(acc.get("costs_paid") or 0)
    if cost:
        L.append(f"- 每天要花掉 **{cost:.2f} 元** 才活得下去（已经付了 {paid:.2f}）")
    L.append("我自己定的：")
    if cap is None:
        # 2026-11-05 起这三个数不再写死在 rules.json 里：单多大、挂几张、能动多少，
        # 全部由她自己的策略程序表达（可回测、可改）。所以这里不该说"还没定"。
        L.append("- 一天能动多少：这一条写在我的程序里，按回测调，不另立一个数。")
    else:
        L.append(f"- 一天能动多少：净值的 **{cap}%**，相对开盘时的仓位算")
    if size is not None:
        L.append(f"- 每一笔挂单多大：净值的 **{size}%**")
    if maxord is not None:
        L.append(f"- 一天最多挂几张单：**{maxord}** 张")
    if why:
        L.append(f"- 我当时是这么想的：{why}")
    L.append("")

    # ---- 改过的规矩 ----
    hist = HERE / "rules_history.jsonl"
    if hist.exists():
        rows = [json.loads(x) for x in hist.read_text(encoding="utf-8").splitlines() if x.strip()]
        if rows:
            L.append("## 我改过规矩")
            L.append("")
            for r in rows[-3:][::-1]:
                parts = []
                for k, v in r.get("after", {}).items():
                    if r.get("before", {}).get(k) != v:
                        parts.append(f"{k} {r['before'].get(k)}→{v}")
                L.append(f"- {r.get('date','')}：{'；'.join(parts)}")
                if r.get("why"):
                    L.append(f"  - 因为：{r['why']}")
            L.append("")

    OUT.write_text("\n".join(L) + "\n", encoding="utf-8", newline="\n")
    print(f"written {OUT}  ({len(L)} 行)")


if __name__ == "__main__":
    main()
