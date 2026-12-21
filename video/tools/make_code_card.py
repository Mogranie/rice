"""画一张「我的交易系统」卡片：三段来历 + 当前程序的正文。

## 为什么要有这张图

TODO 里「改策略那天要展示程序」挂了很久（★）。这一期是她第一次主动交代系统，
缺的正是一个**代码视觉**：观众要看见那确实是一段程序，不是她嘴上说的。

## 分工

**画面给代码，她讲意图。** 程序正文原样上图（带行号、关键字着色），
她在台词里不逐行念——念代码是规则实现报告，讲"为什么这么写"才是人话。

## 版式（1600×900，和其它图同一张画布）

    ┌──────────────────────────────────────────┐
    │ 我的交易系统                    v1 · 11-17 │
    │ ① 随手挂  ② 日线程序化  ③ 一天调很多次      │  ← 三段来历
    ├──────────────────────────────────────────┤
    │  1  def decide(bars, acct):              │
    │  2      ...                              │  ← 程序正文，等宽、带行号
    └──────────────────────────────────────────┘

用法：
    python make_code_card.py --src strategy/current.py \
        --title "我的交易系统" --sub "2026-11-17 起" --out system.png
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

sys.stdout.reconfigure(encoding="utf-8", errors="replace")

ROOT = Path(__file__).resolve().parents[1]
FONT = ROOT / "assets" / "fonts" / "Deng.ttf"
MONO = None                      # 等宽字体在 Windows 上现找，找不到退回 Deng

W, H = 1600, 900
SS = 2                           # 超采样倍数，缩回 1600×900
BG = (13, 17, 23, 255)
PANEL = (11, 16, 24, 255)
FG = (200, 210, 224, 255)
DIM = (120, 134, 152, 255)
ACCENT = (255, 128, 150, 255)    # 和买点同色
ACCENT2 = (104, 232, 186, 255)   # 和卖点同色
LINE = (34, 44, 58, 255)

KEYWORDS = {"def", "return", "if", "elif", "else", "for", "in", "and", "or", "not",
            "try", "except", "while", "break", "continue", "None", "True", "False",
            "int", "float", "max", "min", "abs", "round", "sum", "len", "range"}

DEFAULT_ERAS = [("① 随手挂", "11-03 ~ 11-05"),
                ("② 日线程序化", "11-06 ~ 11-16"),
                ("③ 日内程序化", "11-17 起")]


def mono_font(size: int):
    """找一个等宽字体。找不到就用 Deng（中文能显示，但代码对不齐）。"""
    for name in ("consola.ttf", "cour.ttf", "lucon.ttf"):
        for root in (Path(r"C:\Windows\Fonts"),):
            p = root / name
            if p.exists():
                try:
                    return ImageFont.truetype(str(p), size)
                except Exception:
                    continue
    return ImageFont.truetype(str(FONT), size)


# 伪代码的轻染色：只标三类，多了就成彩虹，读起来更累
PSEUDO_KW = ("if", "else", "return", "and", "or", "not", "for", "in", "def")
_TOK = re.compile(r"(#[^\n]*)|([<>]=?|==|!=|→|×|÷)|(\d+(?:\.\d+)?%?)"
                  r"|\b(" + "|".join(PSEUDO_KW) + r")\b")


def _pseudo_tokens(line: str) -> list[tuple[str, tuple]]:
    """把一行伪代码拆成 [(片段, 颜色)]。注释整段淡出到行尾。"""
    out, pos = [], 0
    for m in _TOK.finditer(line):
        if m.start() > pos:
            out.append((line[pos:m.start()], FG))
        if m.group(1):
            out.append((m.group(1), (96, 112, 130, 255)))     # 注释
            return out                                        # 其后全是注释
        elif m.group(2):
            out.append((m.group(2), ACCENT2))                 # 比较/运算符
        elif m.group(3):
            out.append((m.group(3), (255, 190, 120, 255)))    # 数字
        else:
            out.append((m.group(4), ACCENT))                  # 关键字
        pos = m.end()
    if pos < len(line):
        out.append((line[pos:], FG))
    return out


def draw_code(d: ImageDraw.ImageDraw, lines: list[str], box, font, small,
              paint: bool = True) -> None:
    """代码块。

    `paint=False` 是**伪代码**模式：不写行号、也不按语法逐词着色，
    只标三类——注释、比较/运算符、数字、关键字。伪代码不是给人 debug 的，
    是给人一眼看懂"它在干什么"的；上满语法色反而会让人去认字面细节。
    """
    x0, y0, x1, y1 = box
    # 行距要卡着画框算：伪代码 28 行、框高约 1276px(SS=2)，46px 只能放 27 行，最后一笔会被切。
    lh = font.size + (8 if paint else 6)
    max_lines = max(1, (y1 - y0) // lh)
    # 一个缩进层级（4 空格）= 一个字宽。中文字是全角定宽，用它当标尺最直观。
    _step = font.size * 0.92
    for i, raw in enumerate(lines[:max_lines]):
        y = y0 + i * lh
        y = int(round(y))
        indent = len(raw) - len(raw.lstrip())
        level = indent // 4
        if paint:
            d.text((x0, y), f"{i + 1:>3}", font=small, fill=DIM)
            x = x0 + 52
            # 注释整行淡出
            if raw.strip().startswith("#"):
                d.text((x, y), raw, font=font, fill=(96, 112, 130, 255))
                continue
            # 逐词上色：字符串 → 数字 → 关键字 → 其它
            for tok in re.split(r"('[^']*'|\"[^\"]*\"|\b\d+(?:\.\d+)?\b|\w+|.)", raw):
                if not tok:
                    continue
                if tok.startswith(("'", '"')):
                    col = ACCENT2
                elif re.fullmatch(r"\d+(?:\.\d+)?", tok):
                    col = (255, 190, 120, 255)
                elif tok in KEYWORDS:
                    col = ACCENT
                else:
                    col = FG
                d.text((x, y), tok, font=font, fill=col)
                x += d.textlength(tok, font=font)
        else:
            # 伪代码：**缩进就是逻辑**，必须真的缩进，不然整段拍平成一坨。
            # 左边留出 52px：原来贴到框边只有 18px，看着"顶着"画框（2026-11-17 改）。
            x = x0 + 52 + level * _step
            if level > 0:
                # 每个层级一条细竖线，把层级关系画出来
                for lv in range(level):
                    bx = x0 + 52 + lv * _step + _step * 0.35
                    d.line([(bx, y + 3), (bx, y + lh - 7)], fill=LINE, width=2)
            for seg, col in _pseudo_tokens(raw.strip()):
                d.text((x, y), seg, font=font, fill=col)
                x += d.textlength(seg, font=font)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--src", default="", help="要展示的程序文件（源码模式）")
    ap.add_argument("--pseudo", default="",
                    help="伪代码 JSON（字符串数组）或 .txt。给了就走伪代码模式——"
                         "**画面优先用这个**：源码是给机器看的，观众要的是它大概在干什么")
    ap.add_argument("--title", default="我的交易系统")
    ap.add_argument("--sub", default="")
    ap.add_argument("--version", default="",
                    help="可选的版本胶囊。片尾回首往事那一段用的是「三段来历」，这个留空")
    ap.add_argument("--eras", default="", help="三段来历的 JSON：[[标题, 日期], ...]")
    ap.add_argument("--max-lines", type=int, default=34)
    ap.add_argument("--out", required=True)
    a = ap.parse_args()

    pseudo = None
    if a.pseudo:
        p = Path(a.pseudo)
        if p.exists():
            raw = p.read_text(encoding="utf-8-sig")
            if p.suffix.lower() == ".json":
                pseudo = [str(x) for x in json.loads(raw)]
            else:
                pseudo = [ln for ln in raw.splitlines()]
        else:
            print(f"[code_card] ⚠ 伪代码文件不存在：{p}")

    if pseudo:
        # 伪代码模式：保留空行（空行是分段，删了会挤成一坨）
        body = [ln.rstrip() for ln in pseudo][: a.max_lines]
        paint = False
    else:
        if not a.src:
            raise SystemExit("要么给 --pseudo，要么给 --src")
        src = Path(a.src).read_text(encoding="utf-8").splitlines()
        # 只展示正文，不要文件头那堆说明——观众要看见"这是一段程序"
        body = [ln for ln in src if ln.strip()][: a.max_lines]
        paint = True

    # 三段来历：给了就用给的，没给用默认；显式给 "[]" 表示不放这一段
    # **默认不画三段来历**（2026-12-10）：讲"这一次改了什么"的卡片上，
    # 三条历史阶段是噪声。需要它的时候显式传 --eras。
    eras = json.loads(a.eras) if a.eras else []

    w, h = W * SS, H * SS
    img = Image.new("RGB", (w, h), BG)
    d = ImageDraw.Draw(img)

    f_title = ImageFont.truetype(str(FONT), 40 * SS)
    f_sub = ImageFont.truetype(str(FONT), 22 * SS)
    f_era = ImageFont.truetype(str(FONT), 24 * SS)
    f_era_sub = ImageFont.truetype(str(FONT), 18 * SS)
    # 源码用等宽字体（要对齐括号）；**伪代码用中文字体**——
    # Consolas 没有中文字形，中文全渲成方框（2026-11-16 第一版就是这么废的）。
    # 中文字符本身是全角定宽，用 Deng 反而天然对齐。
    f_code = mono_font(19 * SS) if paint else ImageFont.truetype(str(FONT), 19 * SS)
    f_ln = mono_font(15 * SS)

    # 版式：标题 + 副标题 + 版本胶囊（靠左，避开页面右上角的日期）→ 三段来历 → 代码块。
    #
    # **三段来历是给片子用的，不是给策略提示词用的。**
    # 给 LLM 的 `PROMPT_STRATEGY` 里这一版叫「第一版」（免得她去翻旧账）；
    # 但片尾回首往事时，观众要看的是这三步怎么走过来的。两处口径不同，是故意的。
    d.text((40 * SS, 30 * SS), a.title, font=f_title, fill=FG)
    _x = 40 * SS + d.textlength(a.title, font=f_title) + 20 * SS
    if a.sub:
        d.text((_x, 50 * SS), a.sub, font=f_sub, fill=DIM)
        _x += d.textlength(a.sub, font=f_sub) + 22 * SS
    if a.version:
        _vf = ImageFont.truetype(str(FONT), 22 * SS)
        _vw = d.textlength(a.version, font=_vf)
        d.rounded_rectangle([_x, 38 * SS, _x + _vw + 30 * SS, 38 * SS + 36 * SS],
                            radius=18 * SS, fill=(20, 28, 38, 255),
                            outline=ACCENT, width=2 * SS)
        d.text((_x + 15 * SS, 42 * SS), a.version, font=_vf, fill=ACCENT)

    # 三段来历：最后一段高亮（"现在"）
    y = 100 * SS
    seg_w = (W - 80) // max(1, min(3, len(eras)))
    for i, item in enumerate(eras[:3]):
        name, when = (item[0], item[1]) if isinstance(item, (list, tuple)) else (str(item), "")
        x = (40 + i * seg_w) * SS
        now = (i == len(eras[:3]) - 1)
        d.rounded_rectangle([x, y, x + (seg_w - 16) * SS, y + 66 * SS], radius=10 * SS,
                            fill=(20, 28, 38, 255) if now else PANEL,
                            outline=ACCENT if now else LINE,
                            width=(2 * SS) if now else SS)
        d.text((x + 16 * SS, y + 10 * SS), name, font=f_era, fill=ACCENT if now else FG)
        d.text((x + 16 * SS, y + 40 * SS), when, font=f_era_sub, fill=DIM)

    # 代码块
    cy0 = (y // SS + 66 + 22) * SS if eras else 96 * SS
    d.rounded_rectangle([40 * SS, cy0, (W - 40) * SS, (H - 32) * SS],
                        radius=12 * SS, fill=PANEL, outline=LINE, width=SS)
    # **字号自适应：让这段文字把内容区填满**（2026-12-10）。
    # 原来写死 19*SS，只有几行时下面一大片空白，看着像没画完。
    # 做法：二分找最大的字号，使 (行数×行高) 和 (最长行的宽度) 都不溢出。
    _bx0, _by0, _bx1, _by1 = (56 * SS, cy0 + 18 * SS, (W - 56) * SS, (H - 44) * SS)
    _avail_h = _by1 - _by0
    _avail_w = _bx1 - _bx0

    def _fits(sz: int) -> bool:
        _f = mono_font(sz) if paint else ImageFont.truetype(str(FONT), sz)
        _lh = sz + (8 if paint else 6)
        if len(body) * _lh > _avail_h:
            return False
        for _ln in body:
            if d.textlength(_ln, font=_f) > _avail_w:
                return False
        return True

    _lo, _hi, _best = 10 * SS, 96 * SS, 10 * SS
    while _lo <= _hi:
        _mid = (_lo + _hi) // 2
        if _fits(_mid):
            _best, _lo = _mid, _mid + 1
        else:
            _hi = _mid - 1
    f_code = mono_font(_best) if paint else ImageFont.truetype(str(FONT), _best)
    draw_code(d, body, (_bx0, _by0, _bx1, _by1),
              f_code, f_ln, paint=paint)

    out = img.resize((W, H), Image.LANCZOS)
    p = Path(a.out)
    p.parent.mkdir(parents=True, exist_ok=True)
    out.save(p)
    print(f"[code_card] {'伪代码' if not paint else '源码'} {len(body)} 行 · "
          f"{len(eras[:3])} 段来历 → {p}")


if __name__ == "__main__":
    main()
