"""组装某一期的 facts.json —— 她会读到的"今天的事实"。

原则：**只给原始数据，不给结论。**
日K、分K、她自己的账、消息、昨天的单、今天的成交。
均线、波动率、量比、布林、RSI 这些都能从 K 线算出来——要算她自己算，我们不替她下判断。

不出现"模拟""系统"这类词。

用法：
  python make_facts.py --date 2026-11-03
  python make_facts.py --date 2026-11-03 --years 2 --intraday 1
"""

import argparse
import json
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8", errors="replace")   # 父进程按 utf-8 读

ROOT = Path(__file__).resolve().parents[1]      # rice/video
RICE = ROOT.parent                              # rice
DATA = ROOT / "data"

# 1 分钟 / 5 分钟两套网格的唯一换算处（见该文件头部的说明）
sys.path.insert(0, str(Path(__file__).resolve().parent))
from intraday_grid import grid, m1_of_m5, m5_of_m1, time_of   # noqa: E402

COLS = {
    "daily": ["date", "open", "high", "low", "close", "volume"],
    "intraday": ["time", "open", "high", "low", "close", "volume"],
}


def load(p: Path, default=None):
    if not p.exists():
        return default
    return json.loads(p.read_text(encoding="utf-8"))


def daily_rows():
    """挑覆盖最长的日K缓存——不按文件名排序，按最后一根K线的日期。"""
    best, best_key = None, None
    for p in DATA.glob("588000_daily_*.json"):
        try:
            rows = json.loads(p.read_text(encoding="utf-8"))
        except Exception:
            continue
        if not rows:
            continue
        key = (rows[-1]["date"], len(rows))
        if best_key is None or key > best_key:
            best, best_key = rows, key
    if best is None:
        raise SystemExit("找不到日K缓存，先跑 video/tools/ensure_daily.py")
    return best


def find_idx(rows, date):
    i = next((k for k, r in enumerate(rows) if r["date"] == date), None)
    if i is None:
        raise SystemExit(f"日线缓存里没有 {date}（缓存 {rows[0]['date']}~{rows[-1]['date']}）")
    return i


def intraday_bars(date: str, freq: str):
    p = DATA / f"588000_m{freq}_{date}.json"
    if not p.exists():
        # 退回另一种粒度
        alt = "1" if freq == "5" else "5"
        p = DATA / f"588000_m{alt}_{date}.json"
        if not p.exists():
            return None, None
        freq = alt
    bars = json.loads(p.read_text(encoding="utf-8"))
    rows = [[b["dt"][11:16], float(b["open"]), float(b["high"]),
             float(b["low"]), float(b["close"]), int(float(b["volume"]))] for b in bars]
    return freq, rows


def account_detail(acc: dict, rules: dict):
    """持仓成本、浮动盈亏、今天还能卖多少手 —— 这些从 K 线推不出来，必须给。"""
    total_cost, qty = 0.0, 0
    fp = RICE / "trade" / "fills.jsonl"
    if fp.exists():
        for line in fp.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            f = json.loads(line)
            sh = int(f["lots"]) * int(rules.get("lot_size", 100))
            px = float(f["fill_price"])
            if f["side"] == "buy":
                total_cost += sh * px
                qty += sh
            else:
                if qty > 0:
                    total_cost -= sh * (total_cost / qty)
                qty = max(0, qty - sh)

    lots = int(acc.get("lots", 0))
    lots_y = int(acc.get("lots_yesterday", 0))
    sold = int(acc.get("sold_today", 0))
    out = {
        "lots": lots,
        "cash": acc.get("cash", 0),
        "nav": acc.get("nav", 0),
        "avg_cost": round(total_cost / qty, 4) if qty else None,
        "sellable_lots": max(0, lots_y - sold),
    }
    if out["avg_cost"] and lots:
        lot_size = int(rules.get("lot_size", 100))
        out["unrealized"] = round((float(acc.get("last_price", 0)) - out["avg_cost"])
                                  * lots * lot_size, 2)
    return out


