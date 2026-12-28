"""让跑流程的人给这一期起标题。

**为什么单独一步**：标题是门面，得人定。位置在"台词定稿之后、装配台本之前"——
那时台词不会再变，标题也不会被后面的步骤覆盖；而且人可以先读一遍台词再起，
不至于起一个和片子对不上的名字。

**为什么带倒计时**：`RiceDaily` 15:10 无人值守跑，弹窗没人应答就会一直挂着，
第二天 15:10 再叠一个进程。所以窗口默认 5 分钟到点自动跳过（用日期兜底），
日志里记一笔"标题待补"，晚上回来用 `--force` 补或者重跑这一步都行。

三种环境都能跑：
  有桌面      → tkinter 对话框（从后台/计划任务启动也能弹）
  只有终端    → input()
  两样都没有  → 直接返回默认值（日期），不阻塞

用法：
  python ask_title.py --date 2026-11-06
  python ask_title.py --date 2026-11-06 --timeout 300     # 秒，0 = 不超时
  python ask_title.py --date 2026-11-06 --force "手动指定"  # 跳过弹窗

输出：stdout 一行标题；没给就是空行。退出码恒为 0——标题不该卡住整条链。
"""

import argparse
import json
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent                       # rice/video
RICE = ROOT.parent                       # rice

sys.stdout.reconfigure(encoding="utf-8", errors="replace")


def default_title(date: str) -> str:
    """没给定标题时用日期，别让文件名空着。"""
    try:
        m, d = int(date[5:7]), int(date[8:10])
        return f"{m} 月 {d} 日"
    except Exception:
        return date


def existing_title(date: str) -> str:
    """重跑时沿用上一版标题，别每次重新问一遍。"""
    # **只认同一天的那份**（2026-12-28 修）。
    # 原来还有一句 `p = ROOT / "script.json"` 的兜底——那是"今天还没生成过"时
    # 会去读**上一期**的 script.json，把昨天的标题当成今天的默认值。
    # 12-28 就这么被填成了 12-25 的「或许快到底了？」。
    # 同一天重跑时 episodes/<date>/script.json 已经存在，够用了；没有就说明今天没跑过，
    # 不该给默认标题。
    p = ROOT / "episodes" / date / "script.json"
    if not p.exists():
        return ""
    try:
        t = str((json.loads(p.read_text(encoding="utf-8-sig")) or {}).get("title") or "")
    except Exception:
        return ""
    # 日期兜底出来的不算"已有的标题"
    return t if t and not re.fullmatch(r"\d+\s*月\s*\d+\s*日|[\d-]{10}", t) else ""


def lines_of(date: str) -> list:
    """她这次说了什么——人得起一个和片子对得上的名字，总得先看见话。"""
    p = ROOT / "data" / f"decisions_{date}.json"
    try:
        dec = json.loads(p.read_text(encoding="utf-8-sig"))
    except Exception:
        return []
    return [str(x).strip() for x in (dec.get("lines") or []) if str(x).strip()]


