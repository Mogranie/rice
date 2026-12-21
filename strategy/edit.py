"""她改自己的策略程序。

流程：
  1. 取当前策略源码 + 它最近的回测结果 + 她的账；
  2. 连同 `docs/PROMPT_STRATEGY.md`（她在改什么）一起去问模型；
  3. 模型回的是一份**完整的 Python 文件**（或空 = 不改）；
  4. 语法/AST/运行/输出四道校验 + 回测，都过才采用。

没通过就**不采用**，也不回退——老版本继续跑。宁可维持现状，也不用一段没验证过的代码去下真单。
"""

from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
import sys
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
RICE = HERE.parent
sys.path.insert(0, str(HERE))
import backtest as B  # noqa: E402
import engine as E    # noqa: E402
import intraday as I  # noqa: E402

# 验收只判"能不能跑"。活跃度指标（事件/日、手/日、仓位天花板）照样打印，
# 但**不做门槛**——2026-11-16 试过做成硬闸，副作用是她为过闸凑笔数。


def adopt(src: str, note: str = "") -> Path:
    cur = HERE / "current.py"
    before = cur.read_text(encoding="utf-8") if cur.exists() else ""
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    (HERE / "versions").mkdir(exist_ok=True)
    if before:
        (HERE / "versions" / f"{stamp}-before.py").write_text(before, encoding="utf-8", newline="\n")
    cur.write_text(src.strip() + "\n", encoding="utf-8", newline="\n")
    (HERE / "versions" / f"{stamp}-after.py").write_text(src.strip() + "\n",
                                                         encoding="utf-8", newline="\n")
    # 节目里要展示"她改了什么"——把前后两版和理由存成一份 diff 记录
    import difflib
    diff = list(difflib.unified_diff(before.splitlines(), src.strip().splitlines(),
                                     "before", "after", lineterm="", n=2))
    (HERE / "diffs").mkdir(exist_ok=True)
    (HERE / "diffs" / f"{stamp}.json").write_text(
        json.dumps({"ts": stamp,
                    "before": before, "after": src.strip(), "diff": diff},
                   ensure_ascii=False, indent=2), encoding="utf-8", newline="\n")
    _today = f"{datetime.now():%Y-%m-%d}"
    _eff = _next_trading_day(_today)
    _carry = _close_prev_version(_prev_day(_eff), _eff)
    _full = "\n".join(x for x in ((_carry or "").strip(), (note or "").strip()) if x)
    with (HERE / "changelog.md").open("a", encoding="utf-8", newline="\n") as f:
        f.write(f"\n## {_today} · 新版本（下一次改动前有效）\n\n"
                f"- **生效：{_eff} ~ 至今**\n"
                # 她自己写的那段"节目里要这么说"。这段话**同时**是明天的台词和
                # 这条版本记录的正文——所以 changelog 里存一份，片子里也念它。
                + (f"- 她在片子里是这么说的：{_full}\n" if _full else ""))
    return cur


# 「她的看法」判据：只保留带判断的句子，把逐笔清单滤掉（2026-11-17 定）。
# 她的一段话往往是"09:40 挂 4 手 1.265，09:45 撤单——本来想接回来，结果白等了"
# 这种"账 + 看法"混写。喂给策略改写时只要后半截。
_VIEW_MARKS = ("本来", "想", "打算", "以为", "结果", "好在", "可惜", "下次", "不该",
               "应该", "其实", "白", "后悔", "值得", "这说明", "算是", "不够",
               "我没", "我该", "错在", "问题是", "太")


def views_only(lines: list) -> list:
    """从她的台词里只挑"看法"句子，丢掉流水账。"""
    import re as _re
    out = []
    for ln in lines:
        for_seg = _re.split(r"[。；！？\n]", str(ln))
        for s in for_seg:
            s = s.strip()
            if len(s) < 6:
                continue
            if any(w in s for w in _VIEW_MARKS):
                out.append(s + "。")
    return out


def _next_trading_day(d: str) -> str:
    """生效日：采纳当天的下一个工作日（跳过周六周日；不认节假日）。"""
    import datetime as _dt
    cur = _dt.date.fromisoformat(d) + _dt.timedelta(days=1)
    while cur.weekday() >= 5:
        cur += _dt.timedelta(days=1)
    return cur.isoformat()


