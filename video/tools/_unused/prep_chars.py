"""把即梦出的 2048x2048 白底立绘处理成可用素材：
1. 自动识别背景色 -> 生成 alpha
2. 只保留最大连通域（人物），水印和游离元素被丢弃
3. 按包围盒裁切，缩放到统一人物高度
4. 贴到统一画布，底部对齐 + 水平居中
"""

import os
from pathlib import Path

import numpy as np
from PIL import Image
from scipy import ndimage

_HERE = Path(__file__).resolve()
SRC = str(_HERE.parents[2] / "art")               # money/rice/art
DST = str(_HERE.parents[1] / "assets" / "char")   # money/rice/video/ep0/assets/char
NAMES = ["neutral", "smug", "annoyed", "shock", "tired", "focus", "bowl", "chart", "shrug", "wave"]
# 若用户补跑了下跌版图表，自动纳入
for _extra in ("chart_down", "chartup", "chart_up"):
    if os.path.exists(os.path.join(SRC, _extra + ".png")) and _extra not in NAMES:
        NAMES.append(_extra)

CANVAS = 1024
CHAR_H = 900
PAD_BOTTOM = 60
BG_TOL = 30
# 保留的"道具"最小面积：chart 的图表是 68k px，第二大连通域仅 2.9k，20k 是安全分界
PROP_MIN = 20000

os.makedirs(DST, exist_ok=True)


def process(name: str):
    path = os.path.join(SRC, name + ".png")
    im = Image.open(path).convert("RGB")
    a = np.asarray(im).astype(np.int16)
    h, w, _ = a.shape

    corners = np.concatenate(
        [
            a[:60, :60].reshape(-1, 3),
            a[:60, -60:].reshape(-1, 3),
            a[-60:, :60].reshape(-1, 3),
            a[-60:, -60:].reshape(-1, 3),
        ]
    )
    bg = np.median(corners, axis=0)

    fg = np.abs(a - bg).sum(axis=2) > BG_TOL
    fg = ndimage.binary_opening(fg, np.ones((3, 3), bool))

    lab, n = ndimage.label(fg)
    if n == 0:
        return None
    sizes = ndimage.sum(fg, lab, np.arange(1, n + 1))
    main = int(np.argmax(sizes)) + 1
    mask = lab == main
    # 保留足够大的独立道具（如 chart 的图表），丢弃水印/杂点
    props = 0
    for i in range(n):
        if (i + 1) != main and sizes[i] >= PROP_MIN:
            mask |= lab == (i + 1)
            props += 1
    mask = ndimage.binary_fill_holes(mask)
    mask = ndimage.binary_closing(mask, np.ones((5, 5), bool))

    ys, xs = np.where(mask)
    y0, y1, x0, x1 = ys.min(), ys.max(), xs.min(), xs.max()

    rgba = np.zeros((h, w, 4), dtype=np.uint8)
    rgba[..., :3] = np.asarray(im)
    rgba[..., 3] = (mask * 255).astype(np.uint8)

    crop = Image.fromarray(rgba[y0 : y1 + 1, x0 : x1 + 1], "RGBA")
    ch, cw = y1 - y0 + 1, x1 - x0 + 1
    scale = CHAR_H / ch
    nw, nh = max(1, int(round(cw * scale))), CHAR_H
    if nw > CANVAS:
        nh = int(round(nh * CANVAS / nw))
        nw = CANVAS
    crop = crop.resize((nw, nh), Image.LANCZOS)

    canvas = Image.new("RGBA", (CANVAS, CANVAS), (0, 0, 0, 0))
    px = (CANVAS - nw) // 2
    py = CANVAS - nh - PAD_BOTTOM
    canvas.alpha_composite(crop, (max(0, px), max(0, py)))
    canvas.save(os.path.join(DST, name + ".png"))

    dropped = n - 1 - props
    return (name, ch, cw, nw, nh, props, dropped)


print(f"{'name':<12}{'src_h':>7}{'src_w':>7}{'out_w':>7}{'out_h':>7}{'props':>7}{'dropped':>9}")
for name in NAMES:
    try:
        r = process(name)
        if r:
            print(f"{r[0]:<12}{r[1]:>7}{r[2]:>7}{r[3]:>7}{r[4]:>7}{r[5]:>7}{r[6]:>9}")
        else:
            print(f"{name:<12} FAILED (no foreground)")
    except Exception as e:
        print(f"{name:<12} ERROR {e}")
print("done ->", DST)
