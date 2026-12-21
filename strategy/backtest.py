"""策略回测：按"收盘定单、次日成交"的口径，把一套策略在过去 N 天里跑一遍。

口径（和实盘一致，只是把分钟级换成日线近似）：
- 第 D 天收盘后用截至 D 的日 K 定单；
- 第 D+1 天用它的 high/low 判断成交：买单 low ≤ 挂单价、卖单 high ≥ 挂单价；
- 成交价取"挂单价与开盘价里对下单人更有利的那个"（跳空时按开盘价成交）；
- 同一天多张单都触发时，按离开盘价由近到远依次成交；
- 手续费 0.1 元/笔，单笔金额 ≤ 净值 5%，卖出受 T+1 限制。

这是**近似**：真回放用分钟 K，这里用日线，同一天内"先触买还是先触卖"分不出来。
所以回测数字只用来看策略的方向对不对，不当业绩承诺。

## 取数只有一份（2026-11-16 修）

之前 `load_bars()` 取"按**文件名**排序最后一个"文件（`..._20260701_20261104.json`，
84 根，7-01~11-03），而 `run()` 又拿 `bars[:i + 1]` 去喂策略——两套范围不是一个东西。
后果有两层，都很隐蔽：

  1. 回测只在那 84 根里循环（24 个有效交易日），可她看到的 `bars` 一开始就有 84 根，
     于是"历史不足 20 根不建仓"这条闸要到很晚才第一次真正生效；
  2. `edit.py` 每次拿 `B.fmt(B.backtest(...))` 给她看"你现在这套表现如何"，
     你看的数是这个错位的数，她照着改策略。

所以现在：**日 K 缓存挑覆盖最长的那个**（按最后一根的日期比，不按文件名），
`run()` 只吃这一份，`bars[:i + 1]` 就是"截至 D 的真历史"。
`fmt()` 会带上**覆盖区间和天数**——一个只有 24 天的数字，和 209 天的数字不是一回事。
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import engine as E  # noqa: E402

RICE = HERE.parent
START_CASH = 10_000.0
FEE = 0.1
DATA = RICE / "video" / "data"


def load_bars() -> list:
    """覆盖最长的日 K 缓存。按**最后一根的日期**比，不按文件名排序。

    文件名和覆盖范围没有必然关系：`_20260701_20261104.json` 与 `_20251001_20261104.json`
    后者名字排前面、数据多 185 根。按文件名取，就会拿到那份短的。
    """
    best, key = None, None
    for p in DATA.glob("588000_daily_*.json"):
        try:
            rows = json.loads(p.read_text(encoding="utf-8"))
        except Exception:
            continue
        if not rows:
            continue
        k = (rows[-1]["date"], len(rows))
        if key is None or k > key:
            best, key = rows, k
    if best is None:
        raise SystemExit("找不到日 K 缓存，先跑 video/tools/ensure_daily.py")
    return [{"date": r["date"], "open": float(r["open"]), "high": float(r["high"]),
             "low": float(r["low"]), "close": float(r["close"]),
             "vol": float(r.get("volume") or r.get("vol") or 0)} for r in best]


def run(src: str, bars: list, warmup: int = 60, start: str = "") -> dict:
    cash, lots, avg = START_CASH, 0, 0.0
    lots_yesterday, sold_today = 0, 0        # 和账本一致：可卖 = 昨仓 − 今日已卖
    peak, mdd = START_CASH, 0.0
    fills, navs, days = [], [], 0

    for i in range(warmup, len(bars)):
        d = bars[i]
        if start and d["date"] < start:
            continue
        days += 1

        # ── 昨天收盘定的单，在今天成交 ──
        #
        # 这个回测是**日线近似**，只用来回答"这份代码能不能撑过一整年"，
        # 不反映日内怎么走。它用的是统一接口的一个退化形态：
        #   · 每个交易日只调 decide() 一次（收盘后），没有盘中时钟
        #   · 市价单按**次日开盘价**成交
        #   · 限价单影线触及即成交，价取更优一侧
        #   · 撤单在这里是空操作：日线口径没有跨日工作单（当日单日终作废）
        # 真正衡量活跃度和"做没做成 T"的是 `intraday.py`，不是这一份。
        pending = _orders.get(i)
        if pending:
            pool = []
            for o in pending:
                if "cancel" in o:
                    continue
                if o.get("type") == "market":
                    pool.append((0.0, o, round(d["open"], 4)))
                    continue
                hit = ((o["side"] == "buy" and d["low"] <= o["price"]) or
                       (o["side"] == "sell" and d["high"] >= o["price"]))
                if not hit:
                    continue
                fill = min(o["price"], d["open"]) if o["side"] == "buy" else max(o["price"], d["open"])
                pool.append((abs(fill - d["open"]), o, fill))
            for _, o, fill in sorted(pool, key=lambda x: x[0]):
                if o["side"] == "buy":
                    amt = fill * o["lots"] * 100
                    if amt + FEE > cash:
                        continue
                    cash -= amt + FEE
                    avg = (avg * lots + fill * o["lots"]) / (lots + o["lots"])
                    lots += o["lots"]
                else:
                    if o["lots"] > lots:
                        continue
                    cash += fill * o["lots"] * 100 - FEE
                    lots -= o["lots"]
                    if lots == 0:
                        avg = 0.0
                fills.append({"date": d["date"], "side": o["side"], "price": round(fill, 4),
                              "lots": o["lots"]})

        lots_yesterday, sold_today = lots, 0     # 收盘后：今天的持仓就是明天的昨仓
        nav = cash + lots * d["close"]
        navs.append((d["date"], round(nav, 2)))
        peak = max(peak, nav)
        mdd = max(mdd, 1 - nav / peak)

        # ── 今天收盘再定明天的单 ──
        acct = {"cash": round(cash, 2), "lots": lots,
                "sellable": max(0, lots_yesterday - sold_today),
                "avg_cost": round(avg, 4) or None, "nav": round(nav, 2), "close": d["close"]}
        try:
            _orders[i + 1] = E.decide(src, bars[:i + 1], acct)
        except E.StrategyError as e:
            return {"error": str(e), "fills": fills, "navs": navs}

    last = navs[-1][1] if navs else START_CASH
    buys = [f for f in fills if f["side"] == "buy"]
    sells = [f for f in fills if f["side"] == "sell"]
    return {
        "days": days,
        "final_nav": last,
        "return_pct": round((last / START_CASH - 1) * 100, 2),
        "max_drawdown_pct": round(mdd * 100, 2),
        "fills": fills,
        "buys": len(buys),
        "sells": len(sells),
        "navs": navs,
        # 样本边界必须跟着结果一起走：只有 3 天的正收益和只有 3 天的负收益一样没有意义。
        "span": (f"{navs[0][0]}~{navs[-1][0]}" if navs else "无"),
        "bars_n": len(bars),
    }


_orders: dict = {}


def backtest(src: str, warmup: int = 60, start: str = "", bars: list | None = None) -> dict:
    global _orders
    _orders = {}
    return run(src, bars if bars is not None else load_bars(), warmup=warmup, start=start)


def fmt(res: dict) -> str:
    """一句话结论 + **它的样本边界**。数字离开区间和天数没有意义。"""
    if res.get("error"):
        return f"策略跑挂了：{res['error']}"
    return (f"{res['days']} 个交易日｜期末 {res['final_nav']:,.2f} 元"
            f"（{res['return_pct']:+.2f}%）｜最大回撤 {res['max_drawdown_pct']:.2f}%"
            f"｜成交 买 {res['buys']} / 卖 {res['sells']}"
            f"｜区间 {res.get('span', '?')}（日 K 共 {res.get('bars_n', '?')} 根）")


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser(description="回测一套策略")
    ap.add_argument("--file", default="", help="策略文件，默认 current.py")
    ap.add_argument("--start", default="", help="从哪天开始（YYYY-MM-DD）")
    a = ap.parse_args()
    src = E.load(Path(a.file) if a.file else None)
    r = backtest(src, start=a.start)
    print(fmt(r))
    for f in (r.get("fills") or [])[-8:]:
        print("  ", f)
