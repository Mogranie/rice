"""把 `decide()` 跑在**真实账本**上 —— 日内接线的生产入口。

## 和 `intraday.py` 的分工

| 文件 | 用哪本账 | 用途 |
|---|---|---|
| `strategy/intraday.py` | 自己维护的 `Book`，不碰盘 | 回测/评估（`edit.py` 用它判策略好坏） |
| `strategy/intraday_live.py` | `trade/account.json` + `trade/fills.jsonl` | **生产**：每天收盘回放，写进真账 |

两个都必须有：回测要能反复跑、不能污染账本；生产只能跑一次、必须写账。

## 时序

统一之后**没有"日线模式"和"日内模式"的区别**：同一个 `decide()`，
盘前调一次（session=0），之后每 CLOCK_MIN 分钟调一次，一直到收盘前 END_MIN 分钟。

    D 日：
      1. ledger newday（run_daily 第 2 步已做）
      2. session=0   调 decide() → 挂单进入订单簿
      3. 每 5 分钟   调 decide() → 它自己决定挂什么、撤什么
      4. 每根 1 分钟 K 撮合：市价单按本根开盘，限价单影线触及
      5. 成交全部走 ledger.check_order（T+1/现金/整数手）+ ledger.execute（写 fills.jsonl）
      6. 日终所有工作单作废（都是当日单）

## 两条不能破的纪律

1. **同日只跑一次。** `fills.jsonl` 里已有今天的记录就拒绝，否则同一批成交记两遍。
2. **单子只能挂和撤。** 策略不能直接改账户——它往订单簿里放单，撮合和记账由这里做。
   没被撤的工作单会一直留着，这既是真实订单簿的行为，也是她必须自己面对的责任。

用法：
    python strategy/intraday_live.py --date 2026-11-17 --bars video/data/588000_m1_2026-11-17.json
    python strategy/intraday_live.py --date 2026-11-17 --bars ... --dry-run
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
RICE = HERE.parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(RICE / "trade"))

import engine as E          # noqa: E402
import intraday as I        # noqa: E402
import ledger as L          # noqa: E402

CLOCK_MIN = I.CLOCK_MIN
END_MIN = I.END_MIN
LOT = 100


def load_bars(path: Path) -> list[dict]:
    rows = json.loads(path.read_text(encoding="utf-8"))
    out = []
    for r in rows:
        m = I.m1_index(r["dt"])
        if m is None or m < 1 or m > I.SESSION_LEN:
            continue
        out.append({"dt": r["dt"], "m": m, "o": float(r["open"]), "h": float(r["high"]),
                    "l": float(r["low"]), "c": float(r["close"])})
    out.sort(key=lambda b: b["m"])
    return out


def daily_bars(date: str) -> list[dict]:
    import backtest as B
    return [b for b in B.load_bars() if b["date"] <= date]


def run(date: str, bars_path: Path, src: str, dry: bool, verbose: bool = True) -> dict:
    acc = L.default_state(L.load(L.ACCOUNT))
    rules = L.load(L.RULES)
    if L.RULES.exists():
        rules = json.loads(L.RULES.read_text(encoding="utf-8"))

    if not dry and L.FILLS.exists():
        done = [json.loads(x) for x in L.FILLS.read_text(encoding="utf-8").splitlines() if x.strip()]
        if any(r.get("date") == date for r in done):
            raise SystemExit(f"{date} 已经有成交记录，拒绝重复回放。"
                             "要重跑请先清空 fills.jsonl 并把账户状态退回该日之前。")

    if acc.get("trading_date") != date:
        raise SystemExit(f"账本还停在 {acc.get('trading_date')}，先跑 ledger.py newday --date {date}")

    bars = load_bars(bars_path)
    if not bars:
        raise SystemExit(f"{bars_path} 里没有可用的分钟 K")
    hist = daily_bars(date)
    if not hist:
        raise SystemExit(f"日 K 里没有 {date}")

    acc.setdefault("bought_today", 0)
    acc.setdefault("sold_amt_today", 0.0)
    ob = I.OrderBook()
    fills: list[dict] = []
    clocks = 0
    # 今日挂单/撤单计数（她要在台词里讲"挂了几张、撤了几张"）
    stat = {"placed": 0, "cancelled": 0, "cancel_miss": 0, "gated": 0, "noop": 0}

    def decide_at(now_m: int, intraday: list) -> list:
        # **日 K 必须按"此刻能知道什么"来拼**（2026-11-17 修）。
        #
        # 原来这里直接 `E.decide(src, hist, ...)`，而 `hist` 是按 `date <= 今天` 取的，
        # 也就是**把今天的开高低收（含收盘价）一起交给了盘前决策**——
        # 等于让她提前知道今天要跌、于是盘前就清仓。这和 `intraday.py` 里
        # 2026-11-16 修掉的是同一个错，但生产路径漏了：
        # 回测干净、实盘脏，而实盘才是真记账的那个。
        #
        #   · 盘前（now_m == 0）：只能看到**昨天收盘**为止的日 K
        #   · 盘中：用"今天到目前为止"合成一根替代今天那根
        if now_m <= 0:
            sub_bars = hist[:-1] if (hist and hist[-1]["date"] == date) else hist
            close = float(sub_bars[-1]["close"]) if sub_bars else float(hist[-1]["close"])
        else:
            sub_bars = hist[:-1] + [{
                "date": date, "open": intraday[0]["o"],
                "high": max(b["h"] for b in intraday),
                "low": min(b["l"] for b in intraday),
                "close": intraday[-1]["c"], "vol": 0}]
            close = intraday[-1]["c"]
        lots = int(acc["lots"])
        lot_size = LOT
        nav = round(float(acc["cash"]) + lots * lot_size * close, 2)
        acct = {
            "cash": round(float(acc["cash"]), 2),
            "lots": lots,
            "sellable": max(0, min(lots, int(acc["lots_yesterday"]) - int(acc["sold_today"]))),
            "avg_cost": acc.get("avg_cost"),
            "nav": nav,
            "close": close,
            "lots_yesterday": int(acc["lots_yesterday"]),
            "sold_today": int(acc["sold_today"]),
            "bought_today": int(acc.get("bought_today", 0)),
            "sold_avg_today": round(float(acc.get("sold_amt_today") or 0.0)
            / (int(acc["sold_today"]) * 100.0), 4)   # 除以**股数**，不是手数
            if int(acc["sold_today"]) else 0.0,
            "open_orders": ob.live(),
            "intraday": [{"m": b["m"], "o": b["o"], "h": b["h"], "l": b["l"], "c": b["c"]}
                         for b in intraday],
            "clock": {"session": now_m,
                      "minutes_left": I.SESSION_LEN - now_m if now_m else I.SESSION_LEN},
        }
        try:
            return E.decide(src, sub_bars, acct)
        except E.StrategyError as e:
            raise SystemExit(f"[intraday_live] {date} 第 {now_m} 根 decide() 失败：{e}")

    # 逐笔订单日志：**每一张挂出去的单 + 它的结局**，按时间顺序。
    # 统一接口之后这就是她一天的全部动作记录——一张没成交的单也是内容，
    # 而且是唯一能让她说清"我今天到底在干什么"的东西（旧口径只记成交）。
    order_log: dict[str, dict] = {}

    def _sig(o) -> tuple:
        """一张单的"意图签名"：方向 + 手数 + 类型 + 价。"""
        return (o.get("side"), int(o.get("lots") or 0),
                "market" if o.get("type") == "market" else "limit",
                None if o.get("type") == "market" else round(float(o.get("price") or 0), 3))

    def apply(actions: list, tag: str, when: str):
        # **等价动作直接忽略**（2026-11-17）。
        #
        # 她的写法是"每个时钟点先撤光、再重新挂"。单子只是重报一次同样的价时，
        # 撤了再挂不产生任何新信息，却会在账本上留下十几条"挂单 → 撤单"记录：
        # 台词要逐条念（必然超长），图上也是十几条一模一样的虚线。
        #
        # 判据：把这次动作**演算一遍**，如果订单簿的意图签名集合没变，就当没发生——
        # 原来那张单继续活着（存活时长也因此反映"她真的没改主意"）。
        _pre = sorted(_sig(o) for _, o in ob.items())
        _post = {}
        for _oid, _o in ob.items():
            _post[_oid] = dict(_o)
        for _a in actions:
            if "cancel" in _a:
                _post.pop(str(_a["cancel"]), None)
        _k = 0
        for _a in actions:
            if "cancel" not in _a:
                _post[f"_n{_k}"] = dict(_a)
                _k += 1
        if _pre and sorted(_sig(o) for o in _post.values()) == _pre:
            stat["noop"] += 1
            return
        for a in actions:
            if "cancel" in a:
                oid = str(a["cancel"])
                if ob.cancel(oid):
                    stat["cancelled"] += 1
                    if oid in order_log:
                        order_log[oid]["outcome"] = "cancelled"
                        order_log[oid]["closed_at"] = when
                else:
                    stat["cancel_miss"] += 1
        for a in actions:
            if "cancel" not in a:
                oid = ob.add(a, tag)
                stat["placed"] += 1
                order_log[oid] = {
                    "id": oid, "at": when, "side": a["side"], "lots": int(a["lots"]),
                    "price": (None if a.get("type") == "market"
                              else round(float(a["price"]), 3)),
                    "type": ("market" if a.get("type") == "market" else "limit"),
                    "outcome": "working", "closed_at": None,
                    "fill_price": None, "reason": None,
                }

    # ── 盘前：第一个 tick ──
    # 盘前不再下单（2026-11-17）：交易只发生在 09:35–14:55，
    # 09:25 这个时点是模型凭空加的，也是 1.276 那种假成交的源头。
    if I.can_act(0):
        apply(decide_at(0, []), "pre", "09:25")
    clocks += 1

    for b in bars:
        m = b["m"]

        # **先撮合本根，再叫策略**（2026-11-16 修，和 `intraday.py` 同一个错）。
        # 她"每走完一分钟被叫一次"，那她看到的是第 m 根的**完整**数据，
        # 她的单就只能从第 m+1 根开始起作用。原来的顺序是"先决策、再用本根撮合"，
        # 等于让她用第 m 根的收盘价知识在第 m 根开盘成交。

        acc["last_price"] = b["c"]

        # **首根按开盘价成交的，时刻要记 09:30，不是 09:31**（2026-11-17 修）。
        # 09:30 那笔是开盘集合竞价，新浪把它并进了 09:31 那根 1 分钟 K——
        # 所以那根 K 的 low 会显示成竞价价（11-17 是 1.276），而连续竞价的最低
        # 其实是 1.279。把竞价成交标成"09:31 以 1.276 成交"就变成了一笔**不可能成交的单**
        # （09:31 的低点比它高）。`trade/replay.py` 早就这么转换过，这里漏了。
        def _t_of(bar, fill: float) -> str:
            hhmm = bar["dt"][11:16]
            if bars and bar is bars[0] and abs(float(fill) - float(bar["o"])) < 1e-9:
                return "09:30"
            return hhmm

        # 先卖后买（T+1 只允许这个方向）；同一根里卖过就不再接买单
        sold_here = False
        for oid, o in sorted(ob.items(),
                             key=lambda kv: (kv[1].get("type") != "market",
                                             abs(float(kv[1].get("price", b["o"])) - b["o"]))):
            # **盘前挂的单不参与开盘集合竞价**（2026-11-17 定，同 `intraday.py`）。
            # 09:30 那笔是竞价成交价；她盘前决策在 09:25，竞价已结束、单子递不进去。
            # 所以盘前那批单从第 2 根（09:32）起才生效。
            if not I.can_trade(m):
                continue          # 首/末 5 分钟窗口内不成交（见 I.TRADE_SKIP）
            if o["side"] != "sell":
                continue
            f = round(b["o"], 4) if o.get("type") == "market" else I._try_fill(o, b)
            if f is None:
                continue
            try:
                L.check_order(acc, rules, "sell", int(o["lots"]), f)
            except L.HardRuleError as e:
                ob.cancel(oid)
                if oid in order_log:
                    order_log[oid].update(outcome="rejected", closed_at=_t_of(b, f),
                                          reason=str(e))
                fills.append({"m": m, "time": _t_of(b, f), "status": "rejected",
                              "side": "sell", "lots": int(o["lots"]), "price": f,
                              "reason": str(e)})
                continue
            rec = L.execute(acc, rules, "sell", int(o["lots"]), f,
                            _t_of(b, f), write_fill=not dry, fill_price=f)
            # sold_amt_today 由 ledger.execute 自己累加并随 account.json 落盘了，
            # 这里不要再动——两处各记一份，迟早对不上。
            ob.cancel(oid)
            sold_here = True
            if oid in order_log:
                order_log[oid].update(outcome="filled", closed_at=_t_of(b, f),
                                      fill_price=f)
            fills.append({"m": m, "time": _t_of(b, f), "status": "filled", "side": "sell",
                          "lots": int(o["lots"]), "price": f, "src": o.get("src", "")})

        if not sold_here:
            for oid, o in sorted(ob.items(),
                                 key=lambda kv: (kv[1].get("type") != "market",
                                                 abs(float(kv[1].get("price", b["o"])) - b["o"]))):
                if not I.can_trade(m):
                    continue          # 首/末 5 分钟窗口内不成交（同上面卖单那段）
                if o["side"] != "buy":
                    continue
                f = round(b["o"], 4) if o.get("type") == "market" else I._try_fill(o, b)
                if f is None:
                    continue
                try:
                    L.check_order(acc, rules, "buy", int(o["lots"]), f)
                except L.HardRuleError as e:
                    ob.cancel(oid)
                    if oid in order_log:
                        order_log[oid].update(outcome="rejected", closed_at=_t_of(b, f),
                                              reason=str(e))
                    fills.append({"m": m, "time": _t_of(b, f), "status": "rejected",
                                  "side": "buy", "lots": int(o["lots"]), "price": f,
                                  "reason": str(e)})
                    continue
                L.execute(acc, rules, "buy", int(o["lots"]), f,
                          _t_of(b, f), write_fill=not dry, fill_price=f)
                acc["bought_today"] = int(acc.get("bought_today", 0)) + int(o["lots"])
                ob.cancel(oid)
                if oid in order_log:
                    order_log[oid].update(outcome="filled", closed_at=_t_of(b, f),
                                          fill_price=f)
                fills.append({"m": m, "time": _t_of(b, f), "status": "filled", "side": "buy",
                              "lots": int(o["lots"]), "price": f, "src": o.get("src", "")})

        # 本根走完了，才叫策略（她的单从下一根起生效）
        if m % CLOCK_MIN == 0 and m <= I.SESSION_LEN - END_MIN:
            intra = [x for x in bars if x["m"] <= m]
            # 每分钟都叫她（信息分辨率不变），但**只有 5 分钟整点才能挂/撤**（2026-11-17）。
            # 原因见 `intraday.ACTION_MIN`：每分钟撤光重挂 = 每分钟重报价，
            # 挂单这个动作没有信息量，而且和视频的 K 线网格对不上。
            if I.can_act(m):
                apply(decide_at(m, intra), f"m{m}", b["dt"][11:16])
            else:
                stat["gated"] += 1
            clocks += 1

    unfilled = ob.live()
    ob.clear()                 # 当日单日终作废
    # 到收盘还挂着的：统一作废。日志里也得标清楚，否则她会把"没成交"说成"没挂"。
    for oid, o in order_log.items():
        if o["outcome"] == "working":
            o.update(outcome="expired", closed_at="15:00")

    if not dry:
        L.save(L.ACCOUNT, acc)
        # 今日挂单/撤单统计 + **逐笔订单日志**。
        # 统一接口之后她的动作是"挂单 / 撤单"，成交只是其中一部分——
        # 一张没成交的单也是她那天真正做过的事，是台词的全部素材。
        _log = sorted(order_log.values(), key=lambda x: (x["at"], x["id"]))
        (RICE / "trade" / "orders_today.json").write_text(
            json.dumps({"date": date,
                        "counts": {"placed": stat["placed"], "cancelled": stat["cancelled"],
                                   "cancel_miss": stat["cancel_miss"],
                                   "filled": sum(1 for f in fills if f["status"] == "filled"),
                                   "rejected": sum(1 for f in fills if f["status"] == "rejected"),
                                   "expired": len(unfilled)},
                        "orders": _log}, ensure_ascii=False, indent=2),
            encoding="utf-8", newline="\n")

    ok = [f for f in fills if f["status"] == "filled"]
    rej = [f for f in fills if f["status"] == "rejected"]
    if verbose:
        print(f"\n日内回放 {date}｜{len(bars)} 根分钟 K｜时钟 {clocks} 次"
              f"｜成交 {len(ok)} 笔（买 {sum(1 for f in ok if f['side']=='buy')} / "
              f"卖 {sum(1 for f in ok if f['side']=='sell')}）｜拒单 {len(rej)}"
              f"｜日终未撤 {len(unfilled)} 张")
        for f in fills:
            if f["status"] == "filled":
                print(f"  {f['time']}  {f['side']:<4} {f['lots']:>2} 手 @ {f['price']:.3f}"
                      f"  ← {f.get('src', '')}")
            else:
                print(f"  {f['time']}  {f['side']:<4} {f['lots']:>2} 手 @ {f['price']:.3f}"
                      f"  → 拒单：{f['reason']}")
        print(f"收盘｜{acc['lots']} 手｜现金 {acc['cash']:.2f}｜净值 {acc['nav']:.2f}"
              f"｜今日已卖 {acc['sold_today']} 手")
        if unfilled:
            print(f"日终作废的未成交单：{unfilled}")
        if dry:
            print("（dry-run，未写账、未写 fills.jsonl）")

    return {"fills": fills, "filled": len(ok), "rejected": len(rej),
            "clocks": clocks, "nav": acc["nav"], "lots": acc["lots"],
            "unfilled": len(unfilled)}


def main():
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser(description="把策略跑在真实账本上（统一接口，订单簿）")
    ap.add_argument("--date", required=True)
    ap.add_argument("--bars", required=True)
    ap.add_argument("--src", default="", help="策略文件，默认 current.py")
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()
    src = Path(a.src).read_text(encoding="utf-8") if a.src else E.load()
    run(a.date, Path(a.bars), src, a.dry_run)


if __name__ == "__main__":
    main()
