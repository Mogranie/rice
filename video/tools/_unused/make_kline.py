"""生成 K 线示意图（A 股约定：红涨绿跌）。

输出 RGBA 透明底 PNG，可直接叠到深色画面上，无需抠图。
不追求真实数据，只追求"一眼是 K 线、方向正确、风格统一"。
"""

import os
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

W, H = 1440, 820
SS = 2  # 超采样倍数
PAD_X, PAD_Y = 96, 96

RED = (239, 92, 96, 255)     # A 股：涨
GRN = (62, 191, 127, 255)    # A 股：跌
AXIS = (139, 153, 168, 70)   # 极淡的坐标轴

OUT_DIR = str(Path(__file__).resolve().parents[1] / "assets" / "prop")

N_CANDLES = 36
BODY_RATIO = 0.68


def make_series(kind: str, n: int = N_CANDLES, seed: int = 7):
    rng = np.random.default_rng(seed)
    vol = 0.0200
    # 先定终点涨幅，再把对数收益平移成该总和 —— 保证方向不被随机波动吃掉
    if kind == "up":
        target, vol = np.log(1.52), 0.0200
    elif kind == "down":
        target, vol = np.log(0.60), 0.0200
    else:  # chop：横盘偏跌，来回震荡
        target, vol = np.log(0.72), 0.0340
    logr = rng.normal(0.0, vol, n)
    logr = logr - logr.mean() + target / n
    close = 100.0 * np.exp(np.cumsum(logr))
    open_ = np.concatenate([[100.0], close[:-1]])

    body_hi = np.maximum(open_, close)
    body_lo = np.minimum(open_, close)
    wu = np.abs(rng.normal(0, 0.0060, n)) * close
    wd = np.abs(rng.normal(0, 0.0060, n)) * close
    high = body_hi + wu
    low = body_lo - wd
    return open_, close, high, low


def draw(kind: str, fname: str, n: int = N_CANDLES, seed: int = 7):
    open_, close, high, low = make_series(kind, n, seed)

    w, h = W * SS, H * SS
    img = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)

    pmin, pmax = low.min(), high.max()
    span = pmax - pmin

    def ymap(p):
        return h - PAD_Y * SS - (p - pmin) / span * (h - 2 * PAD_Y * SS)

    slot = (w - 2 * PAD_X * SS) / n
    bw = max(4, int(slot * BODY_RATIO))
    wick_w = max(2, int(SS * 1.8))

    for i in range(n):
        cx = PAD_X * SS + slot * (i + 0.5)
        col = RED if close[i] >= open_[i] else GRN

        y_hi, y_lo = ymap(high[i]), ymap(low[i])
        d.line([(cx, y_hi), (cx, y_lo)], fill=col, width=wick_w)

        y_o, y_c = ymap(open_[i]), ymap(close[i])
        top, bot = min(y_o, y_c), max(y_o, y_c)
        if bot - top < SS * 2:  # 十字星：保证身体可见
            mid = (top + bot) / 2
            top, bot = mid - SS, mid + SS
        d.rectangle([cx - bw / 2, top, cx + bw / 2, bot], fill=col)

    ax_w = max(2, SS)
    d.line([(PAD_X * SS, h - PAD_Y * SS), (w - PAD_X * SS, h - PAD_Y * SS)], fill=AXIS, width=ax_w)
    d.line([(PAD_X * SS, PAD_Y * SS), (PAD_X * SS, h - PAD_Y * SS)], fill=AXIS, width=ax_w)

    out = img.resize((W, H), Image.LANCZOS)
    os.makedirs(OUT_DIR, exist_ok=True)
    p = os.path.join(OUT_DIR, fname)
    out.save(p)
    reds = int((close >= open_).sum())
    print(
        f"{fname:<16} candles={n} red={reds} green={n - reds} "
        f"first={close[0]:.1f} last={close[-1]:.1f} -> {p}"
    )


draw("up", "chart_up.png", seed=7)
draw("down", "chart_down.png", seed=11)
draw("chop", "chart_chop.png", n=52, seed=23)
