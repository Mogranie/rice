"""RICE 去繁从简：删临时垃圾、归档过时文档、把不被引用的工具收进 _unused。

原则：
- **只删自己造出来的临时文件**（.pXX.py、__pycache__、跑测试留下的 json）。
- 过时文档不删，移进 docs/_old/ —— 里面有些决策记录以后还会翻。
- 没人调用的工具不删，移进 video/tools/_unused/ —— 别哪天又需要。

用法：python video/tools/cleanup.py [--apply]
不带 --apply 只打印计划。
"""
from __future__ import annotations

import shutil
import sys
from pathlib import Path

RICE = Path(__file__).resolve().parents[2]
V = RICE / "video"
T = V / "tools"
D = RICE / "docs"

# 1) 直接删：临时脚本、缓存、测试残留
JUNK = [
    *T.glob(".p*.py"), *T.glob(".mk*.py"),
    RICE / "__pycache__", RICE / "strategy" / "__pycache__", T / "__pycache__",
    RICE / "trade" / "__pycache__",
    V / "data" / "_faces_out.json", V / "data" / "_faces_facts.json",
    RICE / "strategy" / "_orders.json", RICE / "strategy" / "_facts_for_edit.json",
    RICE / "strategy" / "_edit_out.json",
]

# 2) 归档：被后来的东西取代，但留着有历史价值
OLD_DOCS = ["TRADE_LOGIC.md", "EP0_LINES.md", "EP0_ORDERS.md", "PROMPT_FACES.md"]

# 3) 收起来：没有任何代码调用的工具
UNUSED_TOOLS = ["make_ep0.py", "ask_faces.py", "prep_chars.py",
                "montage_chars.py", "probe_minute.py"]


def main() -> None:
    apply = "--apply" in sys.argv
    plan = []

    for p in JUNK:
        if p.exists():
            plan.append(("删除", p.relative_to(RICE)))
    for name in OLD_DOCS:
        p = D / name
        if p.exists():
            plan.append(("归档", p.relative_to(RICE)))
    for name in UNUSED_TOOLS:
        p = T / name
        if p.exists():
            plan.append(("收起", p.relative_to(RICE)))
    for d in sorted((V / ".hyperframes").glob("review*"))[:-2]:
        plan.append(("删除", d.relative_to(RICE)))

    for act, rel in plan:
        print(f"{act}  {rel}")
    print(f"\n共 {len(plan)} 项" + ("" if apply else "（加 --apply 才动手）"))
    if not apply:
        return

    for act, rel in plan:
        p = RICE / rel
        if act == "删除":
            shutil.rmtree(p) if p.is_dir() else p.unlink()
        elif act == "归档":
            (D / "_old").mkdir(exist_ok=True)
            shutil.move(str(p), str(D / "_old" / p.name))
        elif act == "收起":
            (T / "_unused").mkdir(exist_ok=True)
            shutil.move(str(p), str(T / "_unused" / p.name))
    print("完成。")


if __name__ == "__main__":
    main()
