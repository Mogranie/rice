"""让她交代一遍自己的交易系统（Day 10 片尾那段）。

## 为什么要单独一个脚本

`decisions` 那条流程是"讲今天"：动没动、盘面、下个交易日。这一段讲的是**这套系统本身**，
素材也不在今天的账里——在程序的结构和那几条参数里。塞进 `decisions` 会让那条提示词
同时干两件事，两边都会讲不清。

## 2026-11-17 起：这一版是**第一版**

旧的程序史（手写挂单 → 日线程序化 → 统一接口）已经从提示词里拿掉了。
`strategy/changelog.md` 也只留一条 v1 记录——因为 `journal.py` 会把 changelog
塞进 `journal.md`，而 `edit.py` 又把 `journal.md` 当记忆交给她。
**旧史是从这条链子漏进去的，所以源头必须清掉，不能只改提示词。**

## 素材从哪来

全部是她的账和她自己的程序，没有一句是编的：

  `current.py` 里的常量  —— 只给她当谈资，不让逐条念
  时钟常量（CLOCK_MIN / END_MIN / 一天叫几次）—— 从 `intraday.py` 读，不在这里写死
  分钟K的历史天数        —— 同上

用法：
    python gen_system_intro.py --date 2026-11-17
产出：
    video/data/system_intro_<date>.json  {"section":"sys_report","lines":[...],"pseudocode":[...]}
    video/data/pseudocode_<date>.txt     伪代码原文，`make_code_card --pseudo` 直接吃
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8", errors="replace")

ROOT = Path(__file__).resolve().parents[1]          # rice/video
RICE = ROOT.parent
TRADE = RICE / "trade"
DATA = ROOT / "data"

# **时钟次数和间隔一律从 `strategy/intraday.py` 读，不要在这里写死。**
# 2026-11-16 这里写死过"每 5 分钟 / 一天 46 次"，而那一刻模型真值是 1 分钟 / 226 次，
# 她照着错的数在片子里报了一遍。常量只有一个来源。
sys.path.insert(0, str(RICE / "strategy"))
import intraday as _I  # noqa: E402

CLOCK_MIN = _I.CLOCK_MIN
END_MIN = _I.END_MIN
CLOCKS_PER_DAY = 1 + len([m for m in range(1, _I.SESSION_LEN + 1)
                          if m % CLOCK_MIN == 0 and m <= _I.SESSION_LEN - END_MIN])

# 和 `verify_decisions.MOODS` 同一份词表。她偶尔自创（2026-11-17 写了「谨慎」），
# 不拦的话 `make_script` 会静默退回默认表情——观众看到的是一张错的脸。
MOODS = ("平静", "得意", "懊恼", "惊讶", "疲惫", "专注", "无奈", "难过", "倔强", "看盘", "紧巴")

# 程序里那几个常量：只当谈资给她，明令不许逐条念。
PARAM_KEYS = ("TARGET_DAILY", "COMMISSION_MIN", "SELL_DAY_GAIN", "MIN_T_GAP",
              "TAIL_MINUTES", "POS_MAX_NAV", "TREND_UP_RATIO", "MIN_HISTORY")


def params_from(src: str) -> dict:
    """从程序里抠出常量。给不了就不给——绝不替她编一个数。"""
    out = {}
    for line in src.splitlines():
        s = line.strip()
        for k in PARAM_KEYS:
            if s.startswith(k) and "=" in s:
                try:
                    out[k] = s.split("=", 1)[1].strip()
                except Exception:
                    pass
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", required=True)
    ap.add_argument("--out", default="")
    ap.add_argument("--temp", type=float, default=1.1)
    a = ap.parse_args()

    src = (RICE / "strategy" / "current.py").read_text(encoding="utf-8")
    facts = {
        "今天": a.date,
        "它的身份": "第一版。从这一天起开始跑，之前没有别的版本。",
        "它一天被叫几次": CLOCKS_PER_DAY,
        "两次之间的间隔（分钟）": CLOCK_MIN,
        "收盘前多少分钟停手": END_MIN,
        "它手上的分钟K": f"最近 {_I.INTRADAY_HISTORY_DAYS} 个交易日的逐分钟K，"
                        f"加上今天到目前为止；都是 1 分钟一根",
        "它能做的动作": ["挂限价单", "挂市价单", "撤单"],
        "单子不会自己消失": "不撤就一直挂着，占着能卖的手数和现金；收盘统一作废",
        "两种K线别搞混": {
            "日K": "一天一根。**MA5 / MA20 是拿日K 收盘价算的**；"
                  "'历史不足二十根就不动手'说的也是 20 根**日K**。",
            "分钟K": f"一分钟一根。手上有最近 {_I.INTRADAY_HISTORY_DAYS} 个交易日的逐分钟K，"
                    "用来判断当天走到哪儿、今天的高点低点在哪。",
        },
        "现在的程序里的数": params_from(src),
        "她现在的账": json.loads((TRADE / "account.json").read_text(encoding="utf-8")),
    }

    tmp = DATA / f"_sys_intro_facts_{a.date}.json"
    tmp.write_text(json.dumps(facts, ensure_ascii=False, indent=2), encoding="utf-8", newline="\n")
    raw_out = DATA / f"_sys_intro_raw_{a.date}.json"

    cmd = [sys.executable, str(RICE / "whale.py"),
           "--role", str(RICE / "docs" / "PROMPT_SYSTEM_INTRO.md"),
           "--facts", str(tmp), "--out", str(raw_out), "--temp", str(a.temp)]
    r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8",
                       env={**__import__("os").environ, "PYTHONIOENCODING": "utf-8"})
    if r.returncode != 0:
        print((r.stdout or "") + (r.stderr or ""))
        raise SystemExit("她这段没写成")

    obj = json.loads(raw_out.read_text(encoding="utf-8-sig"))
    lines = [x.strip() for x in (obj.get("lines") or []) if str(x).strip()]
    moods = [str(x).strip() for x in (obj.get("moods") or [])]
    if not lines:
        raise SystemExit("她给空了")
    if len(moods) != len(lines):
        print(f"[sys_intro] ⚠ moods {len(moods)} 个 / lines {len(lines)} 段，按顺序补齐")
        moods = (moods + ["平静"] * len(lines))[: len(lines)]
    # 心情必须是那十一个词之一——她偶尔会自创（这次写了「谨慎」）。
    # 不在这里拦，`make_script` 会静默退回默认表情，观众看到的是错的脸。
    bad = [(i, m) for i, m in enumerate(moods) if m not in MOODS]
    if bad:
        print(f"[sys_intro] ⚠ 非法心情 {[f'{i+1}:{m}' for i, m in bad]} → 改回「平静」")
        moods = [m if m in MOODS else "平静" for m in moods]

    # 伪代码不由她交：它要和她程序逐条对得上，交给她写就会和源码分叉
    # （2026-11-17 实测三版全对不上：`acct.prev_close` 不存在、买回分支放错位置、
    #  凭空出现 `min(sellable-sold,100)`）。权威版本是 `docs/SYSTEM_PSEUDOCODE.txt`，
    # 由维护方照着 `strategy/current.py` 写死。
    pseudo_doc = RICE / "docs" / "SYSTEM_PSEUDOCODE.txt"
    pseudo_lines = [ln.rstrip() for ln in
                    pseudo_doc.read_text(encoding="utf-8").splitlines()] if pseudo_doc.exists() else []

    out = {"section": "sys_report", "date": a.date,
           "title": "我的交易系统", "lines": lines, "moods": moods}
    dst = Path(a.out) if a.out else DATA / f"system_intro_{a.date}.json"
    dst.write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8", newline="\n")
    tmp.unlink(missing_ok=True)
    raw_out.unlink(missing_ok=True)
    print(f"[sys_intro] {len(lines)} 段 / {sum(len(x) for x in lines)} 字 → {dst.name}")
    print(f"            伪代码用 {pseudo_doc.name}（{len(pseudo_lines)} 行，受控文件）")
    for i, (l, m) in enumerate(zip(lines, moods), 1):
        print(f"  {i}. [{m}] {l}")


if __name__ == "__main__":
    main()
