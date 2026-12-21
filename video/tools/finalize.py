"""把一期的成品收进 `video/episodes/<date>/` —— 一个目录就是全部交付。

为什么合并：原来是三份互相指向的目录——
`renders/`（成片）、`publish/<date>/`（硬链接 + 封面）、`episodes/<date>/`（台本/页面/数据），
同一期东西散在三处，改一次要同步三次，2026-11-05 就出现过"投稿包里的标题是旧的"。

现在：**一期 = 一个目录**。

    episodes/2026-11-05/
        股怪日记 - Day 2 - 标题.mp4      成片
        cover_day2.png                   封面 1920×1080
        cover_day2_bili.jpg              封面 1146×860（B 站用）
        index.html  script.json          页面与台本
        decisions.json  facts.json  facts_news.json
        meta.json                        段数/字数/时长/音量

用法：
    python video/tools/finalize.py --date 2026-11-05
    python video/tools/finalize.py --date 2026-11-05 --from-renders   # 把刚渲染的球挪进来
"""

from __future__ import annotations

import argparse
import json
import shutil
from pathlib import Path

from PIL import Image

V = Path(__file__).resolve().parents[1]
RICE = V.parent
EPS = V / "episodes"
COVERS = V / "assets" / "cover"
RENDERS = V / "renders"


def load(p: Path) -> dict:
    try:
        return json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}
    except Exception:
        return {}


def bili_cover(png: Path, dst: Path) -> None:
    """B 站封面 1146×860，居中裁切。"""
    im = Image.open(png).convert("RGB")
    tw, th = 1146, 860
    sc = max(tw / im.width, th / im.height)
    im = im.resize((int(im.width * sc) + 1, int(im.height * sc) + 1), Image.LANCZOS)
    x = (im.width - tw) // 2
    y = (im.height - th) // 2
    im.crop((x, y, x + tw, y + th)).save(dst, quality=92)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", required=True)
    ap.add_argument("--from-renders", action="store_true", help="把刚渲染出的 mp4 挪进来")
    ap.add_argument("--script", default="", help="台本路径（补历史期时用归档那份）")
    a = ap.parse_args()
    d = a.date
    ep = EPS / d
    ep.mkdir(parents=True, exist_ok=True)

    sc = load(Path(a.script) if a.script else (V / "script.json"))
    title = (sc.get("title") or "").strip()
    label = (sc.get("episode_label") or "").strip()
    if not label:
        meta = load(ep / "meta.json")
        label = meta.get("label") or f"Day {d}"
    stem = (f"股怪日记 - {label} - {title}" if title
            else f"股怪日记 - {label} - {d}")

    # 1) 成片
    if a.from_renders:
        cands = sorted(RENDERS.glob("*.mp4"), key=lambda p: p.stat().st_mtime)
        if not cands:
            raise SystemExit("renders/ 里没有 mp4")
        dst = ep / f"{stem}.mp4"
        dst.unlink(missing_ok=True)
        shutil.move(str(cands[-1]), str(dst))
        print(f"成片 → {dst.name}")

    # 2) 封面
    short = label.lower().replace(" ", "")
    png = COVERS / f"cover_{short}.png"
    if png.exists():
        shutil.copy2(png, ep / f"cover_{short}.png")
        bili_cover(png, ep / f"cover_{short}_bili.jpg")
        print(f"封面 → cover_{short}.png / cover_{short}_bili.jpg")

    # 3) 台本与页面
    for src, dst in ((V / "index.html", "index.html"),
                     (Path(a.script) if a.script else V / "script.json", "script.json"),
                     (V / "data" / f"decisions_{d}.json", "decisions.json"),
                     (V / "data" / f"facts_{d}.json", "facts.json"),
                     (V / "data" / "facts_news.json", "facts_news.json")):
        if src.exists() and src.resolve() != (ep / dst).resolve():
            (ep / dst).write_bytes(src.read_bytes())

    print(f"[finalize] {ep}｜{stem}")
    for p in sorted(ep.iterdir()):
        print(f"   {p.name}")


if __name__ == "__main__":
    main()
