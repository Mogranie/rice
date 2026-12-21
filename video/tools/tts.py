"""把 script.json 里的台词批量合成配音（纯 Python，不依赖 DSH 工具）。

音色固定 zh-CN-XiaoyiNeural，默认参数——与之前用 voice_tts 出的声音一致。

**同时收集逐词时间戳**（放在 `assets/voice/bNN.words.json`）：
字幕要按句切换，就得知道每个词在音频里的位置；按字数比例估时间会跟语音错开半秒。
edge-tts 的 WordBoundary 事件给的是 100ns 单位的 offset/duration，换算成秒即可。

用法：
  python tts.py                # 合成 script.json 的全部段
  python tts.py script.json
"""

import asyncio
import json
import sys
import time
from pathlib import Path

import edge_tts

VOICE = "zh-CN-XiaoyiNeural"
# **语速 +8% / 音高 +8Hz**（2026-11-18 定）。
# 同一批音色在默认参数下句尾会往下沉、字缝偏宽，听感像播报；
# +8Hz 把基频抬一点（女声里很小的一步，但足以从"客服"移到"少女"），
# +8% 让字缝变窄，"念稿"的节奏感跟着减弱。
# 这是社区（dsh-bili-faship）验证过的组合。
RATE = "+8%"
PITCH = "+8Hz"
ROOT = Path(__file__).resolve().parents[1]

sys.stdout.reconfigure(encoding="utf-8", errors="replace")

# edge-tts 走的是微软的公开接口，**会抖**：偶发 `NoAudioReceived`。
# 2026-11-17 连续两次跑都在 b01 上断掉，整条链就停在那儿。
# 所以：① 每段重试几次、退避递增；② **同文本直接复用**——重跑一期时
# 只有改过的那几段需要重新合成，其余直接读缓存，既快又不去撞限流。
RETRY = 4
BACKOFF = 2.0


async def synth(text: str, out: Path, words_out: Path) -> int:
    """写 mp3 + 词时间戳。返回词数（0 表示这个音色没给边界信息）。"""
    c = edge_tts.Communicate(text, VOICE, rate=RATE, pitch=PITCH,
                              boundary="WordBoundary")
    words = []
    with out.open("wb") as f:
        async for ch in c.stream():
            if ch["type"] == "audio":
                f.write(ch["data"])
            elif ch["type"] == "WordBoundary":
                words.append({"t": round(ch["offset"] / 1e7, 3),
                              "d": round(ch["duration"] / 1e7, 3),
                              "w": ch["text"]})
    words_out.write_text(json.dumps(words, ensure_ascii=False), encoding="utf-8", newline="\n")
    return len(words)


def _cache_key(text: str) -> str:
    return f"{VOICE}|{RATE}|{PITCH}|{text}"


def synth_cached(text: str, out: Path, words_out: Path, src_txt: Path) -> tuple[int, bool]:
    """带缓存和重试的合成。返回 (词数, 是否复用了缓存)。"""
    if out.exists() and words_out.exists() and src_txt.exists():
        # 缓存键 = 文本 + 音色 + 语速 + 音高。少了后三项，
        # 改了参数还会复用旧音频（听起来"没变化"，其实是根本没重新合成）。
        if src_txt.read_text(encoding="utf-8") == _cache_key(text):
            try:
                n = len(json.loads(words_out.read_text(encoding="utf-8")))
                return n, True
            except Exception:
                pass                                    # 缓存坏了就当没有
    last = None
    for k in range(RETRY):
        try:
            # 每次都重写文件：上一次失败可能留下半截 mp3
            n = asyncio.run(synth(text, out, words_out))
            src_txt.write_text(_cache_key(text), encoding="utf-8", newline="\n")
            return n, False
        except Exception as e:
            last = e
            if k < RETRY - 1:
                print(f"      ⚠ 合成失败（{type(e).__name__}），"
                      f"{BACKOFF * (k + 1):.0f} 秒后重试", file=sys.stderr)
                time.sleep(BACKOFF * (k + 1))
    raise SystemExit(f"配音连续 {RETRY} 次失败：{type(last).__name__}: {last}")


def main() -> None:
    src = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "script.json"
    script = json.loads(src.read_text(encoding="utf-8"))
    voice_dir = ROOT / "assets" / "voice"
    voice_dir.mkdir(parents=True, exist_ok=True)

    reuse = 0
    for i, b in enumerate(script["beats"]):
        out = voice_dir / f"b{i + 1:02d}.mp3"
        words_out = voice_dir / f"b{i + 1:02d}.words.json"
        src_txt = voice_dir / f"b{i + 1:02d}.txt"
        # speech 只改读音（如代码念成"五八八零零零"），字幕仍用 text
        text = (b.get("speech") or b["text"]).strip()
        n, hit = synth_cached(text, out, words_out, src_txt)
        reuse += 1 if hit else 0
        b["audio"] = f"assets/voice/b{i + 1:02d}.mp3"
        tag = "  [speech]" if b.get("speech") else ""
        tag += "  [复用]" if hit else ""
        print(f"b{i + 1:02d}  {len(text):>3} 字  {n:>3} 词  ->  {out.name}{tag}")

    src.write_text(json.dumps(script, ensure_ascii=False, indent=2),
                   encoding="utf-8", newline="\n")
    print(f"\n已合成 {len(script['beats'])} 段（复用 {reuse} 段），写回 {src.name}")
    print("下一步：python timing.py  →  python build_episode.py")


if __name__ == "__main__":
    main()
