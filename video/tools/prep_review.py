"""给子代理准备评审материал：三期成片的抽帧 + 完整台词。

产物在 `review_materials/`：
    <期>/frames/*.png    按段落起点抽的帧
    <期>/lines.md        台词全文（段/节拍/表情）
"""
from __future__ import annotations

import json
import subprocess
from pathlib import Path

V = Path(__file__).resolve().parents[1]
OUT = Path(__file__).resolve().parents[2] / "review_materials"

EPISODES = {
    "day0": "Day 0",
    "2026-11-04": "Day 1",
    "2026-11-05": "Day 2",
}

for folder, label in EPISODES.items():
    ep = V / "episodes" / folder
    sc = json.loads((ep / "script.json").read_text(encoding="utf-8"))
    mp4 = next(ep.glob("*.mp4"))
    d = OUT / folder
    (d / "frames").mkdir(parents=True, exist_ok=True)

    # 台词全文
    L = [f"# {label} · 台词全文", "",
         f"- 标题：{sc.get('title')}",
         f"- 段数：{len(sc['beats'])}｜字数：{sum(len(b['text']) for b in sc['beats'])}"
         f"｜时长：{sc.get('total')}s", ""]
    for b in sc["beats"]:
        t0 = float(b.get("start") or 0)
        L.append(f"## {b['beat']} · {b.get('section')}  [{t0:.1f}s]  表情：{b.get('emotion')}")
        L.append("")
        L.append(b["text"])
        L.append("")
    (d / "lines.md").write_text("\n".join(L), encoding="utf-8", newline="\n")

    # 抽帧：每段起点 + 段中点
    ts = []
    for b in sc["beats"]:
        s = float(b.get("start") or 0)
        dur = float(b.get("dur") or 0)
        ts.append(round(s + min(1.2, dur * 0.3), 1))
        if dur > 8:
            ts.append(round(s + dur * 0.6, 1))
    for i, t in enumerate(sorted(set(ts))):
        png = d / "frames" / f"{i:02d}_{t:06.1f}s.png"
        subprocess.run(["ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
                        "-ss", f"{t}", "-i", str(mp4), "-frames:v", "1", str(png)],
                       check=True)
    print(f"{label}: {len(list((d / 'frames').glob('*.png')))} 帧｜台词 {len(sc['beats'])} 段")
