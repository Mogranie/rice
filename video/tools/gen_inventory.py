"""自动生成 docs/INVENTORY.md：把目录里的东西和每个脚本的一句话说明扫出来。

手工维护的清单一定会过期——2026-11-05 那次整理，清单上写的还是三天前的结构。
以后跑一遍这个脚本就行：python video/tools/gen_inventory.py
"""

from __future__ import annotations

import re
from pathlib import Path

RICE = Path(__file__).resolve().parents[2]


def first_line(p: Path) -> str:
    if p.suffix == ".md":
        for ln in p.read_text(encoding="utf-8").splitlines():
            ln = ln.strip()
            if not ln or ln.startswith("<!--"):
                continue          # 角色层标记不算标题
            if ln.startswith("#"):
                return ln.lstrip("#").strip()[:60]
            break                 # 第一段正文之前没有标题，就不是文档标题
        return ""
    try:
        src = p.read_text(encoding="utf-8")
    except Exception:
        return ""
    m = re.search(r'^\s*"""(.*?)"""', src, re.S)
    if m:
        body = m.group(1).strip().splitlines()
        for ln in body:
            ln = ln.strip()
            if ln and not ln.startswith(("用法", "示例")):
                return ln[:80]
        return body[0][:80] if body else ""
    return ""


def tree(folder: Path, pattern: str, indent: str = "  ") -> list[str]:
    out = []
    for p in sorted(folder.glob(pattern)):
        if p.name.startswith("_"):
            continue
        note = first_line(p)
        out.append(f"{indent}- `{p.name}`" + (f" — {note}" if note else ""))
    return out


def main() -> None:
    L = ["# 清单", "",
         "> 自动生成（`python video/tools/gen_inventory.py`）。**别手改，会过期。**", ""]

    for title, sub, pat in (
            ("根目录", "", "*.py"),
            ("docs · 文档", "docs", "*.md"),
            ("trade · 账本与撮合", "trade", "*.py"),
            ("strategy · 她的交易程序", "strategy", "*.py"),
            ("video/tools · 出片工具", "video/tools", "*.py")):
        d = RICE / sub if sub else RICE
        if not d.exists():
            continue
        L.append(f"## {title}")
        L.append("")
        L += tree(d, pat)
        L.append("")

    L.append("## 数据与产物")
    L.append("")
    for p, note in (
            (RICE / "video" / "data", "每天的事实、成交、K 线坐标（可重生成）"),
            (RICE / "video" / "assets" / "char", "立绘"),
            (RICE / "video" / "assets" / "prop", "图表素材"),
            (RICE / "video" / "voice" if (RICE / "video" / "voice").exists() else RICE / "video" / "assets" / "voice",
             "配音与词级时间"),
            (RICE / "video" / "renders", "渲染器临时输出（成片会被搬进 episodes/）"),
            (RICE / "video" / "episodes", "每期归档（成片 / 封面 / 台本 / 页面 / 决定 / 事实）"),
            (RICE / "trade" / "plans", "每天锁定的计划"),
            (RICE / "art", "原始立绘（未抠图）"),
            (RICE / "logs", "自动跑的日志")):
        if p.exists():
            n = len(list(p.glob("*")))
            L.append(f"- `{p.relative_to(RICE)}` — {note}（{n} 项）")

    (RICE / "docs" / "INVENTORY.md").write_text("\n".join(L) + "\n", encoding="utf-8", newline="\n")
    print(f"docs/INVENTORY.md 已生成（{len(L)} 行）")


if __name__ == "__main__":
    main()
