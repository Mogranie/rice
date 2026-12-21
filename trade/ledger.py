"""白饭计划 · 账户账本（只做硬规则）

硬规则（代码强制，绕不过）：
  1. 只做白名单标的（科创50）
  2. T+1：当日累计卖出手数 ≤ 昨日收盘持仓手数
    4. 撮合价 = 挂单价：开盘前挂条件单，成交在挂单价上，不吃滑点也不要求穿透
     成交判定 = 当日任一分钟 K 的影线触及挂单价
  5. 佣金万分之 0.5，单笔最低 0.1，买卖都收

风格（仓位粒度、触发条件、加减仓逻辑）不在这里——留给接手项目的 LLM。

用法：
  python ledger.py status
  python ledger.py newday --date 2026-11-04
  python ledger.py order --side buy  --lots 8 --price 1.198 --time 14:52
  python ledger.py order --side sell --lots 8 --price 1.215 --time 09:36
  python ledger.py mark --close 1.215
  python ledger.py lock-plan --date 2026-11-04 --file plan.json
"""

import argparse
import hashlib
import json
import sys
from datetime import date as _date
from datetime import datetime, timezone, timedelta
from pathlib import Path

HERE = Path(__file__).resolve().parent
ACCOUNT = HERE / "account.json"
RULES = HERE / "rules.json"
FILLS = HERE / "fills.jsonl"
PLANS = HERE / "plans"
DATA = HERE.parent / "video" / "data"      # 日 K 缓存（判断"这天开没开市"）

CN = timezone(timedelta(hours=8))


def now() -> str:
    return datetime.now(CN).strftime("%Y-%m-%dT%H:%M:%S")


def is_trading_day(date: str) -> bool:
    """这一天开过市吗——日 K 缓存里有这一根，就是开过。

    不用节假日表：缓存是行情自己记下来的事实，调休、临时休市都能自动跟上。
    **缓存里没有就是没有**：`run_daily` 会先用 `ensure_daily` 把当天补进缓存
    （当天 1 分钟数据合成），所以走到扣费那一步时，交易日必定已经有一根。
    """
    for p in DATA.glob("588000_daily_*.json"):
        try:
            rows = json.loads(p.read_text(encoding="utf-8"))
        except Exception:
            continue
        if any(str(r.get("date")) == date for r in rows):
            return True
    return False


def load(p: Path) -> dict:
    return json.loads(p.read_text(encoding="utf-8"))


def save(p: Path, d: dict) -> None:
    p.write_text(json.dumps(d, ensure_ascii=False, indent=2), encoding="utf-8", newline="\n")


class HardRuleError(Exception):
    pass


def default_state(acc: dict) -> dict:
    acc.setdefault("trading_date", "")
    acc.setdefault("lots_open", acc["lots"])
    acc.setdefault("sold_today", 0)
    acc.setdefault("lots_yesterday", acc["lots"])
    # 今日卖出**总金额**。`sold_avg_today = sold_amt_today / sold_today`。
    #
    # 为什么要落盘（2026-11-16 补）：日内做 T 的唯一正确参照系是"今天的加权卖出均价"——
    # 买回价比它低才算 T。原来这个数只在 `intraday_live.py` 的进程内存里累加，
    # **盘中一旦重启就归零**，策略会以为"今天没卖过"，于是可能高价买回，
    # 而且不报错、账也对得上（现金和持仓都是对的，错的是那个判断依据）。
    acc.setdefault("sold_amt_today", 0.0)
    acc.setdefault("bought_today", 0)
    return acc


