"""把她的决定（orders + lines）装配成 script.json。

段序：开场 → 新闻若干 → 复述计划 → 今天动了没 → [他] → 聊今天 → 明天 → 结语
emotion / visual 由 section 映射表补齐——她只负责说什么，画面是我们的活。

**画面不能撒谎**：复述那一段显示的是「昨天定的计划」，不是明天的单。

用法：
  python make_script.py --decisions data/decisions_2026-11-03.json \
                        --facts data/facts_2026-11-03.json --date 2026-11-03
"""

import argparse
import json
import sys
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

CN = "零一二三四五六七八九"


def cn_md(n: int) -> str:
    """1–31 的中文月/日。**不要用 cn_num**——它按位拼，11 会拼成"一十一"。

    10 → 十｜11 → 十一｜20 → 二十｜30 → 三十｜31 → 三十一
    """
    n = int(n)
    if n < 1 or n > 31:
        return str(n)
    if n <= 9:
        return CN_DIGIT[n]
    tens, ones = divmod(n, 10)
    return ("" if tens == 1 else CN_DIGIT[tens]) + "十" + (CN_DIGIT[ones] if ones else "")


def cn_num(n: int) -> str:
    """0–99999 的中文整数（够用：日期、块）。"""
    n = int(n)
    if n <= 0:
        return "零"
    units = ["", "十", "百", "千", "万"]
    digits = str(n)
    out = ""
    for i, ch in enumerate(digits):
        d = int(ch)
        pos = len(digits) - 1 - i
        if d == 0:
            if out and not out.endswith("零") and pos > 0:
                out += "零"
        else:
            out += CN[d] + units[pos]
    return out.rstrip("零") or "零"


def cn_money(v: float) -> str:
    """48.5 → 四十八块五；12.34 → 十二块三毛四。符号由调用方加。"""
    v = round(abs(float(v)), 2)
    yuan = int(v)
    cents = int(round((v - yuan) * 100))
    if cents == 0:
        return f"{cn_num(yuan)}块"
    if cents % 10 == 0:
        return f"{cn_num(yuan)}块{CN[cents // 10]}"
    return f"{cn_num(yuan)}块{CN[cents // 10]}毛{CN[cents % 10]}"

# 六位纯数字 = 证券代码，TTS 会把它当金额念（588000 → "五十八万八千"）。
# 价格、金额、手数都带小数点或不会刚好六位，所以这条规则不会误伤。
CODE_RE = re.compile(r"(?<![\d.])(\d{6})(?![\d.])")
CN_DIGIT = "零一二三四五六七八九"
# 时刻：09:40 / 14:25 —— TTS 会把 "09:40" 念成"零九四十"，要读成"九点四十"
CLOCK_RE = re.compile(r"(?<!\d)(\d{1,2}):(\d{2})(?!\d)")
# 日期：11/30、12-4 —— TTS 把 "11/30" 念成"三十分之十一"（当成分数）。
# 前后加护栏，免得把 2026-12-08 里的 "12-08" 单独吃掉、或误伤小数。
DATE_RE = re.compile(r"(?<![\d.\-/])(\d{1,2})[/\-](\d{1,2})(?![\d.\-/])")


def cn_clock(h: int, mi: int) -> str:
    """09:40 → 九点四十；14:05 → 十四点零五。"""
    if not (0 <= h <= 23 and 0 <= mi <= 59):
        return f"{h}:{mi:02d}"
    # 中文不说"一十点"，说"十点"；10–19 一律省掉那个"一"
    if h == 0:
        hs = "零"
    elif 10 <= h <= 19:
        hs = "十" if h == 10 else "十" + CN_DIGIT[h - 10]
    else:
        hs = cn_num(h)
    if mi == 0:
        ms = "整"
    elif mi < 10:
        ms = "零" + CN_DIGIT[mi]
    elif 10 <= mi <= 19:
        # 中文不说"十点一十分"，说"十点十分"——和小时一样，10–19 省掉"一"
        ms = "十" if mi == 10 else "十" + CN_DIGIT[mi - 10]
    else:
        ms = cn_num(mi)
    return f"{hs}点{ms}"


def _cn_clock(m) -> str:
    return cn_clock(int(m.group(1)), int(m.group(2)))


# 多音字读音修正：**只影响 `speech`（念出来的），字幕仍是原字**。
#
# 「量」在"数量"里读 liàng，在"测量"里读 liáng。edge-tts 在"缩着量"里会挑 liáng，
# 于是"尾盘缩着量"被念成"缩着**凉**"（2026-11-17 实测）。
# 换成"成交量"——这个词组里 量 永远是 liàng，模型不会选错。
PRON_FIX = (
    ("缩着量", "缩着成交量"),
    ("放了量", "放了成交量"),
    ("量能", "成交量能"),
)


def speech_of(text: str) -> str:
    """只改读音、不改字幕。

    - 时刻：「09:40」→「九点四十」（TTS 会念成"零九四十"）
    - 六位代码：「588000」→「五八八零零零」（会念成"五十八万八千"）
    - token：→「偷啃」。英文词夹在中文里，TTS 会前后各断一下
      （"一块钱，token"）；换成同音汉字就顺了，读出来还是 token 那个音。
    - 空格：全去掉，TTS 在空格处也会顿（"九点四十 那根"→"九点四十，那根"）。
    - 多音字：见 `PRON_FIX`，先换词再走上面那些规则。
    """
    s = text
    for a, b in PRON_FIX:
        s = s.replace(a, b)
    # **先换日期、再换时刻**：日期的分母形态要先消掉，否则 "11/30" 会被当分数念。
    s = DATE_RE.sub(lambda m: f"{cn_md(int(m.group(1)))}月{cn_md(int(m.group(2)))}日", s)
    s = CLOCK_RE.sub(_cn_clock, s)
    s = CODE_RE.sub(lambda m: "".join(CN_DIGIT[int(c)] for c in m.group(1)), s)
    s = re.sub(r"(?i)token", "偷啃", s)
    return re.sub(r"\s+", "", s)

