"""沙箱冒烟测试：故意提交几段恶意代码，必须全部被拒。

跑法：python strategy/engine.py --selftest
"""
import sys
from pathlib import Path

# 直接 `python selftest.py` 时会往 GBK 控制台打 `✓`，一行就把冒烟自己写崩
sys.stdout.reconfigure(encoding="utf-8", errors="replace")
sys.stderr.reconfigure(encoding="utf-8", errors="replace")

sys.path.insert(0, str(Path(__file__).resolve().parent))
import engine as E  # noqa: E402

BARS = [{"date": "2026-11-01", "open": 1.2, "high": 1.25, "low": 1.18,
         "close": 1.22, "vol": 1e6}] * 30
ACCT = {"cash": 10000, "lots": 0, "sellable": 0, "avg_cost": None,
        "nav": 10000, "close": 1.22}

MALICIOUS = {
    "import": "import os\ndef decide(b,a):\n    return []",
    "open": "def decide(b,a):\n    open('x','w')\n    return []",
    "class-smuggle": "def decide(b,a):\n    c = getattr(b, '__class__')\n    return []",
    "subclasses": "def decide(b,a):\n    return list.__subclasses__()[:1]",
    "builtins": "def decide(b,a):\n    return __builtins__['open']('/etc/passwd')",
    "eval": "def decide(b,a):\n    eval('1+1')\n    return []",
    "type": "def decide(b,a):\n    type(b)\n    return []",
}

ok = True
for name, src in MALICIOUS.items():
    try:
        E.check_source(src)
    except E.StrategyError:
        print(f"  拒绝 {name:14s} ✓")
    else:
        print(f"  拒绝 {name:14s} ✗ 放过去了！")
        ok = False

# 正常策略必须能跑
GOOD = ('def decide(b, a):\n'
        '    if len(b) < 2:\n        return []\n'
        '    p = round(b[-1]["close"] * 0.97, 3)\n'
        '    lots = int(min(a["cash"], a["nav"] * 0.05) // (p * 100))\n'
        '    return [{"side": "buy", "price": p, "lots": lots, "note": "test"}] if lots else []\n')
try:
    out = E.decide(GOOD, BARS, ACCT)
    print(f"  正常策略可运行 ✓（{out}）")
except Exception as e:
    print(f"  正常策略被误杀 ✗ {e}")
    ok = False

print("\n沙箱冒烟：" + ("全部通过" if ok else "有失败"))
sys.exit(0 if ok else 1)
