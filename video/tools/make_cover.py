"""生成 B 站封面（1920×1080 / 1146×717）。

**封面第一行最醒目的文本就是视频标题**——两边必须是同一句话，
否则观众点进来会觉得被骗。

标题按句号/逗号断成两行排版，字号自适应到不压到立绘为止。

用法：
  python make_cover.py
  python make_cover.py --title "我主人把一百万亏到一万。我替他做回一百万"
"""

import argparse
import re
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

V = Path(__file__).resolve().parents[1]
PROP = V / 'assets' / 'prop'
CHAR = V / 'assets' / 'char'
FONT = V / 'assets' / 'fonts' / 'Dengb.ttf'
OUT = V / 'assets' / 'cover'

W, H = 1440, 1080   # 4:3
TITLE = '我主人把一百万亏到一万 我替他做回一百万'

# 长句劈分时，断点别落在这些字后面（连词/介词/主语留在行尾很难读）
_LINK = "和与跟同把从对给让使在就也都还又而但我你他她它"


def split_title(t: str) -> list:
    """断成 2~3 行；**封面上的字不带标点**，逗号只当换行。

    规则（2026-11-06 定，11-10 补）：
      - 逗号 / 句号 / 分号 / 顿号 / 空白 = 断行（它们本来就是句读）
      - **「？」和「！」保留**：它们往往是标题的骨头（"我陷入循环了吗？"），删了意思就变。
        它们只断句、不断行——字符留在句尾。
      - 其余标点（引号、括号、破折号、省略号…）一律删掉

    「倒行」：问号感叹号不进食断行集。所以「明天会涨吗？我不信！」→ 两行，问号感叹号都还在。
    """
    # `<` `>` 保留：颜文字（`>_<`、`orz`）是标题的一部分，删了就成了一个孤零零的下划线。
    # 文件名安全由 `run_daily` 那层负责（它把半角 `<` `>` 转成全角的 `＜` `＞`）。
    t = re.sub(r"[^\w\u4e00-\u9fff，,。；;、？！\s<>]+", "", t or "")
    # 先按「？」「！」断句、**标点留在句尾**（`(?<=[？！])` 零宽断言，不会吃掉它们），
    # 再按逗号等断行。这样「明天会涨吗？我不信」不会从"吗"后面被劈开。
    parts = []
    for seg in re.split(r"(?<=[？！])", t):
        parts += [p.strip() for p in re.split(r"[，,。；;、\s]+", seg) if p.strip()]
    out = []
    for seg in parts:
        if "把" in seg and len(seg) > 8 and len(seg.split("把", 1)[0]) >= 3:
            a, b = seg.split("把", 1)
            out += [a, "把" + b]
        elif len(seg) > 10:
            # 阈值 8 → 10（2026-11-20）：9 个字的「我们都有美好的未来」被从"都"前面劈成
            # "我们 / 都有美好的未来"——它不是真的长到放不下，只是刚好过了 8。
            # 现在只有明显放不下的才拆，拆的时候同样避开连词/介词。
            k = len(seg) // 2
            # 断点别把连词/介词留在行尾（"怎么感觉和 / 昨天一模一样" 很难读），
            # 在中点附近找最近的那个，把断点挪到它前面。
            for d in (0, 1, -1, 2, -2):
                i = k + d
                if 1 <= i < len(seg) and seg[i] in _LINK:
                    k = i
                    break
            out += [seg[:k], seg[k:]]
        else:
            out.append(seg)
    return out or ["—"]


def gradient() -> Image.Image:
    img = Image.new('RGB', (W, H), (8, 12, 18))
    d = ImageDraw.Draw(img)
    for y in range(H):
        t = y / H
        d.line([(0, y), (W, y)], fill=(int(20 - 12 * t), int(32 - 20 * t), int(48 - 30 * t)))
    return img


def grid(img: Image.Image) -> None:
    d = ImageDraw.Draw(img, 'RGBA')
    for x in range(0, W, 84):
        d.line([(x, 0), (x, H)], fill=(110, 168, 255, 10))
    for y in range(0, H, 84):
        d.line([(0, y), (W, y)], fill=(110, 168, 255, 10))


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument('--out', default=str(OUT / 'cover_day0.png'))
    ap.add_argument('--title', default=TITLE)
    ap.add_argument('--kicker', default='')
    ap.add_argument('--label', default='')
    ap.add_argument('--foot', default='科技战士鲸鱼娘')
    ap.add_argument('--char', default='focus.png')
    ap.add_argument('--bg', default='daily_20.png', help='封面底图（prop 目录下的文件名）')
    a = ap.parse_args()

    img = gradient()
    grid(img)

    # 底图优先用**当天的**近 20 日 K：原来钉死在 kc50_h2_full.png 上，
    # 那是两周前的一张图，每天封面长得一模一样，看着像没换过。
    bg_p = PROP / (a.bg or 'daily_20.png')
    if not bg_p.exists():
        bg_p = PROP / 'kc50_h2_full.png'
    chart = Image.open(bg_p).convert('RGBA')
    cw = 1180
    chart = chart.resize((cw, int(chart.height * cw / chart.width)), Image.LANCZOS)
    # 让日K 整体半透明，避免它的底色在画面上留一块硬边矩形
    chart = chart.filter(ImageFilter.GaussianBlur(2))
    chart.putalpha(chart.getchannel('A').point(lambda a: int(a * 0.42)))
    img = img.convert('RGBA')
    img.alpha_composite(chart, (-60, 250))
    img = img.convert('RGB')
    veil = Image.new('RGBA', (W, H), (6, 9, 13, 132))
    img = Image.alpha_composite(img.convert('RGBA'), veil).convert('RGB')

    ch = Image.open(CHAR / a.char).convert('RGBA')
    chh = 700
    ch = ch.resize((int(ch.width * chh / ch.height), chh), Image.LANCZOS)
    chx = W - ch.width - 28
    img.paste(ch, (chx, H - chh - 10), ch)

    d = ImageDraw.Draw(img)
    x = 84
    avail = chx - x - 34

    # 没给标题就用日期当大字——流程不等人给标题
    # 标题由人给；没给就用日期（run_daily 会把日期传进来），绝不画一片空白
    lines = split_title((a.title or '').strip() or '—')
    size = 96
    while size > 40:
        f = ImageFont.truetype(str(FONT), size)
        if max(d.textlength(s, font=f) for s in lines) <= avail:
            break
        size -= 4
    f_title = ImageFont.truetype(str(FONT), size)
    f_kick = ImageFont.truetype(str(FONT), 42)
    f_foot = ImageFont.truetype(str(FONT), 32)

    kicker = a.kicker or (f'股怪日记 · {a.label}' if a.label else '股怪日记')
    d.text((x, 104), kicker, font=f_kick, fill=(132, 146, 160))

    y = 186
    for i, s in enumerate(lines):
        d.text((x, y), s, font=f_title,
               fill=(255, 255, 255) if i == 0 else (198, 212, 228))
        y += int(size * 1.34)

    d.line([(x, 946), (x + 520, 946)], fill=(110, 168, 255, 160), width=5)
    d.text((x, 974), a.foot, font=f_foot, fill=(199, 211, 223))

    out = Path(a.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    img.save(out)
    img.resize((1146, 860), Image.LANCZOS).save(out.with_name(out.stem + '_bili.jpg'), quality=92)
    print(f'cover → {out}  (标题 {size}px, {len(lines)} 行)')
    for s in lines:
        print('   ', s)


if __name__ == '__main__':
    main()