EMOTION = {
    "intro": "wave",
    "ops_recall": "neutral",
    "ops_trigger": "annoyed",
    "ops_contrast": "smug",
    "ops_read": "chart",
    "plan_tomorrow": "focus",
    "sys_report": "focus",     # 交代系统：专注，不是表演
    "outro": "wave",
}


def pick_sections(n_lines: int, has_contrast: bool, has_prev: bool = False) -> list:
    """她只负责中间几段：开场与收尾是模板，由代码生成。

    **2026-11-16 起没有 `ops_recall` 了。** 理由不是"太啰嗦"，是它讲的东西不存在了：
    统一接口之后，单子由策略当天自己挂、自己撤，**没有"上一个交易日算死的一批价单"**。
    留着这一格她就得对着一个不存在的概念说话。

    `has_prev` 参数保留只为兼容老期重放（历史期确实是按静态计划撮合的）：
    传 True 才会把 `ops_recall` 插回来。

    消息不再单独成段；她讲盘面的时候顺口带一句就够。
    """
    mid = []
    if has_prev:
        mid.append("ops_recall")
    mid.append("ops_trigger")      # 今天的逐笔挂单 + 各自结局
    if has_contrast:
        mid.append("ops_contrast")
    mid.append("ops_read")         # 盘面
    if n_lines != len(mid):
        raise SystemExit(f"段数不对：她给了 {n_lines} 段，应为 {len(mid)} 段"
                         f"（今天{'有' if has_prev else '没有'}可复述的挂单、"
                         f"{'有' if has_contrast else '没有'}他的成交）")
    return mid


# 槽位名（她在 JSON 里按这个顺序写）与 section 名（页面和映射表用的）的对应。
# **只有这一份**：`verify_decisions.py` 拿它核对段序，页面拿 section 名配画面。
SLOT_OF = {
    "ops_recall": "prev_orders",      # 仅历史期重放用（新期不再出现）
    "ops_trigger": "orders_today",    # 逐笔挂单 + 结局，按时间顺序
    "ops_contrast": "master",
    "ops_read": "tape",
}


def _chart_coords(date: str) -> dict:
    p = ROOT / "data" / f"kline_coords_{date}.json"
    if not p.exists():
        return {}
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return {}


def _nav_frames(facts: dict, bars: list) -> list:
    """每一根 5 分钟 K 对应的账户净值。

    右上角那个数原来是**跟着拍内时间线性滚**的，而 K 线回放是**按帧推进**的
    （48 帧 + 事件停顿），两套时间轴不同步 —— 于是净值会跑到 K 线前面或后面去
    （2026-12-04 用户指出）。

    现在改成**按帧算**：从开盘那一刻的现金和持仓出发，把回放已经走过的那几笔成交
    累加上去，再乘这一帧的收盘价。

        nav_i = cash(已发生的成交) + lots(同左) × 100 × close_i

    手续费按最低佣金 0.10 元扣——和账本 `COMMISSION_MIN` 同一口径。
    """
    ao = facts.get("account_open") or {}
    try:
        cash = float(ao.get("cash") or 0.0)
        lots = int(ao.get("lots") or 0)
    except (TypeError, ValueError):
        return []
    if not bars:
        return []
    fills = []
    for o in (facts.get("orders_log") or []):
        if o.get("fill_price") is None:
            continue
        fills.append((str(o.get("closed_at") or ""), o))
    fills.sort(key=lambda x: x[0])
    out, fi = [], 0
    for b in bars:
        tt = str(b.get("t") or "")
        while fi < len(fills) and fills[fi][0] <= tt:
            o = fills[fi][1]
            n = int(o.get("lots") or 0)
            px = float(o["fill_price"])
            # **手续费不从现金里扣**——账本把 fee 单独记在 costs_paid 里，
            # 现金只跟着成交金额走。这里多扣 0.1 元，逐帧净值就会比账本低 0.2。
            if o.get("side") == "buy":
                cash -= n * 100 * px
                lots += n
            else:
                cash += n * 100 * px
                lots -= n
            fi += 1
        out.append(round(cash + lots * 100 * float(b.get("c") or 0), 2))
    return out


