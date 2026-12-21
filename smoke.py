"""全链路冒烟：不调用模型、不渲染，把能自证的环节都跑一遍。

用于每次改完代码后的自查（今天踩过的坑都是"全绿但没跑"）：
  1. 策略沙箱的 7 个攻击向量必须被拒，正常策略必须能跑
  2. 她的真实策略能跑出决定
  3. 结构 + 内容质检（C1–C11）
  4. 页面里每个动画目标 id 都存在（C11 已含，单独再跑一次给个总数）
  5. 账本自证：nav == 现金 + 持仓×收盘价
"""
import json
import os
import subprocess
import sys
from pathlib import Path

RICE = Path(__file__).resolve().parent
V = RICE / "video"
ok = True

# Windows 控制台默认 GBK，`✔` 这类字符会直接把冒烟本身写崩（它检查不了任何东西）
sys.stdout.reconfigure(encoding="utf-8", errors="replace")
sys.stderr.reconfigure(encoding="utf-8", errors="replace")

# 子进程也统一 utf-8：否则它们各自用 cp936，打 `✓` / `✗` 会炸，中文回传也是乱码
_ENV = {**os.environ, "PYTHONIOENCODING": "utf-8"}


def step(label, cmd, cwd=None):
    global ok
    r = subprocess.run([str(x) for x in cmd], capture_output=True, text=True,
                       encoding="utf-8", errors="replace", cwd=str(cwd or RICE),
                       env=_ENV)
    tail = ((r.stdout or "").strip().splitlines() or [""])[-1]
    good = r.returncode == 0
    ok = ok and good
    print(f"{'✔' if good else '✗'} {label}：{tail[:90]}")
    if not good:
        print((r.stderr or "")[-600:])


step("沙箱冒烟", [sys.executable, RICE / "strategy" / "selftest.py"])
step("她的策略能跑", [sys.executable, RICE / "strategy" / "run_once.py",
                 "--date", "2026-11-05", "--out", V / "data" / "_smoke_orders.json"])
step("结构+内容质检", [sys.executable, V / "tools" / "check_episode.py", "--root", V])

acc = json.loads((RICE / "trade" / "account.json").read_text(encoding="utf-8"))
want = round(float(acc["cash"]) + int(acc["lots"]) * 100 * float(acc["last_price"]), 2)
good = abs(float(acc["nav"]) - want) < 0.05
ok = ok and good
print(f"{'✔' if good else '✗'} 账本自证：nav {acc['nav']} vs {want}")

Path(V / "data" / "_smoke_orders.json").unlink(missing_ok=True)
print("\n" + ("冒烟全部通过" if ok else "有失败项"))
sys.exit(0 if ok else 1)
