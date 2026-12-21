"""把处理后的立绘贴到片子的实际背景色上拼一张验收图。"""

import os
from pathlib import Path

import numpy as np
from PIL import Image

_PROJ = Path(__file__).resolve().parents[1]
CHAR = str(_PROJ / "assets" / "char")
OUT = str(_PROJ / "assets" / "ref" / "char_sheet.png")
Path(OUT).parent.mkdir(parents=True, exist_ok=True)
NAMES = ["neutral", "smug", "annoyed", "shock", "tired", "focus", "bowl", "chart", "shrug", "wave"]

TILE = 400
COLS = 5
BG = (13, 18, 24)  # 与片子背景同色系

rows = (len(NAMES) + COLS - 1) // COLS
sheet = Image.new("RGB", (TILE * COLS, TILE * rows), BG)

for i, n in enumerate(NAMES):
    p = os.path.join(CHAR, n + ".png")
    im = Image.open(p).convert("RGBA").resize((TILE, TILE), Image.LANCZOS)
    x, y = (i % COLS) * TILE, (i // COLS) * TILE
    sheet.paste(im, (x, y), im)

sheet.save(OUT)
print("saved", OUT, sheet.size)
