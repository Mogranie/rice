"""真实分钟 K 线 → 片子素材

数据源：新浪分钟线为主（一次取全，按日期过滤）；baostock 兜底（按日期精确取 5/15/30/60 分钟）。
输出：透明底 RGBA PNG，A 股红涨绿跌，带时间/价格刻度，可标注若干时刻。

用法：
  python make_kline_minute.py --date 2026-11-03 --freq 5 --marks 09:36,14:52
  python make_kline_minute.py --date 2026-11-03 --freq 1 --out kc50_m1.png
"""

import argparse
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd
from PIL import Image, ImageDraw, ImageFont

HERE = Path(__file__).resolve()
PROJ = HERE.parents[1]
OUT_DIR = PROJ / "assets" / "prop"
DATA_DIR = PROJ / "data"
FONT = PROJ / "assets" / "fonts" / "Deng.ttf"
OUT_DIR.mkdir(parents=True, exist_ok=True)
DATA_DIR.mkdir(parents=True, exist_ok=True)

SYMBOL = "588000"
# **标的名称**（2026-12-30）：正片里从没提过她在炒什么，靠图上的角标告诉新观众。
# 和 SYMBOL 放一起——换标的只改这两行。
TICKER_NAME = "科创50ETF"
TICKER_LABEL = f"{TICKER_NAME} {SYMBOL}"
W, H = 1600, 900
SS = 2
PAD_L, PAD_R, PAD_T, PAD_B = 120, 170, 70, 60
VOL_H = 150          # 量柱区高度（原图像素）——放在价格区和时间刻度之间，
                     # 否则价格只有 1.21~1.35 的那几天，下半张图整片是空的
VOL_GAP = 18         # 价格区与量柱区之间的留白

UP = (239, 92, 96, 255)
DOWN = (62, 191, 127, 255)
AXIS = (139, 153, 168, 90)
TICK_TXT = (139, 153, 168, 255)
MARK = (110, 168, 255, 255)
ORDER = (176, 188, 202, 235)   # 未成交的挂单价：灰，不抢戏


def _norm(df: pd.DataFrame) -> pd.DataFrame:
    df = df.copy()
    df["dt"] = pd.to_datetime(df["dt"] if "dt" in df.columns else df["day"])
    for c in ("open", "high", "low", "close", "volume"):
        df[c] = pd.to_numeric(df[c], errors="coerce")
    return df[["dt", "open", "high", "low", "close", "volume"]].dropna().reset_index(drop=True)



def fill_auction_gaps(df, date: str):
    """A 股 14:57-15:00 是收盘集合竞价，那几分钟没有连续竞价成交，数据源会缺根。
    补上：开高低收都用最近一个价，**成交量记 0**——不是复制，是真的没成交。"""
    import datetime as _dt
    have = set(df["dt"].dt.strftime("%H:%M"))
    want = []
    t = _dt.datetime(2000, 1, 1, 9, 31)
    end = _dt.datetime(2000, 1, 1, 11, 30)
    while t <= end:
        want.append(t.strftime("%H:%M")); t += _dt.timedelta(minutes=1)
    t = _dt.datetime(2000, 1, 1, 13, 1)
    end = _dt.datetime(2000, 1, 1, 15, 0)
    while t <= end:
        want.append(t.strftime("%H:%M")); t += _dt.timedelta(minutes=1)

    missing = [x for x in want if x not in have]
    if not missing:
        return df, []

    import pandas as pd
    rows = []
    for m in missing:
        prev = df[df["dt"] < f"{date} {m}:00"]
        close = float(prev["close"].iloc[-1]) if len(prev) else float(df["close"].iloc[0])
        rows.append({"dt": pd.Timestamp(f"{date} {m}:00"),
                     "open": close, "high": close, "low": close,
                     "close": close, "volume": 0})
    df = pd.concat([df, pd.DataFrame(rows)], ignore_index=True)
    return df.sort_values("dt").reset_index(drop=True), missing


