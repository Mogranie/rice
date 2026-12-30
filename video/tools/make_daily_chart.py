"""画近 N 个交易日的日 K + 量柱（片里"今天的盘面"那一拍用）。

为什么要这张图：讲盘面的那 30 秒如果只有一个成交额数字，观众等于什么都没看到。
一根 10% 的长阳放在近一个月的 K 线里是什么样、量是放大还是缩了，一眼就懂。

输出透明底 PNG，和分钟 K 风格一致。

用法：
  python make_daily_chart.py --date 2026-11-04 --days 20
"""

import argparse
import json
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

sys.path.insert(0, str(Path(__file__).resolve().parent))
from make_kline_minute import TICKER_LABEL   # noqa: E402  标的名只写一处

ROOT = Path(__file__).resolve().parents[1]
RICE = ROOT.parent
DATA = ROOT / "data"
OUT_DIR = ROOT / "assets" / "prop"
FONT = ROOT / "assets" / "fonts" / "Deng.ttf"

sys.stdout.reconfigure(encoding="utf-8", errors="replace")

W, H = 1600, 860
SS = 2
PAD_L, PAD_R, PAD_T, PAD_B = 120, 200, 80, 60
VOL_H = 190          # 底部量柱区高度（原图像素）

UP = (239, 92, 96, 255)
DOWN = (62, 191, 127, 255)
AXIS = (139, 153, 168, 90)
TICK = (139, 153, 168, 255)
GRID = (139, 153, 168, 40)


