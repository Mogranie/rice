"""把账本导出成一张**结构化的表**给她看（`trade/ledger_view.json`）。

为什么不用自然语言流水：她要在 4~5 段话里准确报出"昨天哪档成交、昨天哪两档没成交、
明天三档各几手"，自然语言流水会让她靠猜；表就不会。

六块：
    account            现在什么样
    prev_session_orders 昨天为今天挂的（带 status / fill_time / fill_price）
    fills_today        今天成交了什么
    next_session_orders 今天为明天挂的（待成交）
    token_expenses     每天扣的那一块钱，逐条列
    reconcile          对账：上一笔现金 + 卖出 − 买入 − 手续费 − token == 现在现金

对账不平就**直接报错**——账都算不平，别拿它去写台词。
"""
from __future__ import annotations

import json
import sys
from datetime import date as _date
from datetime import datetime
from pathlib import Path

from matching import pair_orders      # 一笔成交只被一张单认领，逻辑只有那一份
from ledger import is_trading_day     # "这天开没开市"只有一份定义（日K缓存里有没有）

sys.stdout.reconfigure(encoding="utf-8", errors="replace")   # 父进程按 utf-8 读

HERE = Path(__file__).resolve().parent
PLANS = HERE / "plans"
ACCOUNT = HERE / "account.json"
RULES = HERE / "rules.json"
FILLS = HERE / "fills.jsonl"
OUT = HERE / "ledger_view.json"
PROG = HERE.parent / "video" / "data"        # program_orders_<date>.json 落在这里

START_NAV = 10_000.0

# 与 `run_daily.INTRADAY_FROM` 保持一致。
# 早于这天：单子是"收盘算死一批、次日撮合"，账里要有「昨单」「明单」两栏。
# 从这天起：统一接口，单子当天挂当天撤，那两栏不存在，直接不给。
INTRADAY_FROM = "2026-11-17"
LOT = 100


def _today_change(today: str, nav: float) -> float | None:
    """净值比**上一个交易日**变了多少。没有上一条记录就返回 None（第一天）。"""
    f = HERE / "nav_history.jsonl"
    if not f.exists():
        return None
    prev = None
    try:
        for line in f.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line:
                continue
            r = json.loads(line)
            if str(r.get("date") or "") < today:
                prev = float(r.get("nav") or 0)
    except Exception:
        return None
    return round(nav - prev, 2) if prev is not None else None


def _unrealized(acc: dict) -> float | None:
    """持仓浮盈浮亏 = (现价 − 成本) × 股数。空仓返回 None。"""
    lots = int(acc.get("lots") or 0)
    cost = acc.get("avg_cost")
    if not lots or cost is None:
        return None
    return round((float(acc.get("last_price") or 0) - float(cost)) * lots * LOT, 2)


def load(p: Path, default=None):
    try:
        return json.loads(p.read_text(encoding="utf-8")) if p.exists() else default
    except Exception:
        return default


def read_fills() -> list:
    if not FILLS.exists():
        return []
    return [json.loads(x) for x in FILLS.read_text(encoding="utf-8").splitlines() if x.strip()]


def order_row(o: dict, placed_for: str, status: str, fill: dict | None) -> dict:
    return {
        "placed_for": placed_for,
        "side": o.get("side"),
        "price": round(float(o.get("price") or 0), 4),
        "qty": int(o.get("lots") or 0) * LOT,
        "lots": int(o.get("lots") or 0),
        # 只留结论，不留细节：成交的时刻/价格/手数全在 fills_today 里，别存两份
        "status": status,                       # filled / unfilled / pending
    }


def next_session(today: str) -> list:
    """今天为明天挂的单。

    **已锁定的计划优先**（历史期重出时那份是权威）；没有就用程序刚算出来的那份。
    顺序是有原因的：run_daily 在 `lock-plan` 之前就要把账给她看（她要照抄明天的单），
    那时 `plans/<today>.json` 还不存在，盘上只有 `video/data/program_orders_<today>.json`。
    """
    p = PLANS / f"{today}.json"
    if p.exists():
        return list(((load(p, {}) or {}).get("plan") or {}).get("orders") or [])
    prog = load(PROG / f"program_orders_{today}.json", None)
    return list(prog) if isinstance(prog, list) else []


