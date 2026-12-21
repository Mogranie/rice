"""清 props：只留"还被引用的"和"以后还会用到的"，其余删（图都能重新生成）。

引用来源：每期 script.json 里的 visual（src / bg_src / plan_src / mark_layers），
加上封面底图、片尾曲线这类固定素材。
"""
import json
import re
from pathlib import Path

V = Path(__file__).resolve().parents[2] / "video"
PROP = V / "assets" / "prop"

KEEP_ALWAYS = {"nav_curve.png", "kc50_drop.png", "kc50_h2_full.png"}

used = set()
for p in list((V / "episodes").glob("*/script.json")) + [V / "script.json"]:
    if not p.exists():
        continue
    txt = p.read_text(encoding="utf-8")
    used |= {m.split("/")[-1] for m in re.findall(r"assets/prop/([^\"']+)", txt)}

keep = KEEP_ALWAYS | used
drop = [p for p in PROP.glob("*.png") if p.name not in keep]
total = sum(p.stat().st_size for p in drop)

print(f"引用到 {len(used)} 个｜保留 {len(keep)} 个｜可删 {len(drop)} 个（{total/1e6:.1f} MB）")
for p in sorted(drop)[:12]:
    print("  删", p.name)
if len(drop) > 12:
    print(f"  ……另有 {len(drop)-12} 个")

if "--apply" in __import__("sys").argv:
    for p in drop:
        p.unlink()
    print(f"已删除 {len(drop)} 个")