def _order_events(facts: dict) -> list:
    """今天每一次"挂单 / 撤单 / 成交"在图上对应的横坐标。

    画面上回放 K 线时，走到这些时刻要**停一停**（2026-11-17 定）——
    否则一根线匀速推过去，观众根本看不见"她 09:25 挂了一张、09:31 成交了"。

    时刻 → 横坐标：拿 `kline_coords` 里那 48 根 5 分钟 K 的 `t`/`x`，
    找**第一根 t >= 事件时刻**的 K，用它的 x。（5 分钟 K 只负责定位，不提供时间事实。）
    """
    coords = _chart_coords(facts.get("date", ""))
    bars = coords.get("bars") or []
    if not bars:
        return []
    _t = [(str(b.get("t") or ""), float(b.get("x") or 0)) for b in bars]
    # **停顿点定在这一根的中心**（2026-12-09）。
    # 原来加了半个槽位、定在右边缘——那是给"遮罩匀速推"用的：停在中心时
    # 最后一根只露一半。现在换成**分帧**（第 k 帧直接显示前 k+1 根），
    # 停在中心就是完整一根；再加半槽会多走一根，事件看着晚 5 分钟。
    _slot = ((_t[-1][1] - _t[0][1]) / max(1, len(_t) - 1)) if len(_t) > 1 else 0.0

    def x_of(hhmm: str):
        if not hhmm:
            return None
        for tt, xx in _t:
            if tt >= hhmm:
                return xx
        return _t[-1][1] if _t else None

    out = []
    for o in (facts.get("orders_log") or []):
        xa = x_of(str(o.get("at") or ""))
        if xa is not None:
            out.append({"x": round(xa, 1), "kind": "place",
                        "t": str(o.get("at") or ""), "side": o.get("side")})
        xc = x_of(str(o.get("closed_at") or ""))
        if xc is not None:
            out.append({"x": round(xc, 1), "kind": str(o.get("outcome") or "closed"),
                        "t": str(o.get("closed_at") or ""), "side": o.get("side")})
    # 同一 x 上的多个事件只留一个停顿点（并排的挂单/成交不该连停两拍）
    out.sort(key=lambda e: e["x"])
    dedup, last_x = [], None
    for e in out:
        if last_x is not None and abs(e["x"] - last_x) < 1.0:
            continue
        dedup.append(e)
        last_x = e["x"]
    return dedup


def _order_lines_for_chart(facts: dict) -> list:
    """把当天的单变成画在 K 线上的点/线：价格、手数、第几根 K。

    两套口径（2026-11-17 起分）：

    1. **历史期**：有 `yesterday_plan` —— 上一个交易日算死的一批价单，
       拿挂单价碰每根 5 分钟 K 的最低价算"触发在第几根"，再和真实成交配对。
    2. **统一接口**：没有 `yesterday_plan` —— 图上要画的就是**今天的成交点本身**。
       每一笔成交 = 一次"挂单被成交"，价格就是成交价，位置按成交时刻找那一根。

    2026-11-17 补第 2 套：原来只认 `yesterday_plan`，新期它恒为空 → 页面那层没有挂单，
    但烧进 PNG 的成交点是有的，于是 `check_episode` 的 C10 当场对不上（画面 [] vs 计划 [1.276]），
    整条链在第 10 步停住、当天没出片。
    """
    coords = _chart_coords(facts.get("date", ""))
    bars = coords.get("bars") or []
    yplan = facts.get("yesterday_plan") or {}
    orders = yplan.get("orders") or []
    fills = facts.get("my_fills") or []
    if not bars:
        return []

    if not orders:
        # 统一接口：从**当天的订单日志**取——也包括被撤掉、根本没成交的那些。
        # 只画成交的话，"她挂过 1.282 又撤了"这件事在画面上完全消失，
        # 而那正是这一版要讲的东西（2026-11-17）。
        log = facts.get("orders_log") or []
        if log:
            out = []
            for o in log:
                p_lim = o.get("price")
                try:
                    p_lim = float(p_lim) if p_lim is not None else None
                except (TypeError, ValueError):
                    p_lim = None
                lots = int(o.get("lots") or 0)
                tm = str(o.get("at") or "")
                idx = next((i for i, b in enumerate(bars)
                            if str(b.get("t") or "") >= tm), None) if tm else None
                tmc = str(o.get("closed_at") or "")
                idxc = next((i for i, b in enumerate(bars)
                             if str(b.get("t") or "") >= tmc), None) if tmc else None
                row = {"price": p_lim, "lots": lots, "side": o.get("side"),
                       "at": tm, "closed_at": tmc, "outcome": o.get("outcome"),
                       "fill": (float(o["fill_price"])
                                if o.get("fill_price") is not None else None),
                       "fill_time": tmc if o.get("fill_price") is not None else "",
                       "bar": idx, "x": (float(bars[idx]["x"])
                                         if idx is not None and bars[idx].get("x") is not None
                                         else None),
                       "x_close": (float(bars[idxc]["x"]) if idxc is not None
                                   and bars[idxc].get("x") is not None else None),
                       "bar_close": idxc}
                out.append(row)
            return out
        out = []
        for f in fills:
            try:
                price = float(f.get("price") or 0)
                lots = int(f.get("lots") or 0)
            except (TypeError, ValueError):
                continue
            if price <= 0:
                continue
            tm = str(f.get("time") or "")
            idx = next((i for i, b in enumerate(bars)
                        if str(b.get("t") or "") >= tm), None) if tm else None
            row = {"price": price, "lots": lots, "side": f.get("side"),
                   "bar": idx, "fill": price, "fill_time": f.get("time") or ""}
            if idx is not None and bars[idx].get("x") is not None:
                row["x"] = float(bars[idx]["x"])
            out.append(row)
        return out

    out = []
    sys.path.insert(0, str(ROOT.parent / "trade"))   # ROOT 是 video/，trade 在 rice/ 下
    from matching import pair_orders as _pair
    _filled = {id(o): f for o, f in _pair(orders, fills)} if fills else {}
    for o in orders:
        try:
            price = float(o["price"])
        except (TypeError, ValueError):
            continue
        side = o.get("side")
        idx = None
        for i, b in enumerate(bars):
            if side == "buy" and float(b["l"]) <= price:
                idx = i
                break
            if side == "sell" and float(b["h"]) >= price:
                idx = i
                break
        fill = None
        if o.get("filled") and fills:
            # 一一配对，不按方向随手认领（同一笔成交被三张单认领过，出过事故）
            _f = _filled.get(id(o))
            if _f:
                fill = float(_f.get("price") or 0) or None
        row = {"price": price, "lots": int(o.get("lots") or 0), "side": side,
               "bar": idx, "fill": fill}
        # 成交点要钉在"那一根"K 上，所以把该根的横坐标一起带过去
        if idx is not None and idx < len(bars) and bars[idx].get("x") is not None:
            row["x"] = float(bars[idx]["x"])
        out.append(row)
    return out


