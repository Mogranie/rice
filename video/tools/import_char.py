"""把新画好的立绘收进素材目录：白底去干净、右下角水印清掉、缩到 1024。

用法：
    python tools/import_char.py --in art/sad.png --name sad
    python tools/import_char.py --in art/determined.png --name determined

为什么要这一步：现有的十张都是**透明底**（64% 像素透明），直接拿白底图去合成，
画面里会是一个白方块。右下角还有生成工具的水印，得一起清掉。
"""

from __future__ import annotations

import argparse
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

RICE = Path(__file__).resolve().parents[2]
CHAR = RICE / "video" / "assets" / "char"


def import_one(src: Path, name: str, size: int = 1024, corner: int = 260) -> Path:
    im = Image.open(src).convert("RGB")
    w, h = im.size
    marked = im.copy()
    # 从四角往里灌：只吃掉"和边缘连通、且接近白"的区域，
    # 所以衣服上的白、高光都不会被误伤。
    fill = (255, 0, 255)
    for xy in ((0, 0), (w - 1, 0), (0, h - 1), (w - 1, h - 1)):
        ImageDraw.floodfill(marked, xy, fill, thresh=26)
    arr = np.asarray(marked).astype(int)
    hole = (arr[:, :, 0] > 250) & (arr[:, :, 1] < 10) & (arr[:, :, 2] > 250)

    out = Image.open(src).convert("RGBA")
    a = np.asarray(out).copy()
    a[:, :, 3] = np.where(hole, 0, 255)

    # 右下角水印：那块区域一律清空（人物脚下不在那个角上）
    a[int(h * 0.90):, int(w * 0.78):, 3] = 0      # 生成工具的水印就在右下这个角
    out = Image.fromarray(a, "RGBA")

    out = out.resize((size, size), Image.LANCZOS)
    dst = CHAR / f"{name}.png"
    out.save(dst, optimize=True)
    trans = (np.asarray(out)[:, :, 3] < 10).mean() * 100
    print(f"{src.name} → {dst.name}｜{size}×{size}｜透明 {trans:.1f}%｜{dst.stat().st_size // 1024} KB")
    return dst


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--in", dest="src", required=True)
    ap.add_argument("--name", required=True)
    a = ap.parse_args()
    import_one(Path(a.src), a.name)


if __name__ == "__main__":
    main()