def fetch(date: str, freq: str) -> pd.DataFrame:
    cache = DATA_DIR / f"{SYMBOL}_m{freq}_{date}.json"
    if cache.exists():
        rows = json.loads(cache.read_text(encoding="utf-8"))
        return _norm(pd.DataFrame(rows))

    errs = []
    # 1) 新浪
    try:
        import akshare as ak
        df = ak.stock_zh_a_minute(symbol=f"sh{SYMBOL}", period=freq, adjust="")
        df = _norm(df.rename(columns={"day": "dt"}))
        df = df[df["dt"].dt.strftime("%Y-%m-%d") == date].reset_index(drop=True)
        if len(df):
            print(f"source=sina m{freq} rows={len(df)}")
            cache.write_text(json.dumps(
                [{"dt": r.dt.strftime("%Y-%m-%d %H:%M:%S"), "open": r.open, "high": r.high,
                  "low": r.low, "close": r.close, "volume": r.volume} for r in df.itertuples()],
                ensure_ascii=False), encoding="utf-8")
            return df
        errs.append(f"sina: {date} 无数据")
    except Exception as e:
        errs.append(f"sina: {type(e).__name__}")

    # 2) baostock（只支持 5/15/30/60）
    if freq != "1":
        try:
            import baostock as bs
            bs.login()
            rs = bs.query_history_k_data_plus(
                f"sh.{SYMBOL}", "time,open,high,low,close,volume",
                start_date=date, end_date=date, frequency=freq)
            rows = []
            while rs.error_code == "0" and rs.next():
                rows.append(rs.get_row_data())
            bs.logout()
            if rows:
                df = pd.DataFrame(rows, columns=["time", "open", "high", "low", "close", "volume"])
                df["dt"] = pd.to_datetime(df["time"].str.slice(0, 14), format="%Y%m%d%H%M%S")
                df = _norm(df)
                print(f"source=baostock m{freq} rows={len(df)}")
                cache.write_text(json.dumps(
                    [{"dt": r.dt.strftime("%Y-%m-%d %H:%M:%S"), "open": r.open, "high": r.high,
                      "low": r.low, "close": r.close, "volume": r.volume} for r in df.itertuples()],
                    ensure_ascii=False), encoding="utf-8")
                return df
            errs.append(f"baostock: {date} 无数据")
        except Exception as e:
            errs.append(f"baostock: {type(e).__name__}")

    raise SystemExit("分钟数据获取失败 -> " + " | ".join(errs))


def dashed(d, x, y0, y1, color, width=2 * SS, dash=14 * SS, gap=10 * SS):
    y = y0
    while y < y1:
        d.line([(x, y), (x, min(y + dash, y1))], fill=color, width=width)
        y += dash + gap


TAG_FILLS = True   # 是否把成交标签烧进图。页面自己画（淡入、不进遮罩）时设 False。


def mcol_for(side: str):
    """买 = 亮玫红，卖 = 亮青绿。和底部的 B/S 字母同色，一眼能对上。"""
    return (255, 128, 150, 245) if side == "买" else (104, 232, 186, 245)