def _master_marks(date: str) -> list:
    """读 make_kline_minute 导出的主人标记坐标（相对 1600×900 图）。"""
    p = ROOT / "data" / f"master_marks_{date}.json"
    if not p.exists():
        return []
    try:
        rows = json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return []
    return [{"time": r.get("time"), "side": r.get("side"),
             "x": r.get("x"), "y": r.get("y")} for r in rows
            if r.get("x") is not None and r.get("y") is not None]


def _order_lines(orders) -> list:
    out = []
    for o in orders or []:
        arrow = "买" if o["side"] == "buy" else "卖"
        # ETF 最小变动 0.001，两位小数在盘上挂不出去
        out.append(f"{float(o['price']):.3f} {arrow} {o['lots']} 手")
    return out


def _quote(facts: dict):
    """从原始日K里取收盘与涨跌——facts 里不再直接给结论。"""
    d = facts.get("daily") or []
    close = d[-1][4] if d else None
    prev = d[-2][4] if len(d) >= 2 else None
    chg = (close / prev - 1) * 100 if close and prev else None
    return close, chg


def _account_curve(facts: dict):
    """逐根分钟K上她的净值：现金 + 手数 × 100 × 该根收盘价。
    成交发生的当下就改现金和手数，所以曲线是真实的，不是插值。"""
    bars = facts.get("intraday") or []
    ao = facts.get("account_open") or {}
    if not bars or not ao:
        return None
    cash = float(ao.get("cash", 0))
    lots = int(ao.get("lots", 0))
    fills = sorted(facts.get("my_fills") or [], key=lambda f: f["time"])
    fi = 0
    out = []
    for tm, o, h, l, c, v in bars:
        while fi < len(fills) and fills[fi]["time"] <= tm:
            f = fills[fi]
            sh = int(f["lots"]) * 100
            px = float(f["price"])
            if f["side"] == "buy":
                cash -= sh * px
                lots += int(f["lots"])
            else:
                cash += sh * px
                lots -= int(f["lots"])
            fi += 1
        out.append(round(cash + lots * 100 * float(c), 2))
    return out


def _amount_yi(facts: dict):
    bars = facts.get("intraday") or []
    if not bars:
        return None
    amt = sum(v * (h + l + c) / 3.0 for _, o, h, l, c, v in bars)
    return round(amt / 1e8, 1)


# 她自己标的心情 → 立绘。她给"心情"，我们给"画面"，这一层她不知道。
MOOD2IMG = {
    "平静": "neutral", "得意": "smug", "懊恼": "annoyed", "疲惫": "tired",
    "专注": "focus", "无奈": "shrug", "惊讶": "shock",
    # 招手不进心情库：开场和片尾由段序固定调用（见她自己的说明）
    # 2026-11-05 补：这几张以前根本没有词能叫到它们（chart 零次、bowl 只有 day0 用过）
    "难过": "sad", "失落": "sad", "怀念": "sad",
    "倔强": "determined", "不服": "determined", "硬撑": "determined",
    "看盘": "chart", "复盘": "chart", "盯着": "chart",
    "紧巴": "bowl", "算账": "bowl", "过日子": "bowl", "吃土": "bowl",
}


def mood_of(sec: str, text: str, facts: dict, default: str, mood: str = "") -> str:
    """优先用她自己标的心情；没标或不认识，就按事实兜底。

    她标的是"那会儿什么心情"，不是"这集配什么表情"——所以她说得通，画面也对得上。
    """
    if mood in MOOD2IMG:
        return MOOD2IMG[mood]
    if sec == "ops_trigger":
        return "smug" if facts.get("my_fills") else "annoyed"
    return default


def _nav_panel(facts: dict, prefix: str) -> dict:
    """净值卡：开场和结语各用一次，首尾呼应。"""
    acct = facts.get("account") or {}
    op = facts.get("account_open") or {}
    nav = float(acct.get("nav") or 0)
    prev = float(op.get("nav") or nav)
    cum = float(facts.get("cumulative") or (nav - 10_000))
    raw = str(facts.get("date", ""))
    md = f"{int(raw[5:7])} 月 {int(raw[8:10])} 日" if len(raw) >= 10 else raw
    return {"type": "panel", "label": f"{md} · {prefix}",
            "value": f"{nav:,.2f}", "delta": round(nav - prev, 2),
            "pct": round(nav / 1_000_000 * 100, 3) if nav else 0,
            # 1% 的进度条只有十来个像素，光看条会以为没加载；把数字写出来
            "note": (f"累计 {cum:+,.2f}　·　距百万还差 {1_000_000 - nav:,.2f}")}


