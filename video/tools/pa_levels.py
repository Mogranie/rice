"""把价格行为学（PA）里**能算的部分**算出来，交给她去讲。

## 为什么要有这个文件

她要"讲得像懂 PA"，可 PA 是个主观框架。**不能让她凭感觉描述结构**——
那样她会编出"这里是个支撑位"之类既无法验证、也没法复盘的词。

所以：**判据全部由代码算好**，她只负责用这些结论组织语言。
参数锁死在本文件顶部，她无权改（这也符合"能机械判的不交给模型"）。

## 输入约定

    intraday : [[ "09:31", o, h, l, c, v ], ...]   当日 1 分钟，升序
    daily    : [[ "2026-12-04", o, h, l, c, v ], ...]  日 K，升序，最后一行是今天

## 输出

一个扁平 dict，键名都是她台词里可以直接用的词。
"""

# ── 锁死的参数（2026-12-07 定；改这里等于改口径，要先说清楚为什么）──
K_SWING = 2        # 摆动点窗口：左右各 2 根 5 分钟
M_FAKE = 6         # 假突破观察窗：突破后 30 分钟内收回算假
TOL_RE = 0.0015    # 回踩容差 ±0.15%
VOL_HI = 1.3       # 放量阈值
VOL_LO = 0.7       # 缩量阈值


def _bars5(intraday: list) -> list:
    """1 分钟合成 5 分钟（48 根）。时间取这一组最后一根的。"""
    out = []
    for i in range(0, len(intraday), 5):
        c = intraday[i:i + 5]
        if len(c) < 5:
            break
        out.append({"t": c[-1][0], "o": float(c[0][1]),
                    "h": max(float(x[2]) for x in c), "l": min(float(x[3]) for x in c),
                    "c": float(c[-1][4]), "v": sum(float(x[5]) for x in c)})
    return out


def _swings(b5: list) -> list:
    """摆动高/低点。i 的两侧各 K_SWING 根都不超过它 → 摆动点。"""
    n = len(b5)
    pts = []
    for i in range(K_SWING, n - K_SWING):
        win = b5[i - K_SWING:i + K_SWING + 1]
        if all(b5[i]["h"] >= x["h"] for x in win):
            pts.append({"i": i, "t": b5[i]["t"], "p": b5[i]["h"], "kind": "high"})
        elif all(b5[i]["l"] <= x["l"] for x in win):
            pts.append({"i": i, "t": b5[i]["t"], "p": b5[i]["l"], "kind": "low"})
    return pts


def _tertile(x: float, lo: float, hi: float) -> str:
    if hi <= lo:
        return "中段"
    r = (x - lo) / (hi - lo)
    return "下三分之一" if r < 1 / 3 else ("上三分之一" if r > 2 / 3 else "中段")


def compute(intraday: list, daily: list) -> dict | None:
    """算 A~F。数据不够（少于 5 根 1 分钟或少于 2 天日K）就返回 None。"""
    if not intraday or len(intraday) < 5 or not daily or len(daily) < 2:
        return None
    b5 = _bars5(intraday)
    if len(b5) < 2 * K_SWING + 3:
        return None

    d_today = daily[-1]
    d_prev = daily[-2]
    d_open = float(d_today[1])
    d_high = float(d_today[2])
    d_low = float(d_today[3])
    d_close = float(d_today[4])
    p_high, p_low, p_close = float(d_prev[2]), float(d_prev[3]), float(d_prev[4])

    # ── A 摆动结构 ──
    sw = _swings(b5)[-4:]
    highs = [x for x in sw if x["kind"] == "high"]
    lows = [x for x in sw if x["kind"] == "low"]

    # ── B 结构状态 ──
    state = "结构未定"
    if len(highs) >= 2 and len(lows) >= 2:
        hh = highs[-1]["p"] > highs[-2]["p"]
        hl = lows[-1]["p"] > lows[-2]["p"]
        if hh and hl:
            state = "上升结构"
        elif (not hh) and (not hl):
            state = "下降结构"
    last_low = lows[-1]["p"] if lows else None
    broke_last_low = (last_low is not None and d_close < last_low)

    # ── D 事件 ──
    up_brk = next((i for i, b in enumerate(b5) if b["c"] > p_high), None)
    dn_brk = next((i for i, b in enumerate(b5) if b["c"] < p_low), None)
    fake = False
    if up_brk is not None:
        tail = b5[up_brk + 1: up_brk + 1 + M_FAKE]
        fake = any(b["c"] <= p_high for b in tail)
    pull_hold = False
    if up_brk is not None:
        after = b5[up_brk + 1:]
        for j, b in enumerate(after):
            if abs(b["l"] - p_high) / p_high <= TOL_RE:
                pull_hold = any(x["c"] > p_high for x in after[j:])
                break
    back_open = False
    below = [i for i, b in enumerate(b5) if b["c"] < d_open]
    if below:
        back_open = any(b["c"] > d_open for b in b5[below[0] + 1:])

    # ── E 量能 ──
    vols = [float(x[5]) for x in daily[-6:-1]]     # 前 5 个交易日
    base = sum(vols) / len(vols) if vols else 0.0
    v_now = float(d_today[5])
    ratio = round(v_now / base, 2) if base > 0 else None
    vol_state = "常量"
    if ratio is not None:
        vol_state = "放量" if ratio >= VOL_HI else ("缩量" if ratio <= VOL_LO else "常量")

    # ── F 收盘位置 ──
    tert = _tertile(d_close, d_low, d_high)

    return {
        "结构": state,
        "摆动点": [{"时间": x["t"], "价格": round(x["p"], 3),
                    "类型": "高点" if x["kind"] == "high" else "低点"} for x in sw],
        "最近摆动低点": round(last_low, 3) if last_low is not None else None,
        "跌破最近摆动低点": broke_last_low,
        "当日开盘价": round(d_open, 3),
        "前一日": {"高": round(p_high, 3), "低": round(p_low, 3), "收": round(p_close, 3)},
        "近5日高": round(max(float(x[2]) for x in daily[-6:-1]), 3) if len(daily) >= 6 else None,
        "近5日低": round(min(float(x[3]) for x in daily[-6:-1]), 3) if len(daily) >= 6 else None,
        "当日内高": round(d_high, 3),
        "当日内低": round(d_low, 3),
        "向上突破前日高": up_brk is not None,
        "向下突破前日低": dn_brk is not None,
        "向上突破是假突破": bool(up_brk is not None and fake),
        "突破后回踩站住": pull_hold,
        "跌破当日开盘又收回": back_open,
        "量能": vol_state,
        "量与近5日均值之比": ratio,
        "收盘位置": tert,
    }
