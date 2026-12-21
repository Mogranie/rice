"""把 index.html 里所有与时间相关的数字按 script.json 重写一遍。

手的 HTML 里时间散在四处：根时长、每个 <section> 的起止、每条字幕、每条音轨，
再加上 GSAP 用的 T[]（每拍场景起点）。改了台词导致时长变化时跑这个即可，
不用再手改一遍数字。

用法：
  python retime.py                    # 默认 script.json + index.html
  python retime.py -s script.json -i index.html
"""

import argparse
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def patch(html: str, script: dict) -> str:
    beats = script["beats"]
    total = float(script["total"])

    starts = [0.0 if i == 0 else max(0.0, float(b["start"]) - 0.35)
              for i, b in enumerate(beats)]
    durations = []
    for i in range(len(beats)):
        end = starts[i + 1] if i + 1 < len(beats) else total
        durations.append(end - starts[i])

    edits = []

    m = re.search(r'(id="root"[^>]*?data-duration=")([\d.]+)(")', html)
    if m:
        edits.append((m.start(2), m.end(2), f"{total:.2f}"))

    m = re.search(r'const T = \[[^\]]*\];', html)
    if m:
        tf = ", ".join(f"{x:.2f}" for x in starts)
        edits.append((m.start(), m.end(), f"const T = [{tf}];"))

    for i, m in enumerate(re.finditer(
            r'(<section id="s\d+" class="clip scene" data-start=")([\d.]+)(" data-duration=")([\d.]+)(")', html)):
        if i < len(beats):
            edits.append((m.start(2), m.end(2), f"{starts[i]:.2f}"))
            edits.append((m.start(4), m.end(4), f"{durations[i]:.2f}"))

    for i, m in enumerate(re.finditer(
            r'(<div class="cap clip" data-start=")([\d.]+)(" data-duration=")([\d.]+)(")', html)):
        if i < len(beats):
            edits.append((m.start(2), m.end(2), f"{float(beats[i]['start']):.2f}"))
            edits.append((m.start(4), m.end(4), f"{float(beats[i]['dur']):.2f}"))

    for i, m in enumerate(re.finditer(
            r'(<audio id="a\d+" data-start=")([\d.]+)(" data-duration=")([\d.]+)(")', html)):
        if i < len(beats):
            edits.append((m.start(2), m.end(2), f"{float(beats[i]['start']):.2f}"))
            edits.append((m.start(4), m.end(4), f"{float(beats[i]['dur']):.2f}"))

    for s, e, t in sorted(edits, key=lambda x: -x[0]):
        html = html[:s] + t + html[e:]
    return html


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("-s", "--script", default=str(ROOT / "script.json"))
    ap.add_argument("-i", "--html", default=str(ROOT / "index.html"))
    a = ap.parse_args()

    script = json.loads(Path(a.script).read_text(encoding="utf-8"))
    p = Path(a.html)
    before = p.read_text(encoding="utf-8")
    after = patch(before, script)

    if before == after:
        print(f"[retime] 无需改动（{len(script['beats'])} 拍，总长 {script['total']:.2f}s）")
        return

    p.write_text(after, encoding="utf-8", newline="\n")
    changed = sum(1 for x, y in zip(before.splitlines(), after.splitlines()) if x != y)
    print(f"[retime] 已重写 {p.name}：{changed} 行有变化，总长 {script['total']:.2f}s")


if __name__ == "__main__":
    main()