def ask_gui(default: str, lines: list, timeout: int) -> str | None:
    """tkinter 对话框。没桌面会话会抛异常，交给调用方降级。"""
    import tkinter as tk
    from tkinter import font as tkfont

    out = {"v": None}
    root = tk.Tk()
    root.title("这一期的标题")
    root.attributes("-topmost", True)
    root.resizable(False, False)
    root.configure(bg="#14181f")
    W, H = 880, 620
    sw, sh = root.winfo_screenwidth(), root.winfo_screenheight()
    root.geometry(f"{W}x{H}+{(sw - W) // 2}+{max(0, (sh - H) // 3)}")

    f_title = tkfont.Font(family="Microsoft YaHei", size=13, weight="bold")
    f_body = tkfont.Font(family="Microsoft YaHei", size=10)
    f_small = tkfont.Font(family="Microsoft YaHei", size=9)

    tk.Label(root, text="这一期的标题", font=f_title, fg="#e8eef6", bg="#14181f").pack(
        anchor="w", padx=18, pady=(14, 2))
    tk.Label(root, text="10–18 字，一句话；不提主人，不用问号感叹号", font=f_small,
             fg="#8fa3bb", bg="#14181f").pack(anchor="w", padx=18)

    box = tk.Frame(root, bg="#0f131a")
    box.pack(fill="both", expand=True, padx=18, pady=(10, 8))
    txt = tk.Text(box, wrap="char", font=f_body, bg="#0f131a", fg="#c9d6e6",
                  insertbackground="#c9d6e6", relief="flat", height=16, spacing1=4, spacing3=6)
    txt.pack(fill="both", expand=True, side="left", padx=(8, 0), pady=6)
    sb = tk.Scrollbar(box, command=txt.yview)
    sb.pack(side="right", fill="y")
    txt.configure(yscrollcommand=sb.set)
    # **最后一段就是盘面/PA**（槽序：挂单 → 他 → 盘面），单独标出来——
    # 起标题的人真正要判断的是它对不对、说没说清口径（2026-12-08）。
    for i, ln in enumerate(lines, 1):
        if i == len(lines):
            txt.insert("end", "【盘面 / PA —— 起标题前先看这段对不对】\n")
            txt.tag_add("tape", "end-1c linestart", "end-1c lineend")
            txt.insert("end", f"{ln}\n")
            txt.tag_add("tape", f"end-{len(str(ln)) + 1}c", "end-1c")
            txt.tag_configure("tape", foreground="#7fd4a8")
        else:
            txt.insert("end", f"{i}. {ln}\n\n")
    txt.configure(state="disabled")

    bottom = tk.Frame(root, bg="#14181f")
    bottom.pack(fill="x", padx=18, pady=(0, 14))
    tk.Label(bottom, text="标题：", font=f_body, fg="#e8eef6", bg="#14181f").pack(side="left")
    var = tk.StringVar(value=default)
    ent = tk.Entry(bottom, textvariable=var, font=f_body, bg="#0f131a", fg="#ffffff",
                   insertbackground="#ffffff", relief="flat", width=46)
    ent.pack(side="left", ipady=5, padx=(0, 10))
    ent.focus_set()
    ent.select_range(0, "end")

    tick = {"n": timeout if timeout > 0 else 0}

    def _close(v):
        out["v"] = v
        root.destroy()

    def _ok(*_):
        _close(var.get().strip())

    def _skip(*_):
        _close("")

    btns = tk.Frame(root, bg="#14181f")
    btns.pack(fill="x", padx=18, pady=(0, 8))
    tk.Button(btns, text="确定（回车）", command=_ok, font=f_body, bg="#2a6df4",
              fg="#ffffff", relief="flat", padx=18, pady=5, cursor="hand2").pack(side="right")
    tk.Button(btns, text="跳过（用日期）", command=_skip, font=f_body, bg="#2a3242",
              fg="#c9d6e6", relief="flat", padx=14, pady=5, cursor="hand2").pack(
        side="right", padx=(0, 10))

    # **逐段打回**（2026-12-08）：勾哪几段就重写哪几段，没勾的**原样保留**。
    # 全部重写会把已经不错的那一段也冲掉，而人往往只想改其中一段。
    why_var = tk.StringVar(value="")
    tk.Label(root, text="打回理由（可空，会原样交给她）：", font=f_small,
             fg="#8fa3bb", bg="#14181f").pack(anchor="w", padx=18, pady=(0, 2))
    why = tk.Entry(root, textvariable=why_var, font=f_body, bg="#0f131a", fg="#ffd479",
                   insertbackground="#ffd479", relief="flat")
    why.pack(fill="x", padx=18, ipady=4, pady=(0, 6))

    pick = tk.Frame(root, bg="#14181f")
    pick.pack(fill="x", padx=18, pady=(0, 8))
    tk.Label(pick, text="打回哪几段（不勾 = 全部保留）：", font=f_small,
             fg="#8fa3bb", bg="#14181f").pack(side="left")
    vars_ = []
    for i in range(len(lines)):
        v = tk.BooleanVar(value=False)
        vars_.append(v)
        tk.Checkbutton(pick, text=f"第{i + 1}段", variable=v, font=f_small,
                       fg="#e8eef6", bg="#14181f", selectcolor="#0f131a",
                       activebackground="#14181f", activeforeground="#ffffff",
                       highlightthickness=0).pack(side="left", padx=(8, 0))

    def _rewrite(*_):
        idx = [i for i, v in enumerate(vars_) if v.get()]
        if not idx:
            _close("")                      # 一段都没勾 = 不改，当跳过处理
            return
        _close("__REWRITE__\t" + ",".join(str(i) for i in idx)
               + "\t" + why_var.get().strip())

    tk.Button(btns, text="按勾选重写", command=_rewrite, font=f_body, bg="#7a3b1f",
              fg="#ffd6b8", relief="flat", padx=14, pady=5, cursor="hand2").pack(
        side="left")
    cd = tk.Label(root, text="", font=f_small, fg="#8fa3bb", bg="#14181f")
    cd.pack(anchor="w", padx=18, pady=(0, 10))

    def _tick():
        if tick["n"] <= 0:
            cd.configure(text="无人应答——已自动跳过，用日期当标题")
            root.after(400, lambda: _skip())
            return
        tick["n"] -= 1
        cd.configure(text=f"无人应答 {tick['n']} 秒后自动跳过（用日期当标题）")
        root.after(1000, _tick)

    root.bind("<Return>", _ok)
    root.bind("<Escape>", _skip)
    root.protocol("WM_DELETE_WINDOW", _skip)
    if timeout > 0:
        _tick()
    root.mainloop()
    return out["v"]


def ask_input(default: str) -> str | None:
    """没有桌面时的降级：终端里问一句。非交互环境会拿到 EOFError。"""
    try:
        s = input(f"这一期的标题（直接回车用「{default}」，输入 - 跳过）：").strip()
    except (EOFError, OSError):
        return None
    return "" if s == "-" else (s or default)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", required=True)
    ap.add_argument("--timeout", type=int, default=300,
                    help="弹窗无人应答多少秒后自动跳过（0 = 一直等）")
    ap.add_argument("--force", default="", help="直接指定标题，不弹窗")
    a = ap.parse_args()

    dflt = existing_title(a.date) or default_title(a.date)
    if a.force:
        print(a.force.strip())
        return 0

    title = None
    try:
        title = ask_gui(dflt, lines_of(a.date), a.timeout)
    except Exception as e:                       # 无桌面 / 无 tkinter / 无会话
        print(f"[title] 弹窗不可用（{type(e).__name__}），改用终端输入", file=sys.stderr)
        title = ask_input(dflt)

    if title is None:                            # 两样都不行：不阻塞，用日期
        title = ""
        print("[title] 没有可用的人机界面，用日期兜底", file=sys.stderr)
    print(title.strip())
    return 0


if __name__ == "__main__":
    sys.exit(main())