def lots_for_pct(nav: float, price: float, pct: float, lot_size: int) -> int:
    """按净值百分比换算手数，向下取整。她定的是比例，落单时才变成手数。"""
    if price <= 0 or lot_size <= 0 or nav <= 0:
        return 0
    return int((nav * pct / 100.0) // (price * lot_size))


def check_order(acc: dict, rules: dict, side: str, lots: int, price: float) -> None:
    if rules.get("symbol") != acc.get("symbol"):
        raise HardRuleError(f"标的不在白名单：{acc.get('symbol')} vs {rules.get('symbol')}")
    if side not in ("buy", "sell"):
        raise HardRuleError(f"方向非法：{side}")
    if not isinstance(lots, int) or lots <= 0:
        raise HardRuleError(f"手数必须是正整数：{lots}")

    lot_size = int(rules["lot_size"])

    # ---- 硬规则 2：T+1 ----
    if side == "sell":
        sellable = int(acc["lots_yesterday"]) - int(acc["sold_today"])
        if lots > sellable:
            raise HardRuleError(
                f"违反 T+1：今日可卖 {sellable} 手（昨仓 {acc['lots_yesterday']} − 今日已卖 {acc['sold_today']}），"
                f"委托卖出 {lots} 手"
            )
        if lots > int(acc["lots"]):
            raise HardRuleError(f"持仓不足：持有 {acc['lots']} 手，委托卖出 {lots} 手")

    # 单日仓位变动上限不在这里卡：那是她自己的风控，写在 strategy/current.py 里，
    # 由回测验证。账本只管白名单、T+1、现金、整数手——这几条不是她能改的。

    # ---- 资金 ----
    if side == "buy":
        cost = lots * lot_size * (float(price) + float(rules["slippage"]))
        fee = max(cost * float(rules["commission_rate"]), float(rules["commission_min"]))
        if cost + fee > float(acc["cash"]) + 1e-9:
            raise HardRuleError(f"现金不足：需 {cost + fee:.2f}，有 {acc['cash']:.2f}")


def execute(acc: dict, rules: dict, side: str, lots: int, price: float, tm: str,
            write_fill: bool = True, fill_price: float = None) -> dict:
    lot_size = int(rules["lot_size"])
    slip = float(rules["slippage"])
    # 限价单可能在更优价成交（买单挂在开盘价之上时，实际成交在开盘价）
    base = float(fill_price if fill_price is not None else price)
    fill = base + slip if side == "buy" else base - slip
    amount = lots * lot_size * fill
    fee = max(amount * float(rules["commission_rate"]), float(rules["commission_min"]))

    if side == "buy":
        # 成本价是加权平均。之前没人维护这个字段，卖出一次之后整份账本就没有 avg_cost 了——
        # 下游（日 K 的成本线、她的 facts）全部失效。
        old_lots = int(acc["lots"])
        old_cost = float(acc.get("avg_cost") or 0)
        acc["cash"] = round(float(acc["cash"]) - amount - fee, 2)
        acc["lots"] = old_lots + lots
        acc["avg_cost"] = round(
            (old_cost * old_lots + fill * lots) / max(1, old_lots + lots), 4)
    else:
        acc["cash"] = round(float(acc["cash"]) + amount - fee, 2)
        acc["lots"] = int(acc["lots"]) - lots
        acc["sold_today"] = int(acc["sold_today"]) + lots
        # 今日卖出总金额：`sold_avg_today` 的分子。必须逐笔累加并落盘，
        # 否则盘中重启后这个数归零，策略会以为"今天没卖过"（见 default_state 的注释）。
        acc["sold_amt_today"] = round(float(acc.get("sold_amt_today") or 0.0) + amount, 4)
        if int(acc["lots"]) == 0:
            acc["avg_cost"] = None      # 清仓才归零；还有仓位就一直保留成本

    acc["nav"] = round(float(acc["cash"]) + acc["lots"] * lot_size * float(acc["last_price"]), 2)
    acc["updated"] = now()

    rec = {
        "date": acc["trading_date"] or now()[:10],
        "time": tm,
        "side": side,
        "lots": lots,
        "order_price": round(float(price), 4),
        "fill_price": round(fill, 4),
        "amount": round(amount, 2),
        "fee": round(fee, 2),
        "lots_after": acc["lots"],
        "cash_after": acc["cash"],
    }
    if write_fill:
        with FILLS.open("a", encoding="utf-8", newline="\n") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    return rec


def cmd_status(acc: dict, rules: dict) -> None:
    lot_size = int(rules["lot_size"])
    cap = rules.get("max_daily_position_change_pct")
    print(f"标的        {acc['symbol_name']} ({acc['symbol']})")
    print(f"交易日      {acc.get('trading_date') or '未开盘'}")
    print(f"持仓        {acc['lots']} 手  （昨仓 {acc['lots_yesterday']}，今日已卖 {acc['sold_today']}）")
    print(f"现金        {acc['cash']:.2f}")
    print(f"最新价      {acc['last_price']}")
    print(f"净值        {acc['nav']:.2f}")
    print(f"仓位        {acc['lots'] * lot_size * acc['last_price'] / acc['nav'] * 100:.2f}%")
    print(f"单日变动上限 {'未设置（风格待定）' if cap is None else str(cap) + '%'}")


def main() -> None:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)

    sub.add_parser("status")

    p = sub.add_parser("newday")
    p.add_argument("--date", required=True)

    p = sub.add_parser("order")
    p.add_argument("--side", required=True, choices=["buy", "sell"])
    p.add_argument("--lots", required=True, type=int)
    p.add_argument("--price", required=True, type=float)
    p.add_argument("--time", default="")
    p.add_argument("--dry-run", action="store_true")

    p = sub.add_parser("mark")
    p.add_argument("--close", required=True, type=float)

    p = sub.add_parser("lock-plan")
    p.add_argument("--date", required=True)
    p.add_argument("--file", required=True)

    a = ap.parse_args()

    if not ACCOUNT.exists():
        raise SystemExit("account.json 不存在，先 init")
    acc = default_state(load(ACCOUNT))
    rules = load(RULES)

    if a.cmd == "status":
        cmd_status(acc, rules)
        return

    if a.cmd == "newday":
        # 同一天重跑不能重置昨仓——否则"今天买的"会被算成"昨天就有的"，
        # T+1 当场作废（2026-11-04 sellable_lots 被写成 4 就是这么来的）
        if acc.get("trading_date") == a.date:
            print(f"新交易日 {a.date} 已登记过（昨仓 {acc.get('lots_yesterday')} 手），跳过重置")
            return
        acc["trading_date"] = a.date
        acc["lots_yesterday"] = acc["lots"]
        acc["lots_open"] = acc["lots"]
        acc["sold_today"] = 0
        # 今日做 T 的三个状态量必须跟着重置，否则跨日会把昨天的卖出均价带进今天。
        acc["sold_amt_today"] = 0.0
        acc["bought_today"] = 0
        # 每天的开销：交易日 1 元，非交易日 0.5 元（2026-11-06 定）。
        # **按自然日补扣**：从上次扣费日的次日起逐日算到今天。
        # 为什么不是"只扣今天"：`run_daily` 周末被阀门挡住不跑，扣费就不会发生——
        # 而她要的是"每个自然日都扣"（周末她也在运转）。所以周一那次 newday
        # 要一口气把上周六、周日补上，否则 `costs_paid` 永远落后于日历。
        # 判据是"日 K 缓存里有没有这一天"——行情记下来的事实，调休、临时休市都跟得上。
        if acc.get("cost_deducted_for") == a.date:
            cost = 0.0
        else:
            lo = float(rules.get("offday_cost") or 0)
            hi = float(rules.get("daily_cost") or 0)
            _last = str(acc.get("cost_deducted_for") or "")
            try:
                d = _date.fromisoformat(_last) if _last else _date.fromisoformat(a.date)
                if _last:
                    d += timedelta(days=1)
                end = _date.fromisoformat(a.date)
                cost, days = 0.0, 0
                while d <= end:
                    cost += hi if is_trading_day(str(d)) else lo
                    days += 1
                    d += timedelta(days=1)
            except ValueError:
                cost, days = (hi if is_trading_day(a.date) else lo), 1
            cost = round(cost, 2)
        if cost:
            acc["cash"] = round(float(acc["cash"]) - cost, 2)
            acc["costs_paid"] = round(float(acc.get("costs_paid", 0)) + cost, 2)
            acc["cost_deducted_for"] = a.date
            # 记下"这一次扣了多少、跨了几天"：片头那句"这三天又烧掉 2 元 token"就是它。
            # 只说金额不说天数，观众不知道那 2 元是几天花掉的（2026-11-09 修）。
            acc["cost_last_charge"] = cost
            acc["cost_last_days"] = days
            acc["nav"] = round(float(acc["cash"]) + acc["lots"]
                               * int(rules["lot_size"]) * float(acc["last_price"]), 2)
        acc["updated"] = now()
        save(ACCOUNT, acc)
        msg = f"新交易日 {a.date}｜昨仓 {acc['lots']} 手｜净值 {acc['nav']:.2f}"
        if cost:
            msg += f"｜扣当日开销 {cost:.2f}，累计已付 {acc.get('costs_paid', 0):.2f}"
        print(msg)
        return

    if a.cmd == "order":
        try:
            check_order(acc, rules, a.side, a.lots, a.price)
        except HardRuleError as e:
            print(f"拒单：{e}", file=sys.stderr)
            sys.exit(2)
        if a.dry_run:
            print("校验通过（dry-run，未写账）")
            return
        rec = execute(acc, rules, a.side, a.lots, a.price, a.time)
        save(ACCOUNT, acc)
        print(json.dumps(rec, ensure_ascii=False))
        return

    if a.cmd == "mark":
        acc["last_price"] = a.close
        acc["nav"] = round(float(acc["cash"]) + acc["lots"] * int(rules["lot_size"]) * a.close, 2)
        acc["updated"] = now()
        save(ACCOUNT, acc)
        print(f"收盘 {a.close}｜净值 {acc['nav']:.2f}")
        return

    if a.cmd == "lock-plan":
        PLANS.mkdir(exist_ok=True)
        body = json.loads(Path(a.file).read_text(encoding="utf-8"))
        # 锁定前逐单过一遍硬规则。之前这里只有 sha256，一张"卖超过可卖手数"的单
        # 会被照锁，等第二天回放才被静默拒掉——而片子已经按这张不存在的单拍了。
        _acc = load(ACCOUNT)
        _rules = json.loads(RULES.read_text(encoding="utf-8"))
        _cash = float(_acc["cash"])
        for _o in body.get("orders") or []:
            check_order(_acc, _rules, _o["side"], int(_o["lots"]), float(_o["price"]))
            if _o["side"] == "buy":
                _amt = int(_o["lots"]) * int(_rules["lot_size"]) * float(_o["price"])
                if _amt > _cash:      # 多张买单要按累计现金算
                    raise SystemExit(f"现金不足：这些单累计要 {_amt:.0f}，只有 {_cash:.0f}")
                _cash -= _amt
        canon = json.dumps(body, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        h = hashlib.sha256(canon.encode("utf-8")).hexdigest()
        out = {"date": a.date, "hash": h, "locked_at": now(), "plan": body}
        dst = PLANS / f"{a.date}.json"
        save(dst, out)
        print(f"计划已锁定 {dst}｜sha256 {h[:16]}…")
        return


if __name__ == "__main__":
    main()
