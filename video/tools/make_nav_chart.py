"""画「累计盈亏」折线：从接手的一万块算起，到今天。

片尾用它替代重复的净值卡——片头回答"离目标多远"，片尾回答"这一路怎么走过来的"。

数据：`trade/nav_history.jsonl`（每期收盘由 run_daily 追加一行）。
盈亏 = 净值 − 10,000，0 基线。A 股习惯：赚红亏绿。

输出透明底 PNG，直接叠在深色页面上。

用法：
  python make_nav_chart.py                      # 到今天
  python make_nav_chart.py --out xxx.png
"""

import argparse
import json
import math
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[1]          # rice/video
RICE = ROOT.parent                                  # rice
FONT = ROOT / "assets" / "fonts" / "Deng.ttf"
OUT_DIR = ROOT / "assets" / "prop"

sys.stdout.reconfigure(encoding="utf-8", errors="replace")

W, H = 1600, 760
SS = 2
PAD_L, PAD_R, PAD_T, PAD_B = 90, 170, 120, 110

RED = (239, 92, 96, 255)
GRN = (62, 191, 127, 255)
GRID = (139, 153, 168, 40)
TXT = (139, 153, 168, 200)
BASE = (200, 210, 224, 90)
START = 10_000.0


def load_history(path: Path) -> list:
    rows = []
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            if line.strip():
                r = json.loads(line)
                if r.get("date") and r.get("nav") is not None:
                    rows.append({"date": r["date"], "nav": float(r["nav"])})
    rows.sort(key=lambda r: r["date"])
    return rows


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--history", default=str(RICE / "trade" / "nav_history.jsonl"))
    ap.add_argument("--out", default=str(OUT_DIR / "nav_curve.png"))
    ap.add_argument("--start", type=float, default=START, help="本金基线，默认一万")
    a = ap.parse_args()

    rows = load_history(Path(a.history))
    if not rows:
        print("[nav] nav_history 为空，跳过")
        return

    pnl = [r["nav"] - a.start for r in rows]
    cur = pnl[-1]
    # **颜色固定，不跟当前盈亏走**（2026-12-11）：
    # 一涨一跌就换色，读者会以为颜色代表每天的涨跌，其实它只代表最后一刻的正负。
    # 这条线讲的是"从一万走到哪儿"，颜色定死，读起来更稳。
    col = RED

    # y 轴：贴着数据给范围（不是对称）——两个点的时候，对称轴会把半个画面空掉。
    # 0 基线一定要在图里：赚还是亏，观众第一眼要看得出来。
    hi = max(max(pnl), 0.0)
    lo = min(min(pnl), 0.0)
    span = max(hi - lo, 50.0)
    y_hi = math.ceil((hi + span * 0.22) / 10) * 10      # 刻度取整到 10，别出现 +60/-8 这种怪数字
    y_lo = math.floor((lo - span * 0.14) / 10) * 10

    w, h = W * SS, H * SS
    img = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    font = ImageFont.truetype(str(FONT), 26 * SS)
    small = ImageFont.truetype(str(FONT), 22 * SS)
    big = ImageFont.truetype(str(FONT), 48 * SS)

    x0, x1 = PAD_L * SS, w - PAD_R * SS
    y0, y1 = PAD_T * SS, h - PAD_B * SS

    def ymap(v):
        return y1 - (v - y_lo) / (y_hi - y_lo) * (y1 - y0)

    # 网格：0 基线 + 上下界，刻度写在右边，左边留给标题
    for v in (y_hi, y_lo, 0.0):
        y = ymap(v)
        d.line([(x0, y), (x1, y)], fill=BASE if v == 0 else GRID, width=max(2, SS))
        label = f"{v:+,.0f}" if v else "0"
        d.text((x1 + 16 * SS, y - 12 * SS), label, font=small, fill=TXT)

    n = len(rows)
    step = (x1 - x0) / max(1, n - 1) if n > 1 else 0

    def xmap(i):
        return (x0 + x1) / 2 if n == 1 else x0 + step * i

    pts = [(xmap(i), ymap(v)) for i, v in enumerate(pnl)]
    if len(pts) > 1:
        d.line(pts, fill=col, width=max(4, 3 * SS), joint="curve")
    # **只留折线，不画点**（2026-12-08）。日期一多，点连成一片珠子，
    # 反而看不出趋势——折线本身已经把每个点表达完了。
    # 末端那个点保留：它标的是"现在的位置"，是这一屏的主角。
    if n > 1:
        _lx, _ly = pts[-1]
        _r = 8 * SS
        d.ellipse([_lx - _r, _ly - _r, _lx + _r, _ly + _r], fill=col)

    # **不画横轴日期标签**（2026-12-08）。天数一多必然重叠，
    # 而"这份曲线是几段日子"用不着横轴说——右上角有当前值，左侧有纵轴刻度。
    # 真要读某一天，回看原片比读一行小字靠谱。

    # 标题与当前值
    d.text((x0, 30 * SS), "累计盈亏", font=font, fill=TXT)
    d.text((x0, 64 * SS), f"{cur:+,.2f}", font=big, fill=col)
    # 不写"第几天"：Day 0 算不算第一天、试跑算不算，怎么数都有瑕疵——
    # 标题里一个会被评论区纠错的编号，不如不写。

    out = Path(a.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    img.resize((W, H), Image.LANCZOS).save(out)
    print(f"[nav] {n} 天｜累计 {cur:+,.2f}｜区间 {y_lo:+,.0f} ~ {y_hi:+,.0f} → {out.name}")


if __name__ == "__main__":
    main()
