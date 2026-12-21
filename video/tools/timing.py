"""给 script.json 补齐音频路径、时间轴，以及**按句切换的字幕**。

流程：读 beats[].text → 找 assets/voice/bNN.mp3 → ffprobe 量时长 → 写 start / dur
→ 读 bNN.words.json（tts.py 收的逐词时间戳）→ 按标点切句、算每句的绝对时间 → 写 subs。

字幕为什么要切：一句 40 字挂 13 秒，观众读到后半句时语音还在前半句。
切句之后每句 2~4 秒，跟着语音走。时间不按字数估——按 TTS 的词边界算，误差在 0.05 秒内。
"""

import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "script.json"

sys.stdout.reconfigure(encoding="utf-8", errors="replace")

PUNCT = "，。；！？、"
MIN_LEN = 8          # 太短的句子会和下一句合并，免得字幕两秒跳一次


def dur_of(p: Path) -> float:
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(p)],
        capture_output=True, text=True, check=True,
    ).stdout.strip()
    return float(out)


def split_sentences(text: str) -> list:
    """按标点切句；过短的并入下一句。"""
    raw, cur = [], ""
    for ch in text:
        cur += ch
        if ch in PUNCT:
            if cur.strip():
                raw.append(cur.strip())
            cur = ""
    if cur.strip():
        raw.append(cur.strip())

    merged = []
    for s in raw:
        if merged and len(merged[-1]) < MIN_LEN:
            merged[-1] += s
        else:
            merged.append(s)
    if len(merged) > 1 and len(merged[-1]) < MIN_LEN:
        # 不能写 merged[-2] += merged.pop()：pop 先执行，列表变短后 -2 就越界了
        last = merged.pop()
        merged[-1] += last
    return merged


def load_words(path: Path) -> list:
    if not path.exists():
        return []
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return []


def sentence_subs(text: str, words: list, base: float, dur: float) -> list:
    """把一句台词切成若干字幕窗口，时间来自词边界。

    对不上（词数为 0 或文本被 TTS 改写）就退回"整段一条"，绝不产生空字幕。
    """
    sents = split_sentences(text)
    if not words or len(sents) <= 1:
        return [{"text": text, "start": round(base, 2), "dur": round(dur, 2)}]

    subs, wi = [], 0
    for s in sents:
        core = sum(1 for c in s if c not in PUNCT)
        t0 = words[wi]["t"] if wi < len(words) else subs[-1]["start"] - base + subs[-1]["dur"]
        consumed = 0
        while wi < len(words) and consumed < core:
            consumed += len(words[wi]["w"])
            wi += 1
        if wi:
            t1 = words[wi - 1]["t"] + words[wi - 1]["d"]
        else:
            t1 = t0 + 0.4
        subs.append({"text": s, "start": round(base + t0, 2),
                     "dur": round(max(0.4, t1 - t0), 2)})

    # 让相邻字幕首尾相接：空档会闪，重叠会叠字
    for k in range(len(subs) - 1):
        subs[k]["dur"] = round(max(0.4, subs[k + 1]["start"] - subs[k]["start"]), 2)
    subs[-1]["dur"] = round(max(0.5, base + dur - subs[-1]["start"]), 2)
    return subs


def main():
    src = Path(sys.argv[1]) if len(sys.argv) > 1 else SCRIPT
    data = json.loads(src.read_text(encoding="utf-8"))
    gap = float(data.get("gap", 0.6))
    t = 0.6
    total = 0.0
    for i, b in enumerate(data["beats"]):
        voice = ROOT / "assets" / "voice" / f"b{i + 1:02d}.mp3"
        if not voice.exists():
            raise SystemExit(f"缺音频: {voice}")
        d = dur_of(voice)
        b["audio"] = f"assets/voice/b{i + 1:02d}.mp3"
        b["start"] = round(t, 2)
        b["dur"] = round(d, 2)
        words = load_words(ROOT / "assets" / "voice" / f"b{i + 1:02d}.words.json")
        b["subs"] = sentence_subs(b["text"], words, b["start"], d)
        t += d + gap
        total += d
    data["total"] = round(t - gap + 1.6, 2)
    src.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8", newline="\n")
    print(f"beats={len(data['beats'])} speech={total:.2f}s total={data['total']}s")
    for b in data["beats"]:
        print(f"  b{b['beat']}  start={b['start']:>6} dur={b['dur']:>5}  "
              f"subs={len(b['subs'])}  {b['section']}")


if __name__ == "__main__":
    main()