def load_rows() -> list:
    best = None
    for p in DATA.glob("588000_daily_*.json"):
        try:
            rows = json.loads(p.read_text(encoding="utf-8"))
        except Exception:
            continue
        if rows and (best is None or (rows[-1]["date"], len(rows)) > (best[-1]["date"], len(best))):
            best = rows
    return best or []


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", required=True)
    ap.add_argument("--days", type=int, default=20)
    ap.add_argument("--start", default="", help="从这一天开始（优先于 --days）")
    ap.add_argument("--no-vol", action="store_true", help="不要成交量（ep0 回放用）")
    ap.add_argument("--out", default=str(OUT_DIR / "daily_20.png"))
    ap.add_argument("--cost", type=float, default=0.0, help="她的成本线（0 = 不画）")
    ap.add_argument("--bare", action="store_true",
                    help="只出 K 线+量柱，不写任何字、不画标注——封面当底图用")
    ap.add_argument("--orders", default="", help="挂单 JSON：[{price,side,lots}]，画虚线到同一张图上")
    a = ap.parse_args()
    if a.orders:
        try:
            a.orders = json.loads(Path(a.orders).read_text(encoding="utf-8"))
        except Exception:
            a.orders = []

    rows = load_rows()
    if not rows:
        raise SystemExit("找不到日K缓存")
    idx = next((i for i, r in enumerate(rows) if r["date"] == a.date), None)
    if idx is None:
        raise SystemExit(f"日K里没有 {a.date}")
    seg = ([r for r in rows if a.start <= r["date"] <= a.date] if a.start
       else rows[max(0, idx - a.days + 1): idx + 1])
    n = len(seg)

    op = [float(r["open"]) for r in seg]
    cl = [float(r["close"]) for r in seg]
    hi = [float(r["high"]) for r in seg]
    lo = [float(r["low"]) for r in seg]
    vol = [float(r["volume"]) for r in seg]

    w, h = W * SS, H * SS
    img = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    small = ImageFont.truetype(str(FONT), 22 * SS)
    font = ImageFont.truetype(str(FONT), 26 * SS)
    big = ImageFont.truetype(str(FONT), 46 * SS)

    # 上半：价格；下半：量
    _vhh = 0 if a.no_vol else VOL_H * SS
    vol_top = h - PAD_B * SS - _vhh
    price_bot = vol_top - 24 * SS

    pmin, pmax = min(lo), max(hi)
    pad = (pmax - pmin) * 0.08
    pmin, pmax = pmin - pad, pmax + pad
    span = pmax - pmin
    vmax = max(vol) or 1.0

    x0, x1 = PAD_L * SS, w - PAD_R * SS
    slot = (x1 - x0) / n
    bw = max(3, int(slot * 0.62))

    def ym(p):
        return price_bot - (p - pmin) / span * (price_bot - PAD_T * SS)

    # 网格 + 右侧价格
    for k in range(4):
        p = pmin + span * (k + 0.5) / 4
        y = ym(p)
        d.line([(x0, y), (x1, y)], fill=GRID, width=SS)
        if not a.bare:
            d.text((14 * SS, y - 12 * SS), f"{p:.3f}", font=small, fill=TICK)

    for i in range(n):
        cx = x0 + slot * (i + 0.5)
        col = UP if cl[i] >= op[i] else DOWN
        d.line([(cx, ym(hi[i])), (cx, ym(lo[i]))], fill=col, width=max(2, int(SS * 1.6)))
        t, b = ym(max(op[i], cl[i])), ym(min(op[i], cl[i]))
        if b - t < SS * 2:
            m = (t + b) / 2
            t, b = m - SS, m + SS
        d.rectangle([cx - bw / 2, t, cx + bw / 2, b], fill=col)
        # 量柱
        if not a.no_vol:
            vh = vol[i] / vmax * (VOL_H * SS - 10 * SS)
            d.rectangle([cx - bw / 2, h - PAD_B * SS - vh, cx + bw / 2, h - PAD_B * SS],
                        fill=(col[0], col[1], col[2], 190))
        # 日期（隔几根标一个，最后一天必标）
        if i % max(1, n // 6) == 0 or i == n - 1:
            lab = seg[i]["date"][5:]
            if not a.bare:
                tw = d.textlength(lab, font=small)
                d.text((cx - tw / 2, h - PAD_B * SS + 10 * SS), lab, font=small, fill=TICK)

    # 量柱区加标签，否则观众不知道底下那一排柱子是什么
    if not a.bare:
        d.text((x0, h - PAD_B * SS - VOL_H * SS - 6 * SS), "成交量", font=small, fill=TICK)

    # 今天这一根加个外框，一眼能找到（bare 的图当底用，不加框）
    if not a.bare:
        cx = x0 + slot * (n - 0.5)
        d.rectangle([cx - bw, ym(hi[-1]) - 8 * SS, cx + bw, ym(lo[-1]) + 8 * SS],
                    outline=(110, 168, 255, 220), width=2 * SS)

    # 左下角：今天涨跌（大字）+ 这 N 日的区间涨跌（小字）
    # 之前把"今天"的涨跌配上"近 20 日"的说明，等于在图上写了个假数字：
    # 11-04 单日 +10.29%，20 日其实是 −16%，两句话差了二十六个百分点。
    prev = float(seg[-2]["close"]) if n >= 2 else cl[-1]
    chg = (cl[-1] / prev - 1) * 100
    span_chg = (cl[-1] / float(seg[0]["close"]) - 1) * 100 if n >= 2 else 0.0
    if not a.bare:
        txt = f"{chg:+.2f}%"
        d.text((x0, 26 * SS), txt, font=big, fill=(UP if chg >= 0 else DOWN))
        x1 = x0 + d.textlength(txt, font=big) + 20 * SS
        d.text((x1, 44 * SS), "今日", font=font, fill=TICK)
        x2 = x1 + d.textlength("今日", font=font) + 16 * SS
        d.text((x2, 50 * SS), f"· 近 {n} 日 {span_chg:+.2f}%", font=small, fill=TICK)
        # **标的角标**（2026-12-30）：和分钟图同一套样式、同一个常量
        _tf = ImageFont.truetype(str(FONT), 30 * SS)
        _tw = d.textlength(TICKER_LABEL, font=_tf)
        _px, _py = 14 * SS, 8 * SS
        _bx1, _by1 = w - PAD_R * SS, 20 * SS + 30 * SS + _py * 2
        d.rounded_rectangle([_bx1 - _tw - _px * 2, _by1 - 30 * SS - _py * 2, _bx1, _by1],
                            radius=10 * SS, fill=(11, 16, 24, 235),
                            outline=(110, 168, 255, 235), width=SS)
        d.text((_bx1 - _tw - _px, _by1 - 30 * SS - _py), TICKER_LABEL, font=_tf,
               fill=(240, 246, 252, 255))

    # 她的成本线：讲盘面那拍的落点——"我这一手在哪儿"，和日 K 同一个坐标系
    xr = w - PAD_R * SS          # 绘图区右缘（上面的 x1 被表头用过，不能复用）
    if False:      # 用户定：日 K 上也不画成本线
        cy = ym(float(a.cost))
        d.line([(x0, cy), (xr, cy)], fill=UP, width=2 * SS)
        lab = f"成本 {float(a.cost):.3f}"
        tw = d.textlength(lab, font=small)
        # 标签放**线下方**：1.235 的挂单线离它只有 20 像素，放上面会压在一起
        d.rectangle([x0 + 8 * SS, cy + 6 * SS, x0 + 8 * SS + tw + 16 * SS, cy + 34 * SS],
                    fill=(11, 16, 24, 235))
        d.text((x0 + 14 * SS, cy + 9 * SS), lab, font=small, fill=UP)

    # 明日三档挂单：同一张图上再叠三根虚线（第二张图用，画面不切）
    for o in ([] if a.bare else (a.orders or [])):
        try:
            price = float(o["price"])
        except (TypeError, ValueError, KeyError):
            continue
        if not (pmin <= price <= pmax):
            continue
        oy = ym(price)
        xx = int(x0)
        while xx < xr:
            d.line([(xx, oy), (min(xx + 10 * SS, xr), oy)], fill=(176, 188, 202, 220),
                   width=2 * SS)
            xx += 18 * SS
        side = "买" if o.get("side") == "buy" else "卖"
        lab = f"挂 {price:.3f} {side}{int(o.get('lots') or 0)}手"
        tw = d.textlength(lab, font=small)
        # 标签一律贴左边：右边是最近六根 K，压上去就看不清了；
        # 三档价格挨得近（1.354/1.278/1.235），往上错开 34 像素，互不重叠。
        d.rectangle([x0 + 8 * SS, oy - 34 * SS, x0 + 8 * SS + tw + 16 * SS, oy - 6 * SS],
                    fill=(11, 16, 24, 235))
        d.text((x0 + 14 * SS, oy - 31 * SS), lab, font=small, fill=(176, 188, 202, 255))

    out = Path(a.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    img.resize((W, H), Image.LANCZOS).save(out)
    print(f"[daily] {a.date} {n} 根｜{seg[0]['date']}~{seg[-1]['date']}｜涨跌 {chg:+.2f}% → {out.name}")


if __name__ == "__main__":
    main()