def fill_visual(sec: str, facts: dict, decisions: dict, news_idx: int) -> dict:
    close, chg = _quote(facts)
    # 素材按日期命名（daily_20_<yyyymmdd>.png 等），避免历史期重渲染时吃到当天的图
    _d8 = str(facts.get("date") or "").replace("-", "")

    if sec == "intro":
        # 开场不报日期——日期当角标，主视觉放"账上现在什么样、今天挪了多少、离目标还差多少"。
        # "距一百万"是她这个号唯一的长期叙事，放在第一屏比"星期三 11 月 4 日"有用得多。
        return _nav_panel(facts, "净值")

    if sec.startswith("news_"):
        ns = facts.get("news") or []
        if news_idx < len(ns):
            n = ns[news_idx]
            return {"type": "news", "time": n.get("time") or "",
                    "scope": n.get("scope") or "",
                    "headline": n.get("headline") or (n.get("title") or "")[:16],
                    "key": n.get("key") or "",
                    "relation": n.get("relation") or ""}
        return {"type": "none"}

    if sec == "ops_recall":
        # 复述昨天定的单：**不铺 K 线**。这一拍讲的是"我打算在哪儿等"，
        # 把当天走势摆在后面，等于提前剧透"结果怎么走"，也把观众的注意力从三个价位上拉走。
        # 只留三条挂单线 + 价位；纵坐标仍沿用分 K 图的映射，接到下一拍时线不会跳。
        vis = {"type": "orders_only", "title": "昨 天 定 的 单",
               "lines_src": f"assets/prop/kc50_m5_{facts['date'].replace('-', '')}_lines.png",
               "width": 1400, "left": 24, "top": 70}
        coords = _chart_coords(facts.get("date", ""))
        if coords:
            vis["pmin"], vis["pmax"] = coords.get("pmin"), coords.get("pmax")
            vis["y_top"], vis["y_bot"] = coords.get("y_top"), coords.get("y_bot")
            vis["pad_t"], vis["pad_b"] = coords.get("pad_t"), coords.get("pad_b")
            vis["src_h"] = coords.get("h")
            vis["bars_n"] = len(coords.get("bars") or []) or 1
        d = facts.get("daily") or []
        if len(d) >= 2:      # 给这三档一个参照：它们是按哪天的收盘摆的
            vis["sub"] = f"{int(str(d[-2][0])[5:7])} 月 {int(str(d[-2][0])[8:10])} 日 收 {float(d[-2][4]):.3f}"
        ol = [dict(o, fill=None) for o in _order_lines_for_chart(facts)]
        if ol:
            vis["orders"] = ol
        return vis

    if sec == "ops_trigger":
        _d8 = facts["date"].replace("-", "")
        vis = {"type": "kline_reveal",
               "src": f"assets/prop/kc50_m5_{_d8}.png",
               "width": 1400, "left": 24, "top": 70, "img_w": 1600,
               # **底图只放坐标轴，K 线和挂单线一起放进遮罩**（2026-11-17 改）。
               # 原来是「底图含挂单线、遮罩里只有 K 线」——于是回放还没开始，
               # 挂单线和标签就已经在画面上了。现在遮罩边缘走过哪儿，哪儿才出现。
               # **分帧出图**（2026-11-17）：48 张整图，第 k 张只画前 k 根 5 分钟 K。
               # 回放 = 按时间换图，不是遮罩裁切——挂单线和信息在它出现的那一帧就在图上。
               "frames_n": 48,
               "frames_src": "assets/prop/kc50_m5_%s_p%%02d.png" % _d8}
        cv = _account_curve(facts)
        if cv:
            vis["curve"] = cv
            vis["curve_start"] = f"{cv[0]:,.0f}"
        coords = _chart_coords(facts.get("date", ""))
        if coords:
            vis["pmin"], vis["pmax"] = coords.get("pmin"), coords.get("pmax")
            vis["y_top"], vis["y_bot"] = coords.get("y_top"), coords.get("y_bot")
            vis["pad_t"], vis["pad_b"] = coords.get("pad_t"), coords.get("pad_b")
            vis["src_h"] = coords.get("h")
            vis["bars_n"] = len(coords.get("bars") or []) or 1
            # 遮罩要正好停在最后一根 K 的右边。原来推到整张图的 100%，
            # 但右边还有 200px 留白——图看着早就画完了，账户数字还在跳两秒。
            _bars = coords.get("bars") or []
            if _bars and _bars[-1].get("x") is not None:
                _img_w = float(coords.get("w") or 1600)
                _last = float(_bars[-1]["x"]) + 8
                vis["reveal_to"] = round((_img_w - _last) / _img_w * 100, 1)
        ol = _order_lines_for_chart(facts)
        if ol:
            vis["orders"] = ol
        # 回放到"她动手的那一刻"要停一拍：把挂单/撤单/成交的横坐标交给页面
        ev = _order_events(facts)
        if ev:
            vis["events"] = ev
            # 事件按"图上最近的哪一根"落停顿，需要每根 K 的真实横坐标。
            _cb = (_chart_coords(facts.get("date", "")) or {}).get("bars") or []
            _bx = [float(_b["x"]) for _b in _cb if _b.get("x") is not None]
            if _bx:
                vis["bars_x"] = _bx
        # 逐帧净值：让右上角那个数跟着回放走，不再是拍内线性滚
        _nb = _nav_frames(facts, ((_chart_coords(facts.get("date", "")) or {}).get("bars") or []))
        if _nb:
            vis["nav_by_frame"] = _nb
        return vis

    if sec == "ops_contrast":
        # 沿用上一幕那张图，不重播、不换图——只在上面逐个浮现他的点位
        # 主人对照这一拍只讲"他"，她自己的成本线和挂单线全部撤掉——屏幕上多一根线，
        # 观众的注意力就多分走一分。
        _d8h = facts["date"].replace("-", "")
        vis = {"type": "kline",
               "src": f"assets/prop/kc50_m5_{_d8h}_clean.png",
               "width": 1400, "left": 24, "top": 70, "instant": True}
        coords = _chart_coords(facts.get("date", ""))
        if coords:
            vis["pmin"], vis["pmax"] = coords.get("pmin"), coords.get("pmax")
            vis["y_top"], vis["y_bot"] = coords.get("y_top"), coords.get("y_bot")
            vis["pad_t"], vis["pad_b"] = coords.get("pad_t"), coords.get("pad_b")
            vis["src_h"] = coords.get("h")
            vis["bars_n"] = len(coords.get("bars") or []) or 1
        _ol = _order_lines_for_chart(facts)
        if _ol:
            vis["orders"] = _ol
        # 她口语里点名的三个时刻，得在图上真的亮起来——
        # 否则 42 秒里观众只能盯着一堆自己不认识的红绿柱子
        marks = _master_marks(facts.get("date", ""))
        if marks:
            vis["marks"] = marks
            # 三角不是"画上去的点"，是图的一部分：每多一个三角就多一张整图，
            # 页面按她念到的时刻逐层叠上去。几张图除三角外逐像素相同，叠加不会闪。
            _d8c = facts["date"].replace("-", "")
            vis["mark_layers"] = [f"assets/prop/kc50_m5_{_d8c}_cm{i + 1}.png"
                                  for i in range(len(marks))]
        return vis

    if sec == "ops_read":
        # 讲盘面的那一拍不能只有个成交量数字——给近 20 日带量的日 K，
        # 今天这根长阳在什么位置、量放大还是缩了，一眼看得出。
        # （2026-12-10：试过"台词里时刻多就换 5 分钟图"，**已回退**——
        #  台词与画面的配对不按内容改；画面要更丰富是另一件事，先讨论。）
        _dn = f"daily_20_{_d8}.png" if (ROOT / "assets" / "prop" / f"daily_20_{_d8}.png").exists() else "daily_20.png"
        vis = {"type": "kline", "src": f"assets/prop/{_dn}",
               "width": 1480, "left": 20, "top": 60, "aspect": 860 / 1600,
               "reveal": False}
        return vis

    if sec == "sys_report":
        # 交代交易系统：**画面给代码，她讲意图**。
        # 这张图由 `make_code_card.py` 生成（1600×900，和其它图同一张画布）。
        # 缺图时退回日 K —— 宁可用一张不相干的图，也不要让页面 404 成空白。
        _card = ROOT / "assets" / "prop" / "system_card.png"
        # **收窄一点、右移一点**（2026-11-17）：1480 宽时右边缘顶到立绘身上，
        # 两张东西挤在一起。1320 宽 + left 60 留出气口。
        if _card.exists():
            return {"type": "kline", "src": "assets/prop/system_card.png",
                    "width": 1320, "left": 60, "top": 60, "aspect": 860 / 1600,
                    "reveal": False}
        _dn = f"daily_20_{_d8}.png" if (ROOT / "assets" / "prop" / f"daily_20_{_d8}.png").exists() else "daily_20.png"
        print("   ⚠ 没有 system_card.png，sys_report 退回日 K")
        return {"type": "kline", "src": f"assets/prop/{_dn}",
                "width": 1320, "left": 60, "top": 60, "aspect": 860 / 1600,
                "reveal": False}

    if sec == "plan_tomorrow":
        # 同一张日 K，叠上明天的挂单；两张图除了那几条线逐像素相同。
        # **instant**：这一拍接着上一拍的同一张图摆着，绝不能再来一次淡入——
        # 底图淡入 = 画面先空一下再出来，观众看到的就是"闪了一下"（2026-11-06 82s 处）。
        _dn = f"daily_20_{_d8}.png" if (ROOT / "assets" / "prop" / f"daily_20_{_d8}.png").exists() else "daily_20.png"
        _pp = ROOT / "assets" / "prop" / f"daily_20_plan_{_d8}.png"
        _fp = ROOT / "data" / f"facts_{facts.get('date')}.json"
        vis = {"type": "kline",
               "src": f"assets/prop/{_dn}",
               "width": 1480, "left": 20, "top": 60, "aspect": 860 / 1600,
               "reveal": False, "instant": True}
        if _pp.exists() and (not _fp.exists() or _pp.stat().st_mtime >= _fp.stat().st_mtime):
            vis["plan_src"] = f"assets/prop/daily_20_plan_{_d8}.png"
        # 不动日：没有挂单就没计划图，改盖一枚章
        if "program_orders" in facts and not facts["program_orders"]:
            vis.pop("plan_src", None)
            vis["stamp"] = "观望"
        return vis

    if sec == "outro":
        # 片尾不重复片头：换成累计盈亏曲线，回答"这一路怎么走过来的"
        _nc = f"nav_curve_{_d8}.png" if (ROOT / "assets" / "prop" / f"nav_curve_{_d8}.png").exists() else "nav_curve.png"
        return {"type": "kline", "src": f"assets/prop/{_nc}",
                "width": 1180, "left": 40, "top": 120, "aspect": 0.475,
                "reveal": False}

    return {"type": "none"}


