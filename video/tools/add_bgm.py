"""给成片铺一层背景音乐。

为什么不在页面里做：渲染出来的 mp4 已经是最终音轨，BGM 在渲染后混最灵活——
音量、淡入淡出、循环次数都能单独调，不用动 script.json 和 index.html。

关键参数 `normalize=0`：ffmpeg 的 amix 默认会把每路压到 1/N，人声会突然变小。

用法：
  python add_bgm.py --video in.mp4 --bgm ../assets/bgm/drone.mp3
  python add_bgm.py --video in.mp4 --bgm ... --vol 0.05 --out demo.mp4
"""

import argparse
import subprocess
import sys
from pathlib import Path

V = Path(__file__).resolve().parents[1]
sys.stdout.reconfigure(encoding="utf-8", errors="replace")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--video", required=True)
    ap.add_argument("--bgm", default=str(V / "assets" / "bgm" / "drone.mp3"))
    ap.add_argument("--vol", type=float, default=0.3,
                    help="BGM 相对人声的音量。0.3 ≈ −29 dB（人声约 −23 dB，低 6 dB）；"
                         "0.12 只有 −37 dB，笔记本扬声器上基本听不见")
    ap.add_argument("--fade-in", type=float, default=2.0)
    ap.add_argument("--fade-out", type=float, default=3.0)
    ap.add_argument("--random-start", action="store_true",
                    help="从曲子中间随机找一个起点（同一首曲子每天听感不同）")
    ap.add_argument("--seed", type=int, default=-1, help="固定随机起点，便于复现")
    ap.add_argument("--out", default="")
    a = ap.parse_args()

    video, bgm = Path(a.video).resolve(), Path(a.bgm).resolve()
    for p in (video, bgm):
        if not p.exists():
            raise SystemExit(f"找不到 {p}")

    out = Path(a.out) if a.out else video.with_name(video.stem + "_bgm.mp4")

    # 总时长：淡出要贴着片尾
    dur = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration",
                          "-of", "csv=p=0", str(video)],
                         capture_output=True, text=True, encoding="utf-8")
    total = float((dur.stdout or "0").strip() or 0)
    fade_out_start = max(0.0, total - a.fade_out)

    flt = (
        f"[1:a]volume={a.vol},afade=t=in:st=0:d={a.fade_in},"
        f"afade=t=out:st={fade_out_start:.2f}:d={a.fade_out}[bg];"
        f"[0:a][bg]amix=inputs=2:duration=first:normalize=0[a]"
    )
    # BGM 自己的时长：够长就从中**随机截一段**，不从头开始播。
    # 每期都从第一秒开始，观众听两天就腻；随机起点让同一首曲子每天听感不同。
    _bdur = subprocess.run(["ffprobe", "-v", "error", "-show_entries",
                            "format=duration", "-of", "csv=p=0", str(bgm)],
                           capture_output=True, text=True, encoding="utf-8")
    _blen = float((_bdur.stdout or "0").strip() or 0)
    _ss = 0.0
    if a.random_start and _blen > total + 2:
        import random as _rnd
        if a.seed >= 0:
            _rnd.seed(a.seed)
        _ss = _rnd.uniform(0, max(0.0, _blen - total - 1))
    # 截出来的那段够长就不用循环；不够才退回循环（老行为）
    _loop = ["-stream_loop", "-1"] if _blen < total + 1 else []
    _pre = ["-ss", f"{_ss:.2f}"] if _ss > 0.05 else []

    r = subprocess.run(
        ["ffmpeg", "-y", "-v", "error", "-i", str(video)]
        + _pre + _loop + ["-i", str(bgm)] + [
         "-filter_complex", flt,
         "-map", "0:v", "-map", "[a]",
         "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", "-shortest", str(out)],
        capture_output=True, text=True, encoding="utf-8", errors="replace")
    if r.returncode != 0:
        print((r.stderr or "")[-1200:])
        raise SystemExit("ffmpeg 混音失败")

    print(f"混好了 → {out.name}（BGM {a.vol:.2f}×，{total:.1f}s）")


if __name__ == "__main__":
    main()