def main() -> None:
    rules = load(RULES, {}) or {}
    acc = load(ACCOUNT, {}) or {}
    fills = read_fills()
    plans = sorted(p.stem for p in PLANS.glob("*.json") if not p.name.startswith("_"))

    today = str(acc.get("trading_date") or (plans[-1] if plans else ""))
    prev = next((p for p in reversed(plans) if p < today), "")
    nxt_hint = ""                                # 明天还没定，next 用今天这份

    # ── fills_today ──
    # 只给她念得上的字段：时刻、方向、手数、挂单价、成交价。
    # `fee` / `amount` / `lots_after` / `cash_after` 全部砍掉——数据里有她就会念，
    # "手续费一毛"这种话对片子没有任何用；对账用原始 `fills`，不依赖这份视图。
    _FILL_KEEP = ("date", "time", "side", "lots", "order_price", "fill_price")
    fills_today = [{**{k: f[k] for k in _FILL_KEEP if k in f},
                    "qty": int(f.get("lots") or 0) * LOT}
                   for f in fills if f.get("date") == today]

    # ── 昨天为今天挂的：status 由成交记录推出来（一笔成交只被一张单认领）──
    prev_plan = (load(PLANS / f"{prev}.json", {}) or {}).get("plan", {}) if prev else {}
    prev_orders = [order_row(o, today, "filled" if f else "unfilled", f)
                   for o, f in pair_orders(prev_plan.get("orders") or [], fills_today)]

    # ── 今天为明天挂的：锁定过的计划，或程序刚算出来的那份 ──
    next_orders = [order_row(o, "next", "pending", None) for o in next_session(today)]

    # ── token：每天一块钱，从 11-03 起逐日列 ──
    token_expenses, d = [], _date(2026, 11, 3)
    # ── token：**按自然日逐条列**，交易日 1 元、非交易日 0.5 元 ──
    # 以前这里从 11-03 起每天都按 1 元算，11-09 一跑就对不上（周末没跑、也没按半价算）。
    # 现在金额也区分开，和账本实际扣的对得上。
    token_expenses, d = [], _date(2026, 11, 3)
    _hi = float(rules.get("daily_cost", 1.0))
    _lo = float(rules.get("offday_cost", 0.5))
    while str(d) <= today:
        token_expenses.append({"date": str(d),
                               "amount": _hi if is_trading_day(str(d)) else _lo})
        d = _date.fromordinal(d.toordinal() + 1)
    # 只保留到"已被扣过"的那天（cost_deducted_for 之前含当天）
    deducted = str(acc.get("cost_deducted_for") or today)
    token_expenses = [x for x in token_expenses if x["date"] <= deducted]

    # ── 对账：现金必须能一步步推出来 ──
    cash = float(acc.get("cash", 0))
    delta = 0.0
    for f in fills:
        amt = float(f.get("amount") or 0)
        fee = float(f.get("fee") or 0)
        delta += amt - fee if f.get("side") == "sell" else -(amt + fee)
    token_sum = round(sum(x["amount"] for x in token_expenses), 2)
    # 对账用**实际已付**（`costs_paid` 是账本自己记的真值），不是列表求和——
    # 列表是给人看的逐日清单，真值以账本为准。两者不一致就提示一句。
    paid = round(float(acc.get("costs_paid") or token_sum), 2)
    if abs(paid - token_sum) > 0.005:
        print(f"   ⚠ 逐日清单合计 {token_sum:.2f}、实际已付 {paid:.2f}"
              "（非交易日扣过费？以账本为准）")
    expected = round(START_NAV + delta - paid, 2)
    reconcile = {
        # 现金怎么一步步变过来的：本金 + 成交 − 手续费 − token == 现在现金
        "start_cash": START_NAV,
        "cash_from_fills": round(delta, 2),
        "cash_from_token": -paid,
        "expected_cash": expected,
        "actual_cash": round(cash, 2),
        "diff": round(cash - expected, 2),
    }

    # ── 今天的挂单日志（2026-11-17 起）──
    # 统一接口之后她的动作是"挂单 / 撤单"，成交只是其中一部分。
    # 所以这里给的是**逐笔清单**，不是汇总：几点、买卖、几手、什么价、结局是什么。
    # 一张没成交的单也是她那天真正做过的事——旧口径只记成交，等于把动作砍掉一半。
    log_p = HERE / "orders_today.json"
    olog = load(log_p, {}) or {}
    if str(olog.get("date") or "") != today:
        olog = {}                      # 不是今天的就别拿出来说（跨日会误导）
    orders_today = {
        "counts": olog.get("counts") or {"placed": 0, "cancelled": 0, "filled": 0,
                                         "rejected": 0, "expired": 0},
        "orders": olog.get("orders") or [],
    }

    view = {
        "date": today,
        "account": {"cash": round(cash, 2), "position_qty": int(acc.get("lots", 0)) * LOT,
                    "position_lots": int(acc.get("lots", 0)),
                    "latest": float(acc.get("last_price") or 0),
                    "nav": float(acc.get("nav") or 0),
                    "cumulative": round(float(acc.get("nav") or 0) - START_NAV, 2),
                    # **今天到底亏了多少**（2026-12-07 加）。
                    # 原来只给 nav 和累计，她得自己记着昨天是多少才能算出今天的变化——
                    # 于是"一单没挂"的日子她只说"空转了一天"，骑着一整根跌也不知道疼。
                    # 现在直接把两个数端给她：净值比上个交易日变了多少、持仓浮盈浮亏多少。
                    "today_change": _today_change(today, float(acc.get("nav") or 0)),
                    "unrealized": _unrealized(acc)},
        "orders_today": orders_today,
        # 下面两张表**只对历史期有意义**：统一接口之后，单子当天挂当天撤、日终作废，
        # 既没有"上个交易日留给今天的单"，也没有"今天定给明天的单"。
        # 新期直接不给，免得她对着两个不存在的概念说话（2026-11-17 定）。
        "prev_session_orders": prev_orders if today < INTRADAY_FROM else [],
        "fills_today": fills_today,
        "next_session_orders": next_orders if today < INTRADAY_FROM else [],
        "token_expenses": token_expenses,
        "reconcile": reconcile,
    }
    OUT.write_text(json.dumps(view, ensure_ascii=False, indent=2), encoding="utf-8", newline="\n")
    _c = orders_today["counts"]
    print(f"[ledger_view] {today}｜现金 {cash:.2f}｜对账差 {reconcile['diff']:+.2f}"
          f"｜挂{_c.get('placed', 0)}撤{_c.get('cancelled', 0)}成{len(fills_today)}")
    if abs(reconcile["diff"]) > 0.02:
        raise SystemExit(f"✗ 账不平：应 {expected:.2f}、实 {cash:.2f}、差 {reconcile['diff']:+.2f}"
                         "——先在账本里查清楚，别拿它写台词")


if __name__ == "__main__":
    main()