def cn_kuai(v: float) -> str:
    """1.0 → 一块钱，1.5 → 一块五毛钱，2.0 → 两块钱。

    口语里说的是"块"不是"元"，"两块"后面还要带个"钱"——
    TTS 念 "1.5 元" 会读成"一点五元"，没人这么说话。
    """
    v = round(abs(float(v)), 2)
    n = int(v)
    frac = int(round((v - n) * 10))
    cn = {0: "零", 1: "一", 2: "两", 3: "三", 4: "四", 5: "五",
          6: "六", 7: "七", 8: "八", 9: "九", 10: "十"}
    head = cn.get(n, str(n))
    return f"{head}块钱" if frac == 0 else f"{head}块{cn.get(frac, frac)}毛钱"


def _intro_text(facts: dict, follow_extra: bool = False) -> str:
    """开场是模板，不交给模型。

    它要一次交代三件事：今天是哪天（设定锚点）、主人还没回来（关系锚点）、
    这一期又花掉多少 token、现在总资产多少（成本与结果）。
    这几句每期一模一样，让模型写反而会漂。

    **token 金额不能写死成"一元"**：跨周末那次 newday 会一次补扣 2 元
    （周六 0.5 + 周日 0.5 + 当天 1），说"一元"就和账对不上了。用 `cost_since_last`。
    """
    import datetime as _dt
    acct = facts.get("account") or {}
    op = facts.get("account_open") or {}
    nav = float(acct.get("nav") or 0)
    prev = float(op.get("nav") or nav)
    raw = str(facts.get("date", ""))
    try:
        d = _dt.date.fromisoformat(raw)
        md = f"{d.month}月{d.day}日"
        wd = "星期" + "一二三四五六日"[d.weekday()]
    except Exception:
        md, wd = raw, ""
    cum = float(facts.get("cumulative") or 0)
    cost = float(facts.get("cost_since_last") or 1.0)
    days = int(facts.get("cost_days") or 1)
    cost_txt = cn_kuai(cost)
    # **金额要配天数**：只说"又烧掉 2 元"观众不知道那 2 元是几天花的（周末就是三天攒的）。
    # 也不说"今天"——她不知道上次说话到现在跨了几天，那是账算出来的，不是她数出来的。
    span = "今天" if days <= 1 else f"这{cn_num(days)}天"
    # 中英之间不留空格：TTS 会在 "一块钱 token" 的空格处断成"一块钱，token"
    # 后面跟着系统自述那一段时，开场要多一句过渡——不然从"总资产多少"直接跳到
    # "我最早随手挂单"，观众不知道要换话题了（2026-11-17 定）。
    # **开场白不提"改了系统"**（2026-12-10）：那段话本身就在日线分析之后讲，
    # 开场先预告一遍是重复；而且一开口就"我改了系统"把当天的交易挤掉了。
    lead = ""
    return (f"大家好，我是科技战士鲸鱼娘，你们可以叫我股怪。"
            f"今天是{md}，{wd}。主人目前仍没有回来。"
            f"{span}又烧掉{cost_txt}token，账户总资产{nav:,.2f}。"
            f"{lead}")


