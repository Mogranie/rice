"""只换标题：同一份事实，让她重新说一句话。

为什么不直接重跑 whale.py：那会把台词和挂单一起换掉。挂单换了，第二天
`replay.py` 撮合的就是另一套单——账本当场对不上。所以标题单独一条路：
读已定稿的 script.json + 当天 facts，压成一份摘要，交给她重说一句。

用法：
  python make_title.py --date 2026-11-04
  python make_title.py --date 2026-11-04 --dry-run
  python make_title.py --date 2026-11-04 --force "自己指定的标题"
"""

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path

V = Path(__file__).resolve().parents[1]          # video/
RICE = V.parent
TITLE_ROLE = RICE / "docs" / "PROMPT_TITLE.md"

sys.stdout.reconfigure(encoding="utf-8", errors="replace")


def load(p: Path) -> dict:
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}


def ok_title(t: str) -> bool:
    """和 run_daily / regress_script 同一把尺子。"""
    return (10 <= len(t) <= 18 and "主人" not in t
            and not re.search(r"[？?！!]", t))


def digest(facts: dict, script: dict) -> dict:
    d = facts.get("daily") or []
    today = {}
    if d:
        row = d[-1]
        close = float(row[4])
        prev = float(d[-2][4]) if len(d) >= 2 else close
        today = {
            "open": row[1], "high": row[2], "low": row[3], "close": row[4],
            "chg_pct": round((close / prev - 1) * 100, 2),
            "volume_vs_yesterday": ("更大" if len(d) >= 2 and float(row[5]) > float(d[-2][5])
                                    else "更小" if len(d) >= 2 else "—"),
        }
    acc = facts.get("account") or {}
    dec = load(V / "data" / f"decisions_{facts.get('date') or script.get('date')}.json")
    orders = dec.get("orders") or (facts.get("yesterday_plan") or {}).get("orders") or []
    return {
        "date": facts.get("date") or script.get("date"),
        "today": today,
        "my_holding": {"lots": acc.get("lots"), "avg_cost": acc.get("avg_cost"),
                       "cash": acc.get("cash"), "nav": acc.get("nav")},
        "my_fills": facts.get("my_fills") or [],
        "tomorrow_orders": [
            {"side": o.get("side"), "price": o.get("price"), "lots": o.get("lots")}
            for o in orders],
        "said": [b.get("text") for b in (script.get("beats") or [])
                 if b.get("section") not in ("intro", "outro")],
    }


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", required=True)
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--force", default="", help="直接用这个标题，不调模型")
    ap.add_argument("--temp", type=float, default=1.15,
                    help="温度比日更高一点：标题要的是那一下反差，不是四平八稳")
    a = ap.parse_args()
    d = a.date

    script_p = V / "script.json"
    script = load(script_p)
    if script.get("date") != d:
        raise SystemExit(f"script.json 是 {script.get('date')}，不是 {d}")
    facts = load(V / "data" / f"facts_{d}.json")
    if not facts:
        raise SystemExit(f"缺 facts_{d}.json")

    if a.force:
        title = a.force.strip()
        print(f"[title] 指定：{title}（{len(title)} 字）")
        if not ok_title(title):
            raise SystemExit(f"指定的标题不合规：{len(title)} 字「{title}」")
    else:
        dg = digest(facts, script)
        tmp_in = V / "data" / ".title_input.json"
        tmp_out = V / "data" / ".title_out.json"
        tmp_in.write_text(json.dumps(dg, ensure_ascii=False, indent=1),
                          encoding="utf-8", newline="\n")
        title = ""
        for attempt in range(1, 4):
            r = subprocess.run(
                [sys.executable, str(RICE / "whale.py"),
                 "--role", str(TITLE_ROLE),
                 "--facts", str(tmp_in),
                 "--out", str(tmp_out),
                 "--temp", str(a.temp)],
                capture_output=True, text=True, encoding="utf-8", errors="replace")
            if r.returncode != 0:
                print((r.stdout or "") + (r.stderr or ""))
                raise SystemExit("whale 调用失败")
            got = load(tmp_out)
            t = str(got.get("title") or "").strip().strip("。.")
            print(f"[title] 第 {attempt} 次：{t}（{len(t)} 字）")
            if ok_title(t):
                title = t
                break
        tmp_in.unlink(missing_ok=True)
        tmp_out.unlink(missing_ok=True)
        if not title:
            raise SystemExit("三次都没给出合规标题（10~18 字、不提主人、不用问号感叹号）")

    print(f"[title] 最终：{title}")
    if a.dry_run:
        print("[title] dry-run，未写回")
        return

    old = script.get("title") or ""
    script["title"] = title
    script_p.write_text(json.dumps(script, ensure_ascii=False, indent=2),
                        encoding="utf-8", newline="\n")
    print(f"[title] script.json：{old or '（空）'} → {title}")


if __name__ == "__main__":
    main()