def _prev_day(d: str) -> str:
    import datetime as _dt
    return (_dt.date.fromisoformat(d) - _dt.timedelta(days=1)).isoformat()


def _close_prev_version(end_date: str, new_start: str = "") -> None:
    """把上一版还开着的 `生效：… ~ 至今` 收尾成 `~ end_date`。

    这是"过期版本自然是错的"那条的实现：每版都有一段生效区间，
    后来被下一版接上就自动封闭——她读到区间就知道哪条还在用、哪条已经作废。
    """
    f = HERE / "changelog.md"
    if not f.exists():
        return
    txt = f.read_text(encoding="utf-8")
    i = txt.rfind("~ 至今")
    if i < 0:
        return
    # **同一生效日又改了一版**：上一版还没上过场，收尾会写成
    # "2026-12-09 ~ 2026-12-08"（起点晚于终点，读者一看就是坏了）。
    # 这种情况不能收尾，要**整条删掉**——它从未生效。
    # 但它的说明**必须带过去**：同一天改了两版，是"一次改动"，不是两次；
    # 把前一版的话丢了，changelog 就读不到完整内容（2026-12-08 踩过）。
    if new_start:
        _blk = txt.rfind("\n## ", 0, i)
        if _blk >= 0:
            _seg = txt[_blk:i]
            _m = re.search(r"生效：(\d{4}-\d{2}-\d{2})", _seg)
            if _m and _m.group(1) >= new_start:
                _carry = ""
                _mm = re.search(r"她在片子里是这么说的：(.*)", _seg, re.S)
                if _mm:
                    _carry = _mm.group(1).strip()
                f.write_text(txt[:_blk].rstrip() + "\n",
                             encoding="utf-8", newline="\n")
                return _carry
    f.write_text(txt[:i] + f"~ {end_date}" + txt[i + len("~ 至今"):],
                 encoding="utf-8", newline="\n")
    return ""


def verify(src: str) -> tuple[bool, str, dict]:
    """两套回测都要跑，因为它们问的不是同一件事。

    - **日线回测**只检查"这份代码本身没坏"：盘前分支会在每根日 K 上跑一遍，
      证明它不抛异常、不越界、不超现金。它是语法/逻辑的体检。
    - **日内回测**反映她一天到底动几次手、卖出去的有没有接回来。

    只判"能不能跑"，**不设活跃度门槛**（2026-11-16 去掉）。
    上一版加过「事件/日 ≥ 1.5」「手/日 ≥ 26」这类闸，本意是把"每天 0.1%"
    变成机械判据；实测它的副作用更大：她为了过闸去凑笔数，而不是去讲清楚逻辑。
    数字照样打出来给人看，判断留给人。
    """
    try:
        E.check_source(src)
    except E.StrategyError as e:
        return False, str(e), {}

    day = B.backtest(src)
    if day.get("error"):
        return False, "日线回测：" + day["error"], {"daily": day}

    try:
        intra = I.run(src)
    except SystemExit as e:
        return False, str(e), {"daily": day}
    if intra.get("error"):
        return False, "日内回测：" + intra["error"], {"daily": day, "intraday": intra}

    return True, "", {"daily": day, "intraday": intra}


