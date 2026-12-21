"""回归测试：同一份事实连跑 N 次，看她的输出稳不稳。

判据**全部借 `verify_decisions.verify`**——这里不另写一套尺子。
两套尺子的下场是：一处说"合规"、一处说"违规"，然后两边都没人维护。

和 `run_daily` 用**完全同一组参数**调 `whale.py`（角色层 / 账 / 程序 / 事实），
否则回归通过也说明不了当天的运行会不会过。

用法：
  python video/tools/regress_script.py --date 2026-11-05
  python video/tools/regress_script.py --date 2026-11-05 --runs 3 --temp 1.05
"""

import argparse
import json
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent                        # rice/video
RICE = ROOT.parent                        # rice

sys.path.insert(0, str(HERE))
from verify_decisions import verify       # noqa: E402  判据只有一份

sys.stdout.reconfigure(encoding="utf-8", errors="replace")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", required=True)
    ap.add_argument("--runs", type=int, default=3)
    ap.add_argument("--temp", type=float, default=1.05)
    ap.add_argument("--out-dir", default="")
    a = ap.parse_args()

    fac_p = ROOT / "data" / f"facts_her_{a.date}.json"
    led_p = RICE / "trade" / "ledger_view.json"
    for p in (fac_p, led_p):
        if not p.exists():
            raise SystemExit(f"缺 {p}——先跑 make_facts / ledger_view / facts_for_her")
    facts = json.loads(fac_p.read_text(encoding="utf-8"))
    ledger = json.loads(led_p.read_text(encoding="utf-8"))

    out_dir = Path(a.out_dir) if a.out_dir else ROOT / "episodes" / a.date / "regress"
    out_dir.mkdir(parents=True, exist_ok=True)

    results, bad = [], 0
    for i in range(1, a.runs + 1):
        out = out_dir / f"run{i}.json"
        cmd = [sys.executable, str(RICE / "whale.py"),
               "--role", str(RICE / "docs" / "PROMPT_SCRIPT.md"),
               "--memory", str(led_p),
               "--program", str(RICE / "strategy" / "current.py"),
               "--facts", str(fac_p),
               "--out", str(out), "--temp", str(a.temp)]
        if i == 1:
            cmd += ["--save-prompt", str(out_dir / "prompt.txt")]
        r = subprocess.run(cmd, capture_output=True, text=True,
                           encoding="utf-8", errors="replace")
        if r.returncode != 0 or not out.exists():
            print(f"\n✗ run{i} 调模型失败（exit {r.returncode}）\n{(r.stderr or '')[-800:]}")
            bad += 1
            continue

        dec = json.loads(out.read_text(encoding="utf-8"))
        rows = verify(dec, facts, ledger, a.date)
        fails = [(c, m) for lvl, c, m in rows if lvl != "ok"]
        lines = [x for x in (dec.get("lines") or []) if str(x).strip()]
        chars = sum(len(x) for x in lines)
        print(f"\n▸ run{i}  {len(lines)} 段 / {chars} 字")
        for code, msg in fails:
            print(f"    ✗ {code}  {msg}")
        if not fails:
            print("    ✓ 全部通过")
        bad += len(fails)
        results.append({"run": i, "chars": chars, "lines": len(lines), "fails": fails})

    if len(results) >= 2:
        chars = [x["chars"] for x in results]
        spread = (max(chars) - min(chars)) / (sum(chars) / len(chars))
        segs = {x["lines"] for x in results}
        print(f"\n▸ 稳定性  段数 {sorted(segs)}｜字数 {chars}（极差 {spread * 100:.0f}%）")
        if len(segs) > 1:
            print("    ✗ 各次段数不一致——她有时漏写/多写了「他」那段")
            bad += 1
        if spread > 0.35:
            print("    ! 字数波动超过 35%（软提示，不算失败）")

    print(f"\n{'✓ 通过' if not bad else f'✗ {bad} 项失败'}（明细见 {out_dir}）")
    return 0 if bad == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
