import json
import subprocess
import sys
from pathlib import Path

RICE = Path(__file__).resolve().parents[2]
V = RICE / "video"

# 她这四天说过的话，按段落给她看——让她对照"我说的是什么心情"
lines = []
for p in sorted((V / "episodes").glob("*/script.json")):
    s = json.loads(p.read_text(encoding="utf-8"))
    for b in s["beats"]:
        lines.append({"ep": p.parent.name, "emotion": b.get("emotion"),
                      "text": b.get("text", "")[:60]})

facts = {"my_recent_beats": lines[-40:]}
tmp = RICE / "video" / "data" / "_faces_facts.json"
tmp.write_text(json.dumps(facts, ensure_ascii=False, indent=2), encoding="utf-8", newline="\n")
out = V / "data" / "_faces_out.json"

r = subprocess.run([sys.executable, str(RICE / "whale.py"),
                    "--role", str(RICE / "docs" / "PROMPT_FACES.md"),
                    "--memory", str(RICE / "trade" / "journal.md"),
                    "--facts", str(tmp), "--out", str(out), "--temp", "1.1"],
                   capture_output=True, text=True, encoding="utf-8")
print((r.stdout or "")[-500:])
print((r.stderr or "")[-800:])
if r.returncode == 0:
    print(out.read_text(encoding="utf-8"))