def _prev_note(d: str) -> str:
    """**上一个交易日的自己留给今天的话。**

    来源是她上一期结尾写的那一句（`decisions.approach`，本来的名字就叫
    「留给下一次的一句话」）。原来这里生成的是一句自动总结「今天一张单都没挂」——
    那既不是她说的，又替她把结论下好了，她照着抄就成了。
    现在只把她自己那句话端回来，一个字不改。
    """
    base = RICE / "video" / "episodes"
    if not base.exists():
        return ""
    cands = sorted([q for q in base.iterdir()
                    if q.is_dir() and q.name[:2] == "20" and q.name < d])
    for q in reversed(cands):
        f = q / "decisions.json"
        if not f.exists():
            continue
        try:
            s = (json.loads(f.read_text(encoding="utf-8")).get("approach") or "").strip()
        except Exception:
            s = ""
        if s:
            return s
    return ""



def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", required=True)
    ap.add_argument("--news", default=str(DATA / "facts_news.json"))
    ap.add_argument("--history", type=int, default=240,
                    help="附带多少个**不含当天**的历史交易日（默认 240）")
    ap.add_argument("--intraday", default="1", choices=["1", "5"],
                    help="当日分K粒度，默认 1 分钟（240 根）")
    ap.add_argument("--out", default="")
    ap.add_argument("--master-fills", default="",
                    help="主人的成交流水 JSON；不传则读 data/master_fills_<date>.json")
    a = ap.parse_args()

    rows = daily_rows()
    i = find_idx(rows, a.date)
    cur = rows[i]

    seg = rows[max(0, i - a.history): i + 1]        # 前 240 天 + 当天
    daily = [[r["date"], float(r["open"]), float(r["high"]),
              float(r["low"]), float(r["close"]), int(float(r["volume"]))] for r in seg]

    freq, intra = intraday_bars(a.date, a.intraday)

    # 消息：只放通过了准入的条目，每条带时间（**带日期**，她得看出是昨晚还是今晚）。
    # 不给 who/direction——那是结论；也不给原文——给了原文她就会照着念，
    # 摘要（一句标题 + 关键数字 + 关联点）已经够她判断，剩下的她该用自己的话说。
    fnews = load(Path(a.news), {}) or {}
    news = []
    for n in fnews.get("selected", []):
        iso = (n.get("iso") or n.get("time") or "").strip()
        news.append({"time": iso[5:16].replace("T", " ") if len(iso) >= 16 else iso,
                     "_iso": iso,
                     "scope": n.get("scope"),
                     "headline": n.get("headline"),
                     "key": n.get("key"),
                     "relation": n.get("relation")})

    acc = load(RICE / "trade" / "account.json", {}) or {}
    rules = load(RICE / "trade" / "rules.json", {}) or {}

    my_fills = []
    fp = RICE / "trade" / "fills.jsonl"
    if fp.exists():
        for line in fp.read_text(encoding="utf-8").splitlines():
            if line.strip():
                r = json.loads(line)
                if r.get("date") == a.date:
                    my_fills.append({"time": r["time"], "side": r["side"],
                                     "lots": r["lots"], "price": r.get("fill_price", r["order_price"])})

    prev_date = rows[i - 1]["date"] if i > 0 else None
    yplan = None
    if prev_date:
        pp = RICE / "trade" / "plans" / f"{prev_date}.json"
        if pp.exists():
            yplan = dict((load(pp, {}) or {}).get("plan") or {})
            yplan["made_on"] = prev_date
            # 昨天每张单今天成没成——上游算好，别让她自己去扫 240 根分钟K
            # （算错就违反"不能编数字"）。
            # 2026-11-06：**不再给差值**。给了她就会说"离成交还差两分一"，
            # 而角色层禁的正是这个——数据里没有的数，她才不会说。
            if yplan.get("orders") and intra:
                lo_min = min(b[3] for b in intra)
                hi_max = max(b[2] for b in intra)
                for o in yplan["orders"]:
                    try:
                        price = float(o.get("price"))
                    except (TypeError, ValueError):
                        continue
                    if o.get("side") == "buy":
                        o["filled"] = lo_min <= price
                    else:
                        o["filled"] = hi_max >= price

    # 主人的成交：**处理成一句话**，不是一张表。
    # 给她结构化数组，她会照着念"10:22 买、14:12 卖"；给她一个要回应的问题，
    # 她才会真的去想"他为什么挑这几个位置"。数量金额在接口层就截断。
    mf_path = Path(a.master_fills) if a.master_fills else DATA / f"master_fills_{a.date}.json"
    master = []
    for x in (load(mf_path, []) or []):
        side = x.get("side")
        if not side:
            continue
        # 老文件只有 `bar`（那时它就是 5 分钟序号）；新文件给 bar_m1 / bar_m5；
        # 更老的（11-03 / 11-04）连 bar 都没有，只有 time——那就用时间反推。
        m5 = x.get("bar_m5") or x.get("bar")
        m1 = x.get("bar_m1") or (m1_of_m5(int(m5)) if m5 else None)
        if not m1 and x.get("time"):
            _g = grid(f"{a.date} {x['time']}:00")
            m1 = _g[0] if _g else None
        if not m1:
            continue
        m1 = max(1, min(240, int(m1)))
        master.append({"m1": m1, "time": x.get("time") or time_of(m1), "side": side})

    # **不再判他那笔做得对不对。**（2026-11-17 删）
    #
    # 原来这里有一个 `_verdict()`：拿「那一根的收盘价」和「当日收盘价」比，
    # 给一个"躲对了 / 卖飞了 / 接对了 / 买早了"的结论。
    #
    # 它不成立：主人可能**在收盘前就把那笔平了**，那样收盘价和这笔交易根本没有关系。
    # 用收盘价去判，等于假设他一定会拿到收盘——而那正是我们不知道的事。
    # 而且这个结论一旦写进事实，她会当成"已给答案"直接引用，变成一段假的确定性。
    #
    # 现在只给**时刻和方向**，剩下的全部交给她去推（3.3 那套写法本来就是推测口吻）。

    master_note = ""
    if master:
        # 这段话的写法是有意的：**不给她一份"数据"**，只给她一个"印象"。
        # 她的设定里没有交易流水，只有这三个月攒下来的手感——
        # （时间线以角色层为准：七月他带 100 万进来，十一月三日走的。）
        # **不说她是盯盘还是复盘**（2026-11-09 定）：那是她的自由，事实只给"看这根线时冒出的
        # 一个感觉"。写死成"翻线翻出来的"或"盯盘时觉得"，都是替她决定了场景。
        # 序号不出现——facts 的分 K 是 240 根 1 分钟，给序号她就会去数。
        bits = [f"{x['time']} 那根他会"
                + ("买入" if x["side"] == "buy" else "卖出") for x in master]
        master_note = ("你今天看这根线的时候，有那么一下觉得：" + "、".join(bits) + "。"
                       "这感觉是从哪来的，你说得清吗？")

    # 新闻时效：以准入阶段记录的 24 小时窗口为准。
    # 原来按"发布时间必须是当天"过滤，24 小时窗口下会把昨晚的外盘消息全部丢掉——
    # 而那些正是今天开盘反应的来源。
    win = (fnews.get("window") or {})
    w_from = (win.get("from") or "").replace("T", " ")
    w_to = (win.get("to") or "").replace("T", " ")
    kept_news, dropped = [], 0
    for n in news:
        iso = n.pop("_iso", "") or ""
        t = iso.replace("T", " ")
        ok = (w_from <= t <= w_to) if (w_from and w_to and len(t) >= 16) else (t[:10] == a.date)
        if ok:
            kept_news.append(n)
        else:
            dropped += 1
    news = kept_news

    # 开盘前的账户状态：把当天成交倒推回去
    acc_open = dict(account_detail(acc, rules))
    lot_size = int(rules.get("lot_size", 100))
    for f in my_fills:
        sh = int(f["lots"]) * lot_size
        amt = sh * float(f["price"])
        if f["side"] == "buy":
            acc_open["lots"] -= int(f["lots"])
            acc_open["cash"] = round(acc_open["cash"] + amt, 2)
        else:
            acc_open["lots"] += int(f["lots"])
            acc_open["cash"] = round(acc_open["cash"] - amt, 2)
    acc_open["sellable_lots"] = acc_open["lots"]
    # 昨天的收盘净值：优先用 nav_history 里记的那一行（那是 mark 过的真值），
    # 拿不到才退回"开盘现金 + 开盘手数 × 昨收"的估算。
    # 用估算值会把佣金、token 这些已花的钱算丢，开场那句"比昨天多 X"就对不上。
    prev_close = float(rows[i - 1]["close"]) if i else float(cur["close"])
    acc_open["nav"] = round(float(acc_open["cash"]) + acc_open["lots"] * lot_size * prev_close, 2)
    nav_hist = RICE / "trade" / "nav_history.jsonl"
    if nav_hist.exists():
        try:
            hrs = [json.loads(x) for x in nav_hist.read_text(encoding="utf-8").splitlines() if x.strip()]
            prev = [r for r in hrs if str(r.get("date", "")) < a.date]
            if prev:
                acc_open["nav"] = round(float(prev[-1]["nav"]), 2)
        except Exception:
            pass

    # 今天的**逐笔订单日志**（挂单 / 撤单 / 成交），按时间顺序。
    # 画面要在这些时刻各停一拍（2026-11-17 定），所以时刻必须进 facts——
    # `ledger_view.json` 里也有，但那是"她那六张表"的视图，画面不该去读她的账本视图。
    orders_log = []
    _ol = load(RICE / "trade" / "orders_today.json", {}) or {}
    if str(_ol.get("date") or "") == a.date:
        orders_log = _ol.get("orders") or []

    facts = {
        "date": a.date,
        "columns": COLS,
        "units_note": ("价格单位是元。volume 单位是**股**，不是手也不是元——1 手 = 100 股。"
                       "daily 的最后一行就是当天。"),
        "daily": daily,
        "intraday": intra or [],
        "intraday_freq": f"{freq}min" if freq else None,
        "news": news,
        "account": account_detail(acc, rules),
        "account_open": acc_open,
        "yesterday_plan": yplan,
        "my_fills": my_fills,
        "orders_log": orders_log,
        "master": master_note,
        "note": _prev_note(a.date),
        # **不再把算好的 PA 结论塞给她**（2026-12-08 改）：她手上有 241 根日K，
        # 自己读得出来。给她结论 = 让她念表；让她自己读 = 她真的在看盘。
        # 幻觉由 `verify_decisions` 的 V13 判卷兜住（写完再核对她的声称）。
        # 她心里真正的锚点是"接手时那一万"，不是"昨天"——
        # 昨天的净值观众记不住，一万这个数记得住
        "initial": 10000.0,
        "cumulative": round(float(acc.get("nav") or 0) - 10000.0, 2),
        # 这一期扣掉的 token 与跨了几天——片头模板用它，别写死成"一元"或"今天"
        "cost_since_last": round(float(acc.get("cost_last_charge") or 0), 2),
        "cost_days": int(acc.get("cost_last_days") or 1),
    }

    out = Path(a.out) if a.out else DATA / f"facts_{a.date}.json"
    out.write_text(json.dumps(facts, ensure_ascii=False, separators=(",", ":")),
                   encoding="utf-8", newline="\n")

    size = out.stat().st_size
    print(f"[facts] {a.date}  日K {len(daily)} 天（{daily[0][0]}~{daily[-1][0]}）"
          f"｜分K {len(intra or [])} 根 @ {freq or '—'}min")
    print(f"[facts] 收盘 {cur['close']}｜持仓 {facts['account']['lots']} 手 "
          f"可卖 {facts['account']['sellable_lots']} 手｜消息 {len(news)} 条"
          f"（时效过滤掉 {dropped} 条）｜今日成交 {len(my_fills)} 笔")
    print(f"[facts] 体积 {size / 1024:.1f} KB → {out.name}")


if __name__ == "__main__":
    main()
