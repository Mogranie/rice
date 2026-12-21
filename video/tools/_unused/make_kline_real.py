"""真实行情 → 片子用的 K 线素材。

数据源：akshare（东方财富）。原始行会缓存成 JSON，重绘不再联网。
输出：透明底 RGBA PNG，A 股约定红涨绿跌，风格与 make_kline.py 一致。

用法：
  python make_kline_real.py daily 20260701 20261104
  python make_kline_real.py minute 20261103      # 分钟线（日内点位用）
"""

import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd
from PIL import Image, ImageDraw

_HERE = Path(__file__).resolve()
PROJ = _HERE.parents[1]
OUT_DIR = PROJ / "assets" / "prop"
DATA_DIR = PROJ / "data"
OUT_DIR.mkdir(parents=True, exist_ok=True)
DATA_DIR.mkdir(parents=True, exist_ok=True)

SYMBOL = "588000"
FONT = PROJ / "assets" / "fonts" / "Deng.ttf"

W, H = 1600, 900
SS = 2
PAD_X, PAD_Y = 96, 96

UP = (239, 92, 96, 255)     # 涨：红
DOWN = (62, 191, 127, 255)  # 跌：绿
AXIS = (139, 153, 168, 70)
MARK = (255, 92, 96, 255)


def _norm(df: pd.DataFrame) -> pd.DataFrame:
    df = df.rename(columns={"日期": "date", "开盘": "open", "收盘": "close",
                            "最高": "high", "最低": "low", "成交量": "volume",
                            "date": "date", "open": "open", "close": "close",
                            "high": "high", "low": "low", "volume": "volume"})
    df = df[["date", "open", "close", "high", "low", "volume"]].copy()
    df["date"] = df["date"].astype(str).str.slice(0, 10)
    for c in ("open", "close", "high", "low", "volume"):
        df[c] = pd.to_numeric(df[c], errors="coerce")
    return df.dropna().reset_index(drop=True)


def _fetch(start: str, end: str) -> pd.DataFrame:
    """多源回退：东财在本机被代理断开，优先新浪，再 baostock。"""
    errors = []
    s = f"{start[:4]}-{start[4:6]}-{start[6:]}"
    e = f"{end[:4]}-{end[4:6]}-{end[6:]}"

    try:
        import akshare as ak
        df = _norm(ak.fund_etf_hist_sina(symbol="sh588000"))
        df = df[(df["date"] >= s) & (df["date"] <= e)].reset_index(drop=True)
        if len(df):
            print(f"source=sina rows={len(df)}")
            return df
        errors.append("sina: 区间为空")
    except Exception as ex:
        errors.append(f"sina: {type(ex).__name__}")

    try:
        import baostock as bs
        bs.login()
        rs = bs.query_history_k_data_plus("sh.588000", "date,open,high,low,close,volume",
                                          start_date=s, end_date=e, frequency="d")
        rows = []
        while rs.error_code == "0" and rs.next():
            rows.append(rs.get_row_data())
        bs.logout()
        df = _norm(pd.DataFrame(rows, columns=["date", "open", "high", "low", "close", "volume"]))
        if len(df):
            print(f"source=baostock rows={len(df)}")
            return df
        errors.append("baostock: 区间为空")
    except Exception as ex:
        errors.append(f"baostock: {type(ex).__name__}")

    raise SystemExit("全部数据源失败 -> " + " | ".join(errors))


def load_daily(start: str, end: str) -> pd.DataFrame:
    cache = DATA_DIR / f"{SYMBOL}_daily_{start}_{end}.json"
    if cache.exists():
        return pd.DataFrame(json.loads(cache.read_text(encoding="utf-8")))
    df = _fetch(start, end)
    cache.write_text(json.dumps(df.to_dict("records"), ensure_ascii=False, indent=1), encoding="utf-8")
    return df