def propose(prompt_role: Path, facts: dict | None, temp: float,
            extra: str = "", from_scratch: bool = False,
            base_src: str | None = None) -> dict:
    """问模型要一份策略。

    `from_scratch=True` 时**不把旧代码交给她**。
    理由（2026-11-16 实测）：让她"改"自己那份旧文件，六次尝试最大持仓只从 3 手
    走到 10 手，始终突破不了 `nav * 0.15` 那一行——那些数字就在她眼前，
    她只去改"有意思"的部分（卖出触发、买回条件），不改仓位那两行。
    空手重写是解锚点的唯一办法：她手里只有接口和一笔真实的账，没有可以照抄的旧数。
    实测结果：空手重写后最大持仓直接到了 14 手，目标仓位逻辑里出现 50% 档。

    `base_src` 用来让她在**自己刚写的那一版**上迭代，而不是回到 `current.py`。
    否则每一轮"收一收"都会把她自己的成果扔掉，从生产版本重新起跑。
    """
    cur_src = base_src if base_src is not None else E.load()
    bars = E.bars_from_cache()
    facts = dict(facts or {})
    facts["bars_last5"] = bars[-5:]
    facts["minute_days"] = len(I.load_minute_days())
    facts["acct"] = json.loads((RICE / "trade" / "account.json").read_text(encoding="utf-8"))

    # ── 把"她自己的历史"交给她（2026-11-17 补）──────────────────
    # 原来这两样都没进提示词：
    #   · `changelog.md` 只被 edit.py **写**，从来没人**读**给她——
    #     所以她每改一版都看不到上一版为什么改，容易把之前的修法又改回去；
    #   · 她每天在片子里"对今天交易的看法"（decisions 的台词）也没回灌——
    #     而那正是最直接的改进动力："我白等了一上午"应该能推动下一版。
    # **全量**版本史（2026-11-17 定）。改动不常发生，攒一年也就几十条；
    # 只给她最后几条的话，她会把三个月前修过的东西又改回去。
    # 万一真的长到离谱，从**最旧的一端**截断并留一行说明——最新的那几条永远完整。
    _cl = HERE / "changelog.md"
    if _cl.exists():
        _txt = _cl.read_text(encoding="utf-8")
        _CAP = 24000
        if len(_txt) > _CAP:
            _cut = _txt[-(_CAP - 200):]
            _i = _cut.find("\n## ")
            if _i > 0:
                _cut = _cut[_i:]
            _txt = "（更早的版本记录已省略；最近这几条完整）\n" + _cut
        facts["version_history"] = _txt

    # **最近 5 个交易日的完整记录**（2026-11-17 定）：
    #   她的台词（对交易的看法）+ 当天的逐笔挂单/成交/撤单。
    # 逐笔不在 decisions.json 里——它在每期归档的 `facts.json` 的 `orders_log`。
    # 只给她台词的话，她能看到"我说了白等一上午"，却看不到"那天其实挂了 5 张单、
    # 4 张撤了"——而后者才是能落成规则的证据。
    _days = []
    _ed = RICE / "video" / "episodes"
    if _ed.exists():
        for _dir in sorted([d for d in _ed.iterdir() if d.is_dir()
                            and d.name[:2] == "20"])[-5:]:
            _rec = {"date": _dir.name}
            _dp, _fp = _dir / "decisions.json", _dir / "facts.json"
            if _dp.exists():
                try:
                    _d = json.loads(_dp.read_text(encoding="utf-8"))
                    # **只要看法，不要流水账**（2026-11-17 定）：
                    # 逐笔清单已经单独放在「当天的单」里了，台词里的清单部分是重复的，
                    # 而且会把她的判断淹掉。
                    _v = views_only(_d.get("lines") or [])
                    if _v:
                        _rec["我那天怎么说的"] = _v
                    if _d.get("approach"):
                        _rec["留到下次的话"] = str(_d["approach"])
                except Exception:
                    pass
            if _fp.exists():
                try:
                    _fo = json.loads(_fp.read_text(encoding="utf-8"))
                    _o = _fo.get("orders_log") or []
                    # 兜底：`orders_log` 是 2026-11-17 才加的字段，更早的期没有它，
                    # 只能退回 `my_fills`（**只有成交、没有撤单**）。补一句说明，
                    # 免得她把"那天只成交 0 笔"误读成"那天什么都没做"。
                    _only_fills = False
                    if not _o:
                        _fl = _fo.get("my_fills") or []
                        if _fl:
                            _only_fills = True
                            _rows0 = []
                            for _f2 in _fl:
                                _rows0.append(
                                    f"{_f2.get('time')} "
                                    f"{'买' if _f2.get('side') == 'buy' else '卖'}"
                                    f"{_f2.get('lots')}手 成{_f2.get('price')}")
                            _rec["当天的单"] = (_rows0 +
                                            ["（这天只有成交记录；撤单/挂单日志从 11-17 起才有）"])
                    if _o:
                        _rows = []
                        for _x in _o:
                            _px = ("市价" if _x.get("type") == "market"
                                   else f"{float(_x['price']):.3f}"
                                   if _x.get("price") is not None else "?")
                            _tail = {"filled": f"成{_x['fill_price']} @{_x['closed_at']}",
                                     "cancelled": f"撤 @{_x['closed_at']}",
                                     "expired": f"作废 @{_x['closed_at']}",
                                     "rejected": "被拒"}.get(
                                         str(_x.get("outcome")), str(_x.get("outcome")))
                            _rows.append(f"{_x.get('at')} "
                                         f"{'买' if _x.get('side') == 'buy' else '卖'}"
                                         f"{_x.get('lots')}手 挂{_px} → {_tail}")
                        _rec["当天的单"] = _rows
                except Exception:
                    pass
            if '当天的单' not in _rec and '我那天怎么说的' in _rec:
                _rec['当天的单'] = ['（那天没有挂单，也没有成交）']
            if len(_rec) > 1:
                _days.append(_rec)
    if _days:
        facts["recent_days"] = _days

    if from_scratch:
        # 不给她看旧代码，也不给旧回测——那两样都是锚。
        # 只给：她的真实账户、最近 5 根日 K、分钟数据有几天。
        facts["note"] = "这是从头写一份，不是改旧的。"
    else:
        bt = B.backtest(cur_src)
        try:
            it = I.run(cur_src)
        except SystemExit as e:
            it = {"error": str(e)}
        facts["current_strategy_src"] = cur_src
        facts["current_backtest"] = B.fmt(bt)
        facts["current_intraday"] = I.fmt(it) if not it.get("error") else "跑挂了：" + it["error"]
        facts["recent_fills"] = (it.get("trades") or [])[-12:] if not it.get("error") else []
    if extra:
        # 上一版没过校验：把错误原文交回去，让她自己改。
        # 校验失败不该是一条死路——她写的代码，她有权知道哪儿错了。
        facts["last_reject"] = extra

    tmp = HERE / "_facts_for_edit.json"
    tmp.write_text(json.dumps(facts, ensure_ascii=False, indent=2), encoding="utf-8", newline="\n")
    out = HERE / "_edit_out.json"
    cmd = [sys.executable, str(RICE / "whale.py"),
           "--role", str(prompt_role),
           "--memory", str(RICE / "trade" / "journal.md"),
           "--rules", str(RICE / "trade" / "my_rules.md"),
           "--facts", str(tmp), "--out", str(out), "--temp", str(temp)]
    r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8")
    if r.returncode != 0:
        print((r.stdout or "") + (r.stderr or ""))
        raise SystemExit("模型调用失败")
    return json.loads(out.read_text(encoding="utf-8"))


