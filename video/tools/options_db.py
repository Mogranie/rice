"""期权账本的数据库位置——**只在这里写一次**。

为什么有这个文件：这个路径在 `master_from_ledger.py` 和 `run_daily.py` 各写了一份，
2026-12 账本重构（搬进 option_quant_platform）之后只改了一处，
另一处静默地每天"账本不存在 → 跳过"，主人段空了好几天才发现。

以后要挪账本，**只改这里的候选列表**。
"""

from pathlib import Path

# 优先级从上到下；`DSH_OPTIONS_DB` 环境变量最优先（换机器时不用改代码）
CANDIDATES = (
    Path(r"D:\deepseek_workspace\invest\option_quant_platform\期权账本\data\positions.db"),
    Path(r"D:\deepseek_workspace\invest\期权账本\data\positions.db"),
)


def find_db() -> Path | None:
    """找到存在的那个库；一个都没有就返回 None。"""
    import os
    env = os.environ.get("DSH_OPTIONS_DB")
    if env:
        p = Path(env)
        if p.exists():
            return p
    for p in CANDIDATES:
        if p.exists():
            return p
    return None
