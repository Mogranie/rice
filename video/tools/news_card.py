"""给每条入选新闻写「一句话标题」和「关键数据」。

> **已停用（2026-11-04）**：`headline` / `key` 现在由 `filter_news.py` 的精筛阶段一次产出，
> `run_daily.py` 不再调用本脚本。留着它只为了能单独返工某张卡片。
> 如果哪天又接回来，记得它和精筛用的是同一份 prompt 预算——别重复调用。

这是**操作层**的活：只为了画面上那张消息卡好看。
她不参与，也不该看见这张卡的字段。

用法：
  python news_card.py                    # 读 data/facts_news.json，原地回写
  python news_card.py --in ... --out ...
"""

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]      # rice/video
RICE = ROOT.parent                              # rice
sys.path.insert(0, str(RICE))

from whale import call  # noqa: E402

PROMPT = """下面每条新闻，请给出两个字段：

1. `headline`：一句话标题。不超过 16 个字，说清"是什么事"，不要省略号，不要来源，
   不要"据悉/表示/称"这类废话。要读得懂。
2. `key`：关键数据。不超过 30 个字，只写具体的数字、比例、金额、时间；没有数字就写空字符串。

只输出 JSON 数组，顺序与输入一致，不要任何解释文字：

[{"headline": "…", "key": "…"}]

新闻：

%s
"""


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--in", dest="inp", default=str(ROOT / "data" / "facts_news.json"))
    ap.add_argument("--out", dest="out", default="")
    ap.add_argument("--temp", type=float, default=0.4)
    a = ap.parse_args()

    p = Path(a.inp)
    d = json.loads(p.read_text(encoding="utf-8"))
    sel = d.get("selected") or []
    if not sel:
        print("[news_card] 没有入选新闻，跳过")
        return

    body = "\n\n".join(f"{i + 1}. {s['title']}" for i, s in enumerate(sel))

    raw = ""
    for attempt in range(3):
        raw = call(PROMPT % body, a.temp, 8192)
        if raw and "[" in raw:
            break
        print(f"[news_card] 第 {attempt + 1} 次返回空内容，重试", file=sys.stderr)
    if not raw or "[" not in raw:
        raise SystemExit("标题生成连续三次失败")

    txt = raw.strip()
    if txt.startswith("```"):
        txt = txt.split("```")[1]
        txt = txt[4:] if txt.startswith("json") else txt
    i, j = txt.find("["), txt.rfind("]")
    if i < 0 or j < 0:
        raise SystemExit("标题生成失败：\n" + raw[:300])
    cards = json.loads(txt[i:j + 1])

    if len(cards) != len(sel):
        raise SystemExit(f"条数对不上：{len(cards)} vs {len(sel)}")

    for s, c in zip(sel, cards):
        s["headline"] = (c.get("headline") or "").strip()
        s["key"] = (c.get("key") or "").strip()

    out = Path(a.out) if a.out else p
    out.write_text(json.dumps(d, ensure_ascii=False, indent=2), encoding="utf-8", newline="\n")

    for s in sel:
        print(f"  [{s['scope']:<8}] {s['headline']}")
        if s["key"]:
            print(f"             {s['key']}")
    print(f"[news_card] 写好 {len(sel)} 张卡 → {out.name}")


if __name__ == "__main__":
    main()