def main():
    ap = argparse.ArgumentParser(description="让她改自己的策略程序")
    ap.add_argument("--role", default=str(RICE / "docs" / "PROMPT_STRATEGY.md"))
    ap.add_argument("--from-file", default="", help="直接采用某个文件（人工审过的）")
    ap.add_argument("--temp", type=float, default=1.1)
    ap.add_argument("--adopt", action="store_true", help="通过校验就采用")
    ap.add_argument("--hint", default="",
                    help="把上一版的回测结论交回给她（事实，不是让她抄的答案）")
    ap.add_argument("--hint-file", default="",
                    help="同 --hint，但从文件读。多行中文走命令行会被 PowerShell 拆成多个参数")
    ap.add_argument("--from-scratch", action="store_true",
                    help="不把旧代码交给她，让她空手重写（解锚点用）")
    ap.add_argument("--base", default="",
                    help="拿哪个文件当她的底稿（默认 current.py）。"
                         "让她在自己刚写的那一版上迭代时用它，别把她自己的成果扔掉")
    ap.add_argument("--review", action="store_true",
                    help="让她把自己现在这段代码读一遍并确认（或改）")
    a = ap.parse_args()

    if a.review:
        # 读回确认：代码是不是她想要的那套，由她说了算。确认的结论写回 changelog，
        # 以后这段就是她"解释得清"的东西。
        prop = propose(Path(RICE / "docs" / "PROMPT_REVIEW.md"), {"review_mode": True}, a.temp)
        notes = (prop.get("notes") or "").strip()
        print("[review] 她的说法：" + (notes or "（没说）"))
        if prop.get("confirm") is False:
            # 她说不对：把她的意见带进下一轮，让她重新生成完整代码（那条路 JSON 才装得下）
            fix = (prop.get("fix") or notes or "").strip()
            print("[review] 她认为要改：" + (fix or "（没说）"))
            proposal, ok, err, res = {}, False, "", {}
            for attempt in range(1, 4):
                proposal = propose(Path(a.role), None, a.temp, "自查意见：" + fix)
                src = (proposal.get("strategy") or "").strip()
                if not src:
                    print("[review] 这一轮她没给代码")
                    break
                ok, err, res = verify(src)
                print(f"[review] 第 {attempt} 版｜校验 {'通过' if ok else '失败：' + err}")
                if ok:
                    break
                fix = fix + "\n上一版校验报错：" + err
            if ok:
                adopt(proposal["strategy"], "自查后重写：" + fix, proposal.get("expect", ""))
                print("[review] 已采用她自查后的版本")
        else:
            print("[review] 她确认这段就是她要的")
            with (HERE / "changelog.md").open("a", encoding="utf-8", newline="\n") as f:
                f.write(f"\n## {__import__('datetime').datetime.now():%Y-%m-%d %H:%M}\n\n"
                        f"- 自查确认：{notes or '（没说）'}\n")
        return

    if a.from_file:
        src = Path(a.from_file).read_text(encoding="utf-8")
        proposal = {"strategy": src, "why": "人工写入 " + Path(a.from_file).name, "expect": ""}
        ok, err, res = verify(src)
        print(f"[strategy] 校验 {'通过' if ok else '失败：' + err}")
        if not ok:
            raise SystemExit("没有采用——校验没过")
    else:
        proposal, ok, err, res = {}, False, "", {}
        extra = a.hint or ""
        if a.hint_file and Path(a.hint_file).exists():
            extra = Path(a.hint_file).read_text(encoding="utf-8").strip()
        base = ""
        if a.base and Path(a.base).exists():
            base = Path(a.base).read_text(encoding="utf-8")
        for attempt in range(1, 4):          # 最多三次：把校验错误原样交回去让她改
            proposal = propose(Path(a.role), None, a.temp, extra,
                               from_scratch=a.from_scratch, base_src=base or None)
            src = (proposal.get("strategy") or "").strip()
            if not src:
                print("[strategy] 她决定不改。理由：" + (proposal.get("why") or "（没写）"))
                return
            ok, err, res = verify(src)
            print(f"[strategy] 第 {attempt} 次提交｜校验 {'通过' if ok else '失败：' + err}")
            if ok:
                break
            extra = err
        if not ok:
            raise SystemExit("三次都没过校验，没有采用（老版本继续跑）")
        src = (proposal.get("strategy") or "").strip()

    # 两套结果分开打：日线那份只说明"代码没坏"，日内那份才是她这一天动几次手的依据。
    # from_scratch 时"现在"那一组就是她要看的方向盘，照样打。
    old_day = B.backtest(E.load())
    try:
        old_it = I.run(E.load())
    except SystemExit as e:
        old_it = {"error": str(e)}
    print(f"[strategy] 现在·日线：{B.fmt(old_day)}")
    print(f"[strategy] 现在·日内：{I.fmt(old_it)}")
    print(f"[strategy] 新版·日线：{B.fmt(res['daily'])}")
    print(f"[strategy] 新版·日内：{I.fmt(res['intraday'])}")
    it = res["intraday"]
    print(f"[strategy] 新版·活跃度：事件/日 {it['events_per_day']}｜手/日 {it['trades_per_day']}｜"
          f"做T日 {it['roundtrip_days']}/{it['days']}｜卖飞日 {it['fly_days']}｜"
          f"最大持仓 {it.get('max_lots', 0)} 手")
    print(f"[strategy] 她说的理由：{proposal.get('why') or '（没写）'}")
    if a.adopt:
        p = adopt(src, proposal.get("why", ""), proposal.get("expect", ""))
        print(f"[strategy] 已采用 → {p.name}")
    else:
        print("[strategy] 未采用（加 --adopt）")


if __name__ == "__main__":
    main()