def draw(df: pd.DataFrame, out_name: str, date: str, marks, fills=None, master_fills=None,
         emit_marks=None, skip_master_paint=False, orders=None, emit_coords=None,
         no_paint=False, part="all", order_state="filled",
         n_draw=None, x_slots=None, order_info=False):
    """no_paint=True 时只出"干净的 K 线"：挂单线/成本线只用来扩纵轴，成交与主人标记只用来
    导坐标，一律不烧进 PNG。页面拿坐标自己画——线要会动（虚线→实线、讲到哪亮到哪），
    烧死在图上就再也改不了了。"""
    n = len(df)
    w, h = W * SS, H * SS
    img = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    font = ImageFont.truetype(str(FONT), 24 * SS)
    small = ImageFont.truetype(str(FONT), 21 * SS)
    # 成交标签会随图缩放，要比刻度大得多才在片子里读得清
    bigfont = ImageFont.truetype(str(FONT), 42 * SS)

    # 分层出图（都从同一张画布上切，坐标只有一份定义）：
    #   all  = 轴 + 挂单线 + K 线 + 量柱（主人对照那拍用）
    #   bg   = 轴 + 挂单线（未成交态）；bg2 = 轴 + 挂单线（已成交态）
    #   bars = 只有 K 线 + 量柱（K 线回放时被裁切的那一层）
    #   lines= 只有挂单线（复述计划那拍，不铺 K 线）
    want_axes = part in ("all", "bg", "bg2", "clean", "axes")
    want_lines = part in ("all", "bg", "bg2", "lines", "paint")
    want_bars = part in ("all", "bars", "clean", "paint")
    want_marks = part in ("all", "clean")
    if not want_marks:
        marks, fills, master_fills = [], [], []

    op = df["open"].to_numpy(float)
    cl = df["close"].to_numpy(float)
    hi = df["high"].to_numpy(float)
    lo = df["low"].to_numpy(float)
    vol = df["volume"].to_numpy(float) if "volume" in df.columns else np.zeros(n)

    # 纵轴范围：K 线 + 所有挂单价 + 所有成交价。**各层必须用同一套**，
    # 否则底图和 K 线层各算各的，叠起来就是错位。
    _prices = list(lo) + list(hi)
    for _o in (orders or []):
        for _k in ("price", "fill"):
            try:
                if _o.get(_k):
                    _prices.append(float(_o[_k]))
            except (TypeError, ValueError):
                pass
    pmin_raw, pmax_raw = min(_prices), max(_prices)
    pad = (pmax_raw - pmin_raw) * 0.06
    pmin, pmax = pmin_raw - pad, pmax_raw + pad
    span = pmax - pmin

    vol_top = h - PAD_B * SS - VOL_H * SS        # 量柱区上沿
    price_bot = vol_top - VOL_GAP * SS           # 价格区下沿

    # **分帧出图时坐标必须固定**：xm 用整天的格数（xs），只用 nd 控制画到第几根。
    # 否则每一帧的 bar 间距都不一样，抽帧时就成"图表自己在缩放"。
    nd = int(n_draw) if n_draw else n
    xs = int(x_slots) if x_slots else (int(n_draw) if n_draw else n)

    def xm(i):
        return PAD_L * SS + (i + 0.5) * (w - (PAD_L + PAD_R) * SS) / xs

    def ym(p):
        return price_bot - (p - pmin) / span * (price_bot - PAD_T * SS)

    # **标的名称**（2026-12-30 用户要求）：正片从头到尾没说过她在炒什么，
    # 新观众看一眼不知道这是哪只票。画在右上角——那里是留白带，
    # 不压 K 线、不压价格刻度，也不跟事件标签抢位置。
    if want_axes:
        # **角标**：原来跟刻度一样大、一样灰，看不清也不显眼。
        # 现在白字 + 深色底 + 蓝边（和"挂单线"同一个蓝），一眼能认出这是标的。
        _tf = ImageFont.truetype(str(FONT), 30 * SS)
        _tw = d.textlength(TICKER_LABEL, font=_tf)
        _px, _py = 14 * SS, 8 * SS
        _bx1, _by1 = w - PAD_R * SS, 8 * SS + 30 * SS + _py * 2
        d.rounded_rectangle([_bx1 - _tw - _px * 2, _by1 - 30 * SS - _py * 2, _bx1, _by1],
                            radius=10 * SS, fill=(11, 16, 24, 235),
                            outline=(110, 168, 255, 235), width=SS)
        d.text((_bx1 - _tw - _px, _by1 - 30 * SS - _py), TICKER_LABEL, font=_tf,
               fill=(240, 246, 252, 255))

    # 横向参考线 + 左侧价格刻度
    if want_axes:
        for k in range(5):
            p = pmin + span * (k + 0.5) / 5
            y = ym(p)
            d.line([(PAD_L * SS, y), (w - PAD_R * SS, y)], fill=(139, 153, 168, 28), width=SS)
            d.text((14 * SS, y - 12 * SS), f"{p:.3f}", font=small, fill=TICK_TXT)

    slot = (w - (PAD_L + PAD_R) * SS) / xs
    bw = max(2, int(slot * (0.34 if xs > 120 else 0.62)))
    wick = max(2, int(SS * 1.5))

    vmax = float(np.nanmax(vol)) if n and np.nanmax(vol) > 0 else 1.0
    vbase = h - PAD_B * SS

    if want_bars:
        for i in range(nd):
            cx = xm(i)
            col = UP if cl[i] >= op[i] else DOWN
            d.line([(cx, ym(hi[i])), (cx, ym(lo[i]))], fill=col, width=wick)
            t, b = ym(max(op[i], cl[i])), ym(min(op[i], cl[i]))
            if b - t < SS * 2:
                m = (t + b) / 2
                t, b = m - SS, m + SS
            d.rectangle([cx - bw / 2, t, cx + bw / 2, b], fill=col)
            # 量柱：颜色跟着那根 K 走，透明度压低，不跟价格抢
            vh = float(vol[i]) / vmax * (VOL_H * SS - 16 * SS)
            if vh > 0:
                d.rectangle([cx - bw / 2, vbase - vh, cx + bw / 2, vbase],
                            fill=(col[0], col[1], col[2], 170))

    # 量柱区的说明与基线（属于"坐标轴"那一层）
    if want_axes:
        d.line([(PAD_L * SS, vol_top), (w - PAD_R * SS, vol_top)], fill=(139, 153, 168, 40), width=SS)
        d.text((14 * SS, vol_top + 10 * SS), "成交量", font=small, fill=TICK_TXT)

    # 挂单线：**直接画进图里**。
    # 分开画（图里一套坐标、页面一套坐标）就是错位的根源：只要有一处 padding、
    # 缩放、偏移没对上，线就飘。画在同一张画布上，位置只有一份定义，不可能错。
    #
    # orders 每项 {price, lots, side, fill}：
    #   state=pending → 全部虚线；state=filled → 已成交那档换成成本实线 + 成交点。
    xa, xb = PAD_L * SS, w - PAD_R * SS
    below_n = above_n = 0
    _placed_tags: list[tuple[float, float]] = []   # (中心x, 标签宽) —— 防重叠
    # ── 挂单线 + 挂单信息（2026-11-17 重写）──────────────────────────
    # 规则（用户定的）：
    #   · 信息格式和成交记录一致，而且**同时记挂单时刻和结局时刻**
    #   · 信息贴在线的右端（图右侧留白带里），**绝不压在 K 线上**
    #   · 成交或撤单之后**虚线消失，只留信息**
    #   · 分帧出图时：这一帧还没挂出来的单，整条都不画
    _hts_all = df["dt"].dt.strftime("%H:%M").tolist()

    def _bidx(tm):
        if not tm:
            return None
        return next((i for i in range(n) if _hts_all[i] >= tm), None)

    _i_y: list[float] = []          # 已占用的信息框中心 y，防重叠
    _drawn_px: set[float] = set()   # 已经画过虚线的价位（同价只画一条）
    _if1 = ImageFont.truetype(str(FONT), 22 * SS)
    _if2 = ImageFont.truetype(str(FONT), 22 * SS)

    for o in ((orders or []) if want_lines else []):
        try:
            price = float(o["price"])
        except (TypeError, ValueError, KeyError):
            # 市价单没有挂价，用成交价占位（只用于纵轴与显示）
            try:
                price = float(o["fill"])
            except (TypeError, ValueError, KeyError):
                continue
        side = "买" if o.get("side") == "buy" else "卖"
        lots = int(o.get("lots") or 0)
        at = str(o.get("at") or "").strip()
        ct = str(o.get("closed_at") or "").strip()
        outcome = str(o.get("outcome") or "")

        bi = o.get("bar")
        if bi is None:
            bi = _bidx(at)
        bi = int(bi) if bi is not None else 0
        if bi >= nd:
            continue                      # 这一帧还没挂出来

        # 闭合时刻的**那一根**：优先用 bar_close；没有就按 closed_at 找。
        # 只有 make_script 那条路带 bar_close，run_daily 生成的 orders_chart 没有——
        # 少了这个兜底，已成交的单会被当成"还挂着"，虚线和成交点就都留着不消失。
        bc = o.get("bar_close")
        bc = int(bc) if bc is not None else _bidx(ct)
        closed = bc is not None and bc < nd

        fill = o.get("fill")
        fill_bar = None
        if fill is not None and outcome == "filled":
            fill_bar = bc if bc is not None else _bidx(ct)

        # 1) 虚线：**从最早那张同价单挂出来的时刻起，一直留到收盘**。
        # 同一个价可能挂过好几张（比如反复挂 1.265 想买回）——如果每张各画一遍，
        # 它们的虚线起点不同、相位不同，叠在一起就把空隙填满，看着像一条实线。
        # 所以按价格分组，只由**最早**那张画一条（2026-11-17 修）。
        if pmin_raw <= price <= pmax_raw and round(price, 3) not in _drawn_px:
            _drawn_px.add(round(price, 3))
            _ly = ym(price)
            _lx = int(xm(bi))
            while _lx < xb:
                d.line([(_lx, _ly), (min(_lx + 9 * SS, xb), _ly)],
                       fill=ORDER, width=2 * SS)
                _lx += 16 * SS

        # 2) 成交点：成交之后才出现
        if fill_bar is not None and fill_bar < nd:
            _cx, _cy = xm(int(fill_bar)), ym(float(fill))
            _r = 6 * SS
            d.ellipse([_cx - _r - 2 * SS, _cy - _r - 2 * SS,
                       _cx + _r + 2 * SS, _cy + _r + 2 * SS], fill=(8, 11, 16, 255))
            d.ellipse([_cx - _r, _cy - _r, _cx + _r, _cy + _r], fill=mcol_for(side))

        # 3) 信息框：贴在这一行的右端，落在右侧留白带里
        # 信息格式（2026-11-17 用户定，**三列对齐**）：
        #   第一行  挂单时间   数量   挂单价
        #   第二行  成交/撤单  成交价
        # 两行的价格必须上下对成一条线——不然眼睛要去逐个数字比，读不出"卖在哪、收在哪"。
        # **分帧回放时，成交要等回放走到那一根才揭晓**（2026-12-04 用户要求）。
        # 否则 09:40 挂出去的单，在回放到 10:30 之前就已经把「10:28 成交 1.476」
        # 摊在画面上了——观众提前知道了答案，回放就没意义了。
        _reveal_fill = True
        if n_draw is not None and bc is not None and int(bc) >= int(n_draw):
            _reveal_fill = False
        if outcome == "filled" and _reveal_fill:
            _c3 = f"{float(fill):.3f}" if fill is not None else ""
            _k2 = "成交"
            _col = mcol_for(side)
        elif outcome == "filled":
            _c3 = ""
            _k2 = "挂着"
            _col = ORDER
        elif outcome in ("cancelled", "expired"):
            # **撤单/作废也要等回放走到那一刻才揭晓**（2026-12-09）。
            # 原来只要订单结局定了，信息框从它出现的第一帧就写"撤单"——
            # 14:10 挂的单，回放才走到 14:10 就已经知道它 14:45 要撤，等于剧透。
            # 和"成交"同一套规则：没走到就只说"挂着"。
            _c3 = ""
            if _reveal_fill:
                _k2 = "撤单" if outcome == "cancelled" else "作废"
                _col = (150, 158, 170, 235)
            else:
                _k2 = "挂着"
                _col = ORDER
        else:
            _c3 = ""
            _k2 = "挂着"
            _col = ORDER
        _c1a, _c1b, _c1c = at, f"{lots}手", f"{price:.3f}"
        _c2a, _c2b, _c2c = ct, _k2, _c3
        _w1 = max(d.textlength(_c1a, font=_if1), d.textlength(_c2a, font=_if1))
        _w2 = max(d.textlength(_c1b, font=_if1), d.textlength(_c2b, font=_if1))
        _w3 = max(d.textlength(_c1c, font=_if1), d.textlength(_c2c, font=_if1))
        _l1 = _l2 = ""                     # 只为下面 _bw 计算保留

        _gap = 12 * SS
        _bw = _w1 + _w2 + _w3 + _gap * 2 + 16 * SS
        _bx = xb + 4 * SS                   # **紧贴虚线右端**，不再甩到画布最右
        _by = ym(price)
        # 防重叠：和已占用的框**紧邻但不压**（框高 44，留 2px 缝）
        while any(abs(_by - q) < 46 * SS for q in _i_y):
            _by += 46 * SS
        _i_y.append(_by)
        d.rectangle([_bx, _by - 22 * SS, _bx + _bw, _by + 22 * SS],
                    fill=(10, 14, 20, 235), outline=_col, width=SS)
        # 防重叠会把框上下挪，挪完就和自己的虚线错开了。
        # 补一条细连接线，从框的左缘引回那条线的 y——观众一眼能对上"这条信息属于哪根线"。
        _oy = ym(price)
        if abs(_by - _oy) > 2 * SS:
            d.line([(_bx, _by), (_bx - 6 * SS, _by), (_bx - 6 * SS, _oy), (xb, _oy)],
                   fill=_col, width=SS)
        # 三列各画各的：两行的价格因此**上下对齐**（这是这次改动的重点）
        _cx = _bx + 7 * SS
        for _row, (_ca, _cb, _cc) in enumerate(((_c1a, _c1b, _c1c),
                                                (_c2a, _c2b, _c2c))):
            _yy = _by - 20 * SS + _row * 21 * SS
            d.text((_cx, _yy), _ca, font=_if1, fill=_col)
            d.text((_cx + _w1 + _gap, _yy), _cb, font=_if1, fill=_col)
            d.text((_cx + _w1 + _w2 + _gap * 2, _yy), _cc, font=_if1, fill=_col)


    # 时间刻度
    times = df["dt"].dt.strftime("%H:%M").tolist()
    if want_axes:
        for label in ("09:30", "10:30", "11:30", "13:00", "14:00", "15:00"):
            if label in times:
                i = times.index(label)
                x = xm(i)
                d.line([(x, h - PAD_B * SS), (x, h - PAD_B * SS + 8 * SS)], fill=AXIS, width=SS * 2)
                tw = d.textlength(label, font=small)
                d.text((x - tw / 2, h - PAD_B * SS + 14 * SS), label, font=small, fill=TICK_TXT)

    # 时刻标注（纯时间线）
    for tm in marks:
        idx = next((i for i, t in enumerate(times) if t >= tm), None)
        if idx is None:
            continue
        cx = xm(idx)
        dashed(d, cx, PAD_T * SS, h - PAD_B * SS, MARK, width=2 * SS)
        cy = ym(cl[idx])
        r = SS * 9
        d.ellipse([cx - r, cy - r, cx + r, cy + r], fill=MARK)
        tw = d.textlength(tm, font=font)
        d.text((cx - tw / 2, PAD_T * SS - 34 * SS), tm, font=font, fill=MARK)

    # 成交标注：钉在**挂单价**上，标方向、手数、时间
    for f in ([] if no_paint else (fills or [])):
        # 优先用"第几根 5 分钟 K"；老数据只有 time 时退回按时间找
        bi = f.get("bar")
        if bi is not None:
            idx = int(bi) - 1
            if not (0 <= idx < len(times)):
                continue
        else:
            tm = str(f.get("time") or "")
            idx = next((i for i, t in enumerate(times) if t >= tm), None)
            if idx is None:
                continue
        price = float(f.get("price") or 0)
        if price <= 0:
            continue
        is_buy = (f.get("side") == "buy")
        col = UP if is_buy else DOWN
        cx, cy = xm(idx), ym(price)

        dashed(d, cx, cy, h - PAD_B * SS, (col[0], col[1], col[2], 110), width=SS, dash=8 * SS, gap=8 * SS)
        r = SS * 10
        d.ellipse([cx - r, cy - r, cx + r, cy + r], fill=col, outline=(0, 0, 0, 160), width=SS)

        lots = f.get("lots")
        txt = f"{tm}  {'买' if is_buy else '卖'}"
        if lots:
            txt += f" {lots}手"
        tw = d.textlength(txt, font=bigfont)
        # 标签放到绘图区上方的空白里，绝不压在 K 线上
        lx = cx - tw / 2
        lx = max(PAD_L * SS, min(lx, w - PAD_R * SS - tw))
        d.text((lx, PAD_T * SS - 56 * SS), txt, font=bigfont, fill=col,
               stroke_width=max(2, int(2.5 * SS)), stroke_fill=(6, 9, 13, 235))
        # 从标签到圆点拉一条细引导线
        d.line([(cx, PAD_T * SS - 8 * SS), (cx, cy - r)], fill=(col[0], col[1], col[2], 120),
               width=SS)

    # 主人的动作：蓝色方块 + 主人前缀，和她的红圆点区分开
    emitted = []
    placed = []
    for f in master_fills or []:
        # 图上钉哪一根，**取决于这张图是几分钟一根**（2026-11-17 改）。
        # 原来死认 `bar_m5`——图换成 1 分钟后，15:00 那笔（bar_m5=48）被当成
        # 第 48 根 1 分钟，画到 10:18 附近去了。
        #   1 分钟图 → 用 `bar_m1`；5 分钟图 → 用 `bar_m5`；都没有就按时刻找。
        _bi = (f.get("bar_m1") if n > 120 else f.get("bar_m5")) or f.get("bar")
        if _bi is not None:
            idx = int(_bi) - 1
            if not (0 <= idx < len(times)):
                idx = None
        else:
            idx = None
        if idx is None:
            # 兜底：按时刻找。**这条比序号可靠**——序号是另一套网格的事。
            tm = str(f.get("time") or "")
            idx = next((i for i, t in enumerate(times) if t >= tm), None)
            if idx is None:
                continue
        else:
            # 标签用**成交那一刻**（13:06），不是那根 K 的右端点（13:10）——
            # 她台词里念的是成交时刻，画面上标另一个时间会当场对不上。
            tm = str(f.get("time") or times[idx])
        # 我们不知道他的成交价，只知道时间——所以钉在那根K上，不写字。
        # 除了"那条收盘"，把上下影线的端点也导出去：页面要把三角放在影线外侧
        # （卖在上影线之上、买在下影线之下），才不会被 K 线实体压住。
        col = (110, 168, 255, 255)
        cx, cy = xm(idx), ym(cl[idx])
        emitted.append({"time": tm, "side": f.get("side"),
                        "x": round(cx / SS, 1), "y": round(cy / SS, 1),
                        "y_high": round(ym(hi[idx]) / SS, 1),
                        "y_low": round(ym(lo[idx]) / SS, 1),
                        "w": W, "h": H})
        if skip_master_paint or no_paint:
            continue
        # 空心三角：只描边，不填色，K 线从中间透出来
        # 竖虚线：贴着这一根 K 的 x，从它的影线端点一直引到价格区底部。
        # 颜色刻意和 K 线错开（K 线是 239,92,96 红 / 62,191,127 绿）——
        # 一根同色虚线压在红 K 上，等于没画。买用亮玫红、卖用亮青绿。
        mcol = (255, 128, 150, 245) if f.get("side") == "buy" else (104, 232, 186, 245)
        _y0 = ym(lo[idx])                      # 从这根 K 的最低点往下引
        # 标记格子放在**全图最低那根 K 的下方**再留几个 tick——压在 K 上就看不清了
        _y_floor = max(ym(v) for v in lo) + 16 * SS
        _box_h = 20 * SS
        _lab = "B" if f.get("side") == "buy" else "S"
        # 不要虚线、不要框：字母就放在**这一根 K 的正下方**，紧贴着它。
        # 画线会把画面切碎，而字母本身就是"这根 K 有人动过手"的记号。
        _mf = ImageFont.truetype(str(FONT), 32 * SS)
        _tw = d.textlength(_lab, font=_mf)
        d.text((cx - _tw / 2, _y0 + 6 * SS), _lab, font=_mf, fill=mcol,
               stroke_width=max(2, int(2 * SS)), stroke_fill=(8, 11, 16, 245))

    # 主人的标记说明：B 买 / S 卖。放在价格区**上方那条空白带**里，
    # 不碰 K 线——1080p 下那两个小字母没人认得出来，得有图例。
    if master_fills and (want_marks or part in ("all", "clean")):
        _lx = PAD_L * SS + 6 * SS
        _ly = 22 * SS
        _lf = ImageFont.truetype(str(FONT), 24 * SS)
        for _ch, _side, _txt in (("B", "买", "买"), ("S", "卖", "卖")):
            _c = mcol_for(_side)
            _bw2 = 20 * SS
            d.rectangle([_lx, _ly, _lx + _bw2, _ly + 26 * SS],
                        fill=(10, 14, 20, 235), outline=_c, width=SS)
            _tw = d.textlength(_ch, font=_lf)
            d.text((_lx + (_bw2 - _tw) / 2, _ly + 2 * SS), _ch, font=_lf, fill=_c)
            d.text((_lx + _bw2 + 10 * SS, _ly + 3 * SS), _txt, font=_lf, fill=(139, 153, 168, 235))
            _lx += _bw2 + 10 * SS + d.textlength(_txt, font=_lf) + 34 * SS

    # 底轴
    if want_axes:
        d.line([(PAD_L * SS, h - PAD_B * SS), (w - PAD_R * SS, h - PAD_B * SS)],
               fill=AXIS, width=SS * 2)

    out = img.resize((W, H), Image.LANCZOS)
    p = OUT_DIR / out_name
    out.save(p)
    if emit_marks and emitted:
        Path(emit_marks).write_text(json.dumps(emitted, ensure_ascii=False, indent=2),
                                    encoding="utf-8", newline="\n")
    if emit_coords:
        # 价格↔像素的映射：页面用它在图上画挂单线、成本线、成交点。
        # y_top / y_bot 直接给出 pmax 与 pmin 的像素行（源图像素），页面照着插值即可，
        # 不用再猜 padding 怎么缩——以前就是这里基准不一致，线整体偏几分钱。
        Path(emit_coords).write_text(json.dumps(
            {"pmin": round(float(pmin), 4), "pmax": round(float(pmax), 4),
             "y_top": round(PAD_T, 1), "y_bot": round(price_bot / SS, 1),
             "pad_t": PAD_T, "pad_b": PAD_B, "pad_l": PAD_L, "pad_r": PAD_R,
             "vol_h": VOL_H, "w": W, "h": H,
             "bars": [{"t": times[k], "c": round(float(cl[k]), 4),
                       "o": round(float(op[k]), 4),
                       "l": round(float(lo[k]), 4), "h": round(float(hi[k]), 4),
                       "x": round(xm(k) / SS, 1)}
                      for k in range(n)]},
            ensure_ascii=False, indent=1), encoding="utf-8", newline="\n")
    print(f"{out_name:<26} {date} bars={n} 高={hi.max():.3f} 低={lo.min():.3f} "
          f"收={cl[-1]:.3f} marks={marks} -> {p}")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", required=True)
    ap.add_argument("--freq", default="5", choices=["1", "5", "15", "30", "60"])
    ap.add_argument("--marks", default="", help="纯时间标注，逗号分隔 HH:MM")
    ap.add_argument("--fills", default="", help="她的成交流水 JSON：[{time,side,price,lots}]")
    ap.add_argument("--master-fills", default="", help="主人的成交 JSON：[{time,side,price}]")
    ap.add_argument("--emit-marks", default="", help="把主人标记坐标导出成 JSON")
    ap.add_argument("--skip-master-paint", action="store_true", help="只导坐标不画点")
    ap.add_argument("--orders", default="",
                    help="挂单 JSON：[{price,lots,side,fill}]——**线画在图里**，页面不再叠")
    ap.add_argument("--state", default="filled", choices=["pending", "filled"],
                    help="pending=三档全虚线；filled=已成交那档换成本实线 + 成交点")
    ap.add_argument("--emit-coords", default="", help="导出价格↔像素映射与每根K的OHLC")
    ap.add_argument("--layers", action="store_true",
                    help="同时导出 _bg（轴+未成交线）/_bg2（轴+已成交线）/_bars（只有K线+量柱）"
                         "/_lines（只有挂单线，复述那拍用），都从同一张画布切出来")
    ap.add_argument("--no-paint", action="store_true", help="兼容旧参数，已无作用：线现在画在图里")
    ap.add_argument("--frames", type=int, default=0,
                    help="分帧出图：出 N 张，第 k 张只画前 k 根 5 分钟 K")
    ap.add_argument("--pad-r", type=int, default=0,
                    help="右侧留白加宽（给挂单信息腾地方）")
    ap.add_argument("--no-fill-tags", action="store_true",
                    help="不把成交标签烧进图（页面自己画成淡入元素，避免被遮罩擦出来、也避免压 K 线）")
    ap.add_argument("--out", default="")
    a = ap.parse_args()
    # 用 globals() 直接写，省掉 global 语句的位置讲究（main 里前面还有别的赋值）
    globals()["TAG_FILLS"] = not a.no_fill_tags
    if a.pad_r:
        globals()["PAD_R"] = int(a.pad_r)

    # 输入 json 一律容忍 BOM：手工造的 orders / master_fills 常带 BOM（PowerShell 存的），
    # 为这个把画图炸掉不值得。
    marks = [m.strip() for m in a.marks.split(",") if m.strip()]
    orders = []
    if a.orders:
        op = Path(a.orders)
        if op.exists():
            orders = json.loads(op.read_text(encoding="utf-8-sig"))
    fills = []
    if a.fills:
        fp = Path(a.fills)
        if fp.exists():
            fills = json.loads(fp.read_text(encoding="utf-8-sig"))
    master = []
    if a.master_fills:
        mp = Path(a.master_fills)
        if mp.exists():
            master = json.loads(mp.read_text(encoding="utf-8-sig"))
    df = fetch(a.date, a.freq)
    filled = []
    if a.freq == "1":          # 只有 1 分钟数据才有集合竞价缺口
        df, filled = fill_auction_gaps(df, a.date)
    if filled:
        print(f'    补齐集合竞价缺口 {filled}（用收盘价，量记 0）')
        cache = DATA_DIR / f'{SYMBOL}_m{a.freq}_{a.date}.json'
        cache.write_text(json.dumps(
            [{'dt': r.dt.strftime('%Y-%m-%d %H:%M:%S'), 'open': float(r.open),
              'high': float(r.high), 'low': float(r.low), 'close': float(r.close),
              'volume': int(r.volume)} for r in df.itertuples()],
            ensure_ascii=False), encoding='utf-8')
    out = a.out or f"kc50_m{a.freq}_{a.date.replace('-', '')}.png"
    draw(df, out, a.date, marks, fills, master,
         emit_marks=a.emit_marks or None, skip_master_paint=a.skip_master_paint,
         orders=orders, emit_coords=a.emit_coords or None,
         no_paint=a.no_paint, part="all", order_state=a.state)
    if a.layers:
        stem = Path(out).stem
        for part, state in (("bg", "pending"), ("bg2", "filled"),
                            ("bars", a.state), ("lines", "pending")):
            draw(df, f"{stem}_{part}.png", a.date, [], [], [],
                 orders=orders, no_paint=True, part=part, order_state=state)
        # **回放用的两层**（2026-11-17 加）：
        # 原来页面是「bg（轴+挂单线）钉死，把 bars 从左边擦出来」——
        # 于是挂单线和标签从一开始就在画面上，回放还没走到就先看见了。
        # 现在换成「axes（只有坐标轴）+ paint（K线+量柱+挂单线，全在遮罩里）」，
        # 她动过手的痕迹跟着遮罩边缘一起出现，不再提前剧透。
        draw(df, f"{stem}_axes.png", a.date, [], [], [],
             orders=orders, no_paint=True, part="axes", order_state=a.state)
        draw(df, f"{stem}_paint.png", a.date, [], [], [],
             orders=orders, no_paint=True, part="paint", order_state=a.state)
        # 三角也是"图的一部分"：每一级都出一张整图（k 个三角），页面按台词时间逐级叠上去。
        # 几张图除了多出来的那个三角**逐像素相同**，所以交叉时画面不闪，只有三角在亮。
        # clean = 只有 K 线/量柱/轴，**没有她的挂单线和成本线**；主人对照那拍用它。
        draw(df, f"{stem}_clean.png", a.date, [], [], [],
             orders=orders, part="clean", order_state=a.state)
        for k in range(1, len(master) + 1):
            draw(df, f"{stem}_cm{k}.png", a.date, [], [], master[:k],
                 orders=orders, part="clean", order_state=a.state)

    # ── 分帧出图（2026-11-17）──────────────────────────────────────
    # 用户定的方案：**做 N 张图，第 k 张只画前 k 根 5 分钟 K**，
    # 页面按时间逐张换上。这样"回放"就是换图，不是遮罩裁切——
    # 挂单线和信息不会被"擦"出来，而是在它真正出现的那一帧就在图上。
    if a.frames:
        _N = int(a.frames)
        stem = Path(out).stem
        for k in range(1, _N + 1):
            draw(df, f"{stem}_p{k:02d}.png", a.date, [], [], [],
                 orders=orders, part="all", order_state=a.state,
                 n_draw=k, x_slots=_N)
        print(f"  分帧 {_N} 张 → {stem}_p01..{stem}_p{_N:02d}.png")
