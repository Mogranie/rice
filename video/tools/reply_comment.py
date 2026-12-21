import json
import subprocess
import sys
from pathlib import Path

RICE = Path(__file__).resolve().parents[2]
V = RICE / "video"

facts = {
    "comment": "老实赚钱，很枯燥吧？",
    "which_episode": "第一期（Day 0）：她讲自己接手一个亏到只剩一万块的账户，"
                     "那天讲的是——不追热点、不盯盘、每天最多三张限价单、单笔不超过净值 5%、"
                     "账户每天还要扣一块钱。",
    "my_account": json.loads((RICE / "trade" / "account.json").read_text(encoding="utf-8")),
}

tmp = V / "data" / "_reply_facts.json"
tmp.write_text(json.dumps(facts, ensure_ascii=False, indent=2), encoding="utf-8", newline="\n")
out = V / "data" / "_reply_out.json"

r = subprocess.run([sys.executable, str(RICE / "whale.py"),
                    "--role", str(RICE / "docs" / "PROMPT_REPLY.md"),
                    "--memory", str(RICE / "trade" / "journal.md"),
                    "--facts", str(tmp), "--out", str(out), "--temp", "0.95"],
                   capture_output=True, text=True, encoding="utf-8")
print((r.stdout or "")[-300:])
if r.returncode == 0:
    print(out.read_text(encoding="utf-8"))
else:
    print((r.stderr or "")[-800:])