def draw(df: pd.DataFrame, fname: str, mark_low: bool = False, title: str = "",
         marks=None, pins=None):
    """marks: [(date, label)] —— 在指定那根 K 上打一条虚线 + 圆点 + 标签。"""
    n = len(df)
    if n == 0:
        raise SystemExit("no rows")

    w, h = W * SS, H * SS
    img = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)

    hi = df["high"].to_numpy(float)
    lo = df["low"].to_numpy(float)
    op = df["open"].to_numpy(float)
    cl = df["close"].to_numpy(float)

    pmin, pmax = lo.min(), hi.max()
    span = pmax - pmin

    def ym(p):
        return h - PAD_Y * SS - (p - pmin) / span * (h - 2 * PAD_Y * SS)

    slot = (w - 2 * PAD_X * SS) / n
    bw = max(3, int(slot * 0.66))
    wick = max(2, int(SS * 1.6))

    for i in range(n):
        cx = PAD_X * SS + slot * (i + 0.5)
        col = UP if cl[i] >= op[i] else DOWN
        d.line([(cx, ym(hi[i])), (cx, ym(lo[i]))], fill=col, width=wick)
        t, b = ym(max(op[i], cl[i])), ym(min(op[i], cl[i]))
        if b - t < SS * 2:
            m = (t + b) / 2
            t, b = m - SS, m + SS
        d.rectangle([cx - bw / 2, t, cx + bw / 2, b], fill=col)

    aw = max(2, SS)
    d.line([(PAD_X * SS, h - PAD_Y * SS), (w - PAD_X * SS, h - PAD_Y * SS)], fill=AXIS, width=aw)
    d.line([(PAD_X * SS, PAD_Y * SS), (PAD_X * SS, h - PAD_Y * SS)], fill=AXIS, width=aw)

    low_i = int(np.argmin(lo))
    if mark_low:
        cx = PAD_X * SS + slot * (low_i + 0.5)
        cy = ym(lo[low_i])
        r = SS * 11
        d.ellipse([cx - r, cy - r, cx + r, cy + r], fill=MARK)

    if pins:
        dates = list(df["date"])
        hi_a = df["high"].to_numpy(float)
        lo_a = df["low"].to_numpy(float)
        fnt2 = None
        try:
            from PIL import ImageFont
            fnt2 = ImageFont.truetype(str(FONT), 34 * SS)
        except Exception:
            pass
        for date, label, field in pins:
            if date not in dates:
                continue
            i = dates.index(date)
            cx = PAD_X * SS + slot * (i + 0.5)
            price = hi_a[i] if field == "high" else lo_a[i]
            cy = ym(price)
            yy = PAD_Y * SS
            while yy < h - PAD_Y * SS:
                d.line([(cx, yy), (cx, min(yy + 14 * SS, h - PAD_Y * SS))], fill=MARK, width=SS * 2)
                yy += 24 * SS
            r = SS * 11
            d.ellipse([cx - r, cy - r, cx + r, cy + r], fill=MARK)
            if fnt2 and label:
                tw = d.textlength(label, font=fnt2)
                lx = max(PAD_X * SS, min(cx - tw / 2, w - PAD_X * SS - tw))
                ty = PAD_Y * SS - 54 * SS if field == "high" else h - PAD_Y * SS + 18 * SS
                d.text((lx, ty), label, font=fnt2, fill=MARK,
                       stroke_width=max(2, int(2.5 * SS)), stroke_fill=(6, 9, 13, 235))

    if marks:
        dates = list(df["date"])
        fnt = None
        try:
            from PIL import ImageFont
            fnt = ImageFont.truetype(str(FONT), 26 * SS)
        except Exception:
            pass
        for date, label in marks:
            if date not in dates:
                continue
            i = dates.index(date)
            cx = PAD_X * SS + slot * (i + 0.5)
            y0, y1 = PAD_Y * SS, h - PAD_Y * SS
            yy = y0
            while yy < y1:
                d.line([(cx, yy), (cx, min(yy + 14 * SS, y1))], fill=MARK, width=SS * 2)
                yy += 24 * SS
            cy = ym(cl[i])
            r = SS * 9
            d.ellipse([cx - r, cy - r, cx + r, cy + r], fill=MARK)
            if fnt and label:
                tw = d.textlength(label, font=fnt)
                d.text((cx - tw / 2, y0 - 36 * SS), label, font=fnt, fill=MARK)

    out = img.resize((W, H), Image.LANCZOS)
    p = OUT_DIR / fname
    out.save(p)
    print(f"{fname:<24} bars={n} {df['date'].iloc[0]}~{df['date'].iloc[-1]} "
          f"high={hi.max():.3f} low={lo.min():.3f} last={cl[-1]:.3f} lowIdx={low_i} -> {p}")


if __name__ == "__main__":
    mode = sys.argv[1] if len(sys.argv) > 1 else "daily"
    if mode == "daily":
        start = sys.argv[2] if len(sys.argv) > 2 else "20260701"
        end = sys.argv[3] if len(sys.argv) > 3 else "20261104"
        # --marks 2026-10-30:清仓,2026-07-01:入场
        marks = []
        for arg in sys.argv[4:]:
            if arg.startswith("--marks"):
                raw = arg.split("=", 1)[1] if "=" in arg else (sys.argv[sys.argv.index(arg) + 1] if len(sys.argv) > sys.argv.index(arg) + 1 else "")
                for item in raw.split(","):
                    item = item.strip()
                    if ":" in item:
                        dt, lb = item.split(":", 1)
                        marks.append((dt.strip(), lb.strip()))
        # --pins 2026-07-01:入场:high,2026-11-03:清仓:low
        pins = []
        for idx, arg in enumerate(sys.argv):
            if arg.startswith("--pins"):
                raw = arg.split("=", 1)[1] if "=" in arg else (
                    sys.argv[idx + 1] if len(sys.argv) > idx + 1 else "")
                for item in raw.split(","):
                    parts = item.split(":")
                    if len(parts) == 3:
                        pins.append((parts[0].strip(), parts[1].strip(), parts[2].strip()))
        df = load_daily(start, end)
        draw(df, "kc50_h2_full.png", marks=marks, pins=pins)
        peak = int(np.argmax(df["high"].to_numpy(float)))
        seg = df.iloc[peak:].reset_index(drop=True)
        draw(seg, "kc50_drop.png", mark_low=False, marks=marks)
        draw(seg, "kc50_drop_marked.png", mark_low=True, marks=marks)
        print("done")
    else:
        raise SystemExit("minute mode: 待接入（下一关）")