OUTRO_TAIL = "股怪今天就说到这儿。再见。"


def outro_text(closing: str = "") -> str:
    """片尾：模板留着当收尾仪式，前面给她留一句自己的话。"""
    closing = (closing or "").strip().rstrip("。")
    return f"{closing}。{OUTRO_TAIL}" if closing else OUTRO_TAIL


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--decisions", required=True)
    ap.add_argument("--facts", required=True)
    ap.add_argument("--date", required=True)
    ap.add_argument("--gap", type=float, default=0.55)
    ap.add_argument("--title", default="")
    ap.add_argument("--label", default="")
    ap.add_argument("--legacy-prev-orders", action="store_true",
                    help="打开「复述上一个交易日的挂单」那一格。只给历史期重放用——"
                         "2026-11-16 统一接口之后，新期没有静态计划可复述")
    # **系统自述只在"交易系统真的更新了"的那一期出现**（2026-11-17 定）。
    # 不是固定段、也不是每期都有——由 `run_daily` 判断"今天是不是新版本的生效日"，
    # 是才把这个文件传进来。内容写死在 `docs/SYSTEM_INTRO_TEXT.json`，不走 LLM。
    ap.add_argument("--extra", default="",
                    help="附加段 side JSON（系统自述）。只有版本生效那期才传")
    ap.add_argument("--extra-pos", default="head", choices=["head", "tail", "after_ops"],
                    help="额外段放哪儿：head=开场白之后（默认），tail=收尾之前。"
                         "2026-11-17 起「交代交易系统」放片头——先交代这套东西，再看今天")
    ap.add_argument("--out", default=str(ROOT / "script.json"))
    a = ap.parse_args()

    dec = json.loads(Path(a.decisions).read_text(encoding="utf-8"))
    facts = json.loads(Path(a.facts).read_text(encoding="utf-8"))
    lines = [x.strip() for x in dec.get("lines", []) if x.strip()]
    moods = [str(x).strip() for x in (dec.get("moods") or [])]
    has_contrast = bool(facts.get("master"))
    # `has_prev` 默认关掉：统一接口之后没有"上一个交易日算死的一批单"。
    # 只有显式传 --legacy-prev-orders 才把它打开（给历史期重放用，
    # 那些期的成交确实是按静态计划撮合的，段序里得有那一格才对得上归档）。
    has_prev = bool(a.legacy_prev_orders) and bool((facts.get("yesterday_plan") or {}).get("orders"))

    secs_mid = pick_sections(len(lines), has_contrast, has_prev)

    # 盘面与明天**各成一拍**（2026-11-06 定）：只有立绘在切，图不动。

    # 额外段（可选）：日更之外、偶尔要加的一段。目前只有 `sys_report`——
    # 她交代自己的交易系统（Day 10 片尾）。素材不在今天的账里，所以不走 decisions，
    # 由 `gen_system_intro.py` 单独生成成一份 side JSON，这里插在片尾曲之前。
    extra_beats: list[tuple[str, str]] = []
    extra_moods: list[str] = []
    if a.extra:
        p = Path(a.extra)
        if p.exists():
            ex = json.loads(p.read_text(encoding="utf-8-sig"))
            sec = str(ex.get("section") or "sys_report")
            ex_lines = [x.strip() for x in (ex.get("lines") or []) if str(x).strip()]
            ex_moods = [str(x).strip() for x in (ex.get("moods") or [])]
            for k, t in enumerate(ex_lines):
                extra_beats.append((sec, t))
                extra_moods.append(ex_moods[k] if k < len(ex_moods) else "平静")
            _w = {"head": "片头（开场白之后）", "tail": "片尾（收尾之前）",
                  "after_ops": "日线分析之后"}[a.extra_pos]
            print(f"   附加段 {sec}：{len(ex_lines)} 段，放在{_w}")
        else:
            print(f"   ⚠ --extra 文件不存在：{p}，忽略")

    # 中间段 + 对应心情：**必须同序**。`moods` 只对应中间段（不含开场/收尾），
    # 所以附加段插在头还是尾，心情数组也得跟着换位置——两处各排一次迟早错位。
    mid = list(zip(secs_mid, lines))
    mid_moods = list(moods)
    if extra_beats:
        if a.extra_pos == "head":
            mid = extra_beats + mid
            mid_moods = extra_moods + mid_moods
        elif a.extra_pos == "after_ops":
            # **插在日线分析（tape / ops_read）后面**（2026-12-08）：
            # 她今天做的系统改动，就在今天讲完——留到明天片头播是断开的。
            # 位置：最后一个 tape 之后；找不到 tape 就退回尾部。
            _k = max((i for i, (s, _x) in enumerate(mid) if s == "tape"), default=len(mid) - 1)
            mid = mid[:_k + 1] + extra_beats + mid[_k + 1:]
            mid_moods = mid_moods[:_k + 1] + extra_moods + mid_moods[_k + 1:]
        else:
            mid = mid + extra_beats
            mid_moods = mid_moods + extra_moods
    moods = mid_moods

    # 开场 / 收尾是模板，她只负责中间几段
    plan = ([("intro", _intro_text(facts, follow_extra=bool(extra_beats)))]
            + mid
            + [("outro", outro_text(str(dec.get("approach") or "")))])

    beats = []
    _prev_src = None
    for i, (sec, text) in enumerate(plan):
        j = i - 1          # moods 只对应中间段，去掉开场那一位
        # 段序断言：画面不能撒谎。她偶尔会把「他」和「盘面」调个位，
        # 一旦错位，主人对照图就配到了讲盘的句子上——这种错必须当场炸，不能静默出片。
        if sec == "ops_contrast" and not any(w in text for w in ("主人", "他")):
            raise SystemExit(f"第 {i + 1} 段映射成「他」，台词里却没有他：{text[:40]}")
        if sec == "ops_read" and any(w in text for w in ("主人", "他")):
            raise SystemExit(f"第 {i + 1} 段映射成「盘面」，台词里却在讲他：{text[:40]}")
        vis = fill_visual(sec, facts, dec, 0)
        # **同一张图不许重新淡入**（铁律 15）。相邻两拍用同一张素材时只能是
        # `gsap.set(opacity:1)`：再来一次 0→1，整屏一暗一亮，观众看到的就是"闪"。
        # `sys_report` 一次写好几段、共用同一张代码图，正是最容易踩这个坑的地方。
        _src = (vis or {}).get("src")
        if _src and _src == _prev_src:
            vis["instant"] = True
        _prev_src = _src
        emo = EMOTION.get(sec, "neutral")
        # 立绘只有 assets/char 里那几张：写了没有的脸就退回 neutral，
        # 别让页面 404 到一片空白（她要的 sad / determined 还没画）
        if not (ROOT / "assets" / "char" / f"{emo}.png").exists():
            print(f"   ⚠ 没有 {emo}.png 这张立绘，{sec} 退回 neutral")
            emo = "neutral"
        emo = mood_of(sec, text, facts, emo, moods[j] if 0 <= j < len(moods) else "")
        beat = {
            "beat": i + 1,
            "section": sec,
            "text": text,
            "emotion": emo,
            "visual": vis,
            "audio": f"assets/voice/b{i + 1:02d}.mp3",
        }
        sp = speech_of(text)
        if sp != text:
            beat["speech"] = sp
        beats.append(beat)

    title = a.title or (dec.get("title") or "").strip()
    script = {"date": a.date, "gap": a.gap, "total": 0, "beats": beats}
    if title:
        script["title"] = title
    if a.label:
        script["episode_label"] = a.label
    Path(a.out).write_text(json.dumps(script, ensure_ascii=False, indent=2),
                           encoding="utf-8", newline="\n")

    total = sum(len(b["text"]) for b in beats)
    print(f"[script] {len(beats)} 段 / {total} 字 → {Path(a.out).name}")
    for b in beats:
        print(f"   {b['beat']} {b['section']:<16} {b['emotion']:<8} "
              f"{b['visual']['type']:<8} {b['text'][:26]}")


if __name__ == "__main__":
    main()
