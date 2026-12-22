"""日更全链：一条命令从取数跑到成片。

步骤（谁做 / 挂了会怎样）：

     1  取数（当日 1 分钟 + 日K）  make_kline_minute / ensure_daily   后面全没法做，直接停
     2  开盘记账 + 回放昨日挂单      ledger newday / replay             账和画面对不上
     3  取主人当天成交（账本→时刻）  master_from_ledger                 主人段空着
     4  画当日分K + 各层（5 分钟）   make_kline_minute                  图错＝全片错
     5  收盘记账 + 账本自证          ledger mark            **硬失败，不出片**
     6  组装事实                    make_facts                         她读到错数据
     7  程序定单                    strategy/run_once                  fail-closed：今天不挂单
     8  账本表 → 她的事实            ledger_view / facts_for_her        **必须在 9 之前**
     9  她出台词                    whale.py（唯一 LLM）                —
    10  交稿复核                    verify_decisions                   不过回灌重跑一次，仍不过停机
    11  锁定计划（逐单过硬规则）      ledger lock-plan                   硬失败
    12  台本→配音→时间轴→编译→质检  make_script / tts / timing / …     质检红就停
    13  渲染→封面→BGM→音轨自检→归档 hyperframes CLI + finalize          没音轨＝硬失败

谁读什么（"活的"文件就这些）：
    给她看：角色层（PROMPT_SCRIPT 的 role 区间）+ facts_her + ledger_view + current.py
    程序读：rules.json / account.json / plans / fills.jsonl / nav_history.jsonl /
            strategy/current.py / data/*.json / assets/*
    只给人看：docs/TODO.md（现状与待办）、docs/PIPELINE.md（这张表的详版）

三条不等人的规矩：
    1. 单子由程序定，模型只解释。策略挂了就今天不挂单。
    2. 账要先出，再让她说话——她要照抄明天的单，也要读今天的成交。
    3. 画面和台词同源：图上的净值、涨跌、挂单价全部来自同一份数据，C9/C10 就是查这个。

  python run_daily.py --date 2026-11-03              # 全跑（含渲染）
  python run_daily.py --date 2026-11-03 --no-render  # 只到质检
  python run_daily.py --date 2026-11-03 --no-llm     # 复用已有 decisions，不调模型

任一步失败立即停止，并打印是哪一步、什么错。
她（whale.py）只在第 9 步被调用，上下文里只有角色段 + 她的账 + 当日事实。
"""

import argparse
import json
import os
import re
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

RICE = Path(__file__).resolve().parent
VIDEO = RICE / "video"
TOOLS = VIDEO / "tools"
TRADE = RICE / "trade"
LAUNCHER = (Path.home() / ".dsh" / "profiles" / "web" / "node_modules"
            / "dsh-hyperframes" / "skills" / "hyperframes" / "scripts" / "plugin-cli.mjs")

# Windows 管道默认 cp936，`▸` 这种字符会直接把这个进程写崩。
sys.stdout.reconfigure(encoding="utf-8", errors="replace")
sys.stderr.reconfigure(encoding="utf-8", errors="replace")

# 从哪天起用"日内回放"替掉"按计划撮合"。
# 2026-11-17 是 Day 10：策略换成 v4（盘前定底仓 + 盘中每 5 分钟重算）之后的第一期。
# 早于这天的历史期仍走 replay.py —— 那天的成交是按静态计划撮合的，
# 用新口径重放会改写历史账（和 PROGRAM_ORDERS_FROM 同一个道理）。
INTRADAY_FROM = "2026-11-17"


# 心情词的合法枚举（和 `verify_decisions.MOODS` 同一份，改一处要改两处）。
MOODS = ("平静", "得意", "懊恼", "惊讶", "疲惫", "专注", "无奈", "难过", "倔强", "看盘", "紧巴")


def _version_effective_today(d: str) -> bool:
    """今天是不是某个新版策略的生效日？

    判据：`strategy/changelog.md` 里**最后一处** `生效日：YYYY-MM-DD` 等于 d。
    只有那天观众才第一次看见新版本在跑——其余日子再讲系统就是重复。

    没有 `生效日` 字段的旧条目（比如第一版）不触发：那是基线，没什么可"更新"的。
    """
    import re as _re
    p = RICE / "strategy" / "changelog.md"
    if not p.exists():
        return False
    try:
        txt = p.read_text(encoding="utf-8")
    except Exception:
        return False
    # 区间格式 `生效：YYYY-MM-DD ~ …`，取区间**起点**。
    hits = _re.findall(r"生效[：:]\s*(\d{4}-\d{2}-\d{2})", txt)
    return bool(hits) and hits[-1] == d


def _latest_version_date() -> str:
    """changelog 里最后一条 `生效：` 的起点日期（= 当前这一版的生效日）。"""
    import re as _re
    p = RICE / "strategy" / "changelog.md"
    if not p.exists():
        return ""
    hits = _re.findall(r"生效[：:]\s*(\d{4}-\d{2}-\d{2})",
                       p.read_text(encoding="utf-8"))
    return hits[-1] if hits else ""


def run(step: str, cmd: list, cwd: Path = None, quiet: bool = False) -> str:
    print(f"\n▸ {step}")
    # **子进程一律 utf-8**：父进程按 utf-8 解码，子进程若用 cp936（计划任务、干净终端）
    # 输出的中文到了这里就是乱码，而且子进程打 `✓` / `✗` 会直接 UnicodeEncodeError。
    # 2026-11-09 的定时任务就是这么死的（程序定单、账本表连续两步异常）。
    r = subprocess.run(cmd, cwd=str(cwd or RICE), capture_output=True, text=True,
                       encoding="utf-8", errors="replace",
                       env={**os.environ, "PYTHONIOENCODING": "utf-8"})
    out = (r.stdout or "") + (r.stderr or "")
    if r.returncode != 0:
        print(out.strip()[-2500:])
        raise SystemExit(f"\n✗ 第「{step}」步失败（exit {r.returncode}）")
    if not quiet:
        for line in out.strip().splitlines()[-6:]:
            print("   " + line)
    return out


def probe_media(path: Path) -> dict:
    """成片自检。Day 0 出过两次哑片，所以音轨是硬门槛，不是"看起来还行"。"""
    r = subprocess.run(["ffprobe", "-v", "error", "-show_entries",
                        "format=duration:stream=codec_type", "-of", "json", str(path)],
                       capture_output=True, text=True, encoding="utf-8", errors="replace")
    d = json.loads(r.stdout or "{}")
    kinds = [s.get("codec_type") for s in d.get("streams") or []]
    return {"duration": round(float((d.get("format") or {}).get("duration") or 0), 2),
            "has_audio": "audio" in kinds, "has_video": "video" in kinds}


def mean_volume(path: Path) -> float | None:
    r = subprocess.run(["ffmpeg", "-hide_banner", "-i", str(path),
                        "-af", "volumedetect", "-f", "null", "-"],
                       capture_output=True, text=True, encoding="utf-8", errors="replace")
    m = re.search(r"mean_volume:\s*(-?[\d.]+) dB", r.stderr or "")
    return float(m.group(1)) if m else None


def _m1_ready(date: str) -> tuple[bool, str]:
    """当日 1 分钟数据齐了没有：末根必须是 15:00，且至少 238 根。

    收盘集合竞价（14:57–15:00）里 14:58/14:59 常常没有逐笔，新浪那天只给 238 根——
    这是正常的，`make_kline_minute` 会补齐。但**如果末根不是 15:00**，说明数据还没收盘汇总。
    """
    p = VIDEO / "data" / f"588000_m1_{date}.json"
    if not p.exists():
        return False, "缓存不存在"
    try:
        bars = json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return False, "缓存读不出来"
    if not bars:
        return False, "缓存是空的"
    last = str(bars[-1].get("dt", ""))[11:16]
    if len(bars) < 238:
        return False, f"只有 {len(bars)} 根"
    if last != "15:00":
        return False, f"末根是 {last}"
    return True, f"{len(bars)} 根到 {last}"


def _verify(date: str) -> dict:
    """交稿复核：段数 / moods 枚举 / 价位手数逐字 / tape 数字白名单。

    这是硬关卡——复核器本身跑不起来也要停，不能当成"大概没问题"放过去。
    """
    r = subprocess.run([sys.executable, str(TOOLS / "verify_decisions.py"),
                        "--date", date, "--json"],
                       capture_output=True, text=True, encoding="utf-8", errors="replace")
    txt = (r.stdout or "").strip()
    try:
        return json.loads(txt.splitlines()[-1])
    except Exception:
        raise SystemExit(f"复核器跑不起来（exit {r.returncode}）：\n"
                         f"{(r.stderr or txt or '')[-800:]}")


def day_close(date: str) -> float | None:
    """从日线缓存里取当天的收盘价（账本收盘要用它重算净值）。"""
    rows = None
    for fp in (VIDEO / "data").glob("588000_daily_*.json"):
        try:
            rr = json.loads(fp.read_text(encoding="utf-8"))
        except Exception:
            continue
        if rr and (rows is None or (rr[-1]["date"], len(rr)) > (rows[-1]["date"], len(rows))):
            rows = rr
    for r in reversed(rows or []):
        if r["date"] == date:
            return float(r["close"])
    return None


def record_nav(path: Path, date: str, nav: float) -> None:
    """每期收盘把净值追加到 nav_history.jsonl —— 片尾那张累计盈亏曲线的唯一数据源。"""
    rows = []
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            if line.strip():
                rows.append(json.loads(line))
    rows = [r for r in rows if r.get("date") != date]
    rows.append({"date": date, "nav": round(nav, 2)})
    rows.sort(key=lambda r: r["date"])
    path.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n",
                    encoding="utf-8", newline="\n")


def latest_trade_day() -> str | None:
    """最近一个交易日的日期——用行情说话，不维护节假日表。

    取新浪 5 分钟 K 的最后一根：它的日期就是最近开过市的那个交易日。
    临时休市、调休都能自动跟上；代价是这一步要联网，所以拿不到就报错，
    不拿缓存猜（缓存过期会把交易日误判成休市，静默跳过比报错坏得多）。
    """
    try:
        import akshare as ak
        df = ak.stock_zh_a_minute(symbol="sh588000", period="5", adjust="")
        if df is not None and len(df):
            return str(df["day"].iloc[-1])[:10]
    except Exception as e:
        print(f"  取最新交易日失败：{type(e).__name__}")
    return None


def prev_trading_day(date: str) -> str:
    """从日线缓存里找 `date` 的上一个交易日。"""
    best = None
    for fp in (VIDEO / "data").glob("588000_daily_*.json"):
        rr = json.loads(fp.read_text(encoding="utf-8"))
        if rr and (best is None or (rr[-1]["date"], len(rr)) > (best[-1]["date"], len(best))):
            best = rr
    rows = best
    dates = [r["date"] for r in rows]
    i = dates.index(date)
    return dates[i - 1] if i > 0 else ""


def _git_step(d: str) -> None:
    """**成片出完之后：把仓库推上 git，再把上一个交易日的 episode 从本地删掉。**

    顺序不能反——**先推、后删**。反过来的话，如果那天还没进过 git，
    本地一删就再也找不回来了。
    任何一步失败都只告警：片子已经出完了，git 不该把今天搅黄。
    """
    import shutil

    repo = RICE
    if not (repo / ".git").exists():
        subprocess.run(["git", "init", "-q"], cwd=str(repo))
        subprocess.run(["git", "branch", "-M", "main"], cwd=str(repo))

    def _g(*args):
        return subprocess.run(["git", *args], cwd=str(repo), capture_output=True,
                              text=True, encoding="utf-8", errors="replace")

    # 1) 先把今天推上去
    _g("add", "-A")
    _rc = _g("commit", "-q", "-m", f"daily {d}")
    if _rc.returncode == 0:
        print(f"\n▸ git\n   commit: daily {d}")
    else:
        print(f"\n▸ git\n   没有可提交的改动（或 commit 失败）")
    _ps = _g("push", "-q")
    _pushed = _ps.returncode == 0
    if not _pushed:
        print(f"   ⚠ push 没成功，**先不删本地 episode**："
              f"{( (_ps.stderr or '') + (_ps.stdout or '')).strip()[:120]}")

    # 2) 推成功了，才清上一个交易日的 episode
    ep_root = VIDEO / "episodes"
    days = sorted(p.name for p in ep_root.iterdir()
                  if p.is_dir() and p.name[:2] == "20")
    prev = [x for x in days if x < d]
    if _pushed and prev:
        victim = ep_root / prev[-1]
        try:
            shutil.rmtree(victim)
            print(f"   已清理上一个交易日：{prev[-1]}")
        except Exception as e:
            print(f"   ⚠ 清理 {prev[-1]} 失败：{e}")
        _g("add", "-A")
        _g("commit", "-q", "-m", f"cleanup {prev[-1]}")
        _g("push", "-q")
    elif not prev:
        print("   没有更早的 episode 要清理")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", default="today",
                    help="交易日，如 2026-11-03；默认 today（定时任务用）")
    ap.add_argument("--skip-if-closed", action="store_true",
                    help="先查最近交易日，今天不是交易日就安静退出（给定时任务用）")
    ap.add_argument("--no-llm", action="store_true", help="复用已有 decisions")
    ap.add_argument("--news", action="store_true",
                    help="跑新闻抓取与准入（默认不跑：新闻没有画面承接）")
    ap.add_argument("--force-history", action="store_true",
                    help="允许对历史日期重跑（会改写账本与计划）")
    ap.add_argument("--no-render", action="store_true", help="只到质检")
    ap.add_argument("--temp", type=float, default=1.05)
    ap.add_argument("--title", default="",
                    help="直接指定标题，跳过弹窗（脚本化重跑用）")
    a = ap.parse_args()

    d = a.date if a.date and a.date != "today" else datetime.now().strftime("%Y-%m-%d")

    if a.skip_if_closed:
        lt = latest_trade_day()
        if lt is None:
            raise SystemExit("✗ 拿不到最新交易日（网络或数据源问题），不猜、不跑")
        if lt != d:
            print(f"\n▸ 交易日阀门\n   最近交易日 {lt}，今天 {d} —— 非交易日，跳过")
            return 0
        print(f"\n▸ 交易日阀门\n   最近交易日 {lt}，开跑")

    # 集号：ep0 开篇片就是「第 0 集」，登记在 _labels.json 的 day0 键上；
    # 之后每期取已有 Day 号的最大值 +1（不能再按 len(labels) 算——day0 会占位，
    # 而 2026-11-03 那期是试跑、不占号）。
    lab_path = VIDEO / "episodes" / "_labels.json"
    labels = json.loads(lab_path.read_text(encoding="utf-8")) if lab_path.exists() else {}
    if d not in labels:
        nums = [int(m.group(1)) for v in labels.values()
                if (m := re.match(r"Day\s+(\d+)", str(v)))]
        labels[d] = f"Day {max(nums) + 1 if nums else 0}"
        lab_path.parent.mkdir(parents=True, exist_ok=True)
        lab_path.write_text(json.dumps(labels, ensure_ascii=False, indent=2),
                            encoding="utf-8", newline="\n")
    label = labels[d]
    print(f"\n▸ 集号\n   {label}")

    decisions = VIDEO / "data" / f"decisions_{d}.json"
    facts = VIDEO / "data" / f"facts_{d}.json"

    # 1 · 当日 1 分钟（回放撮合用；5 分钟图放到回放之后再画，好标成交点）
    m1_cmd = [sys.executable, str(TOOLS / "make_kline_minute.py"),
              "--date", d, "--freq", "1",
              "--out", f"kc50_m1_{d.replace('-', '')}.png"]
    run("取数 · 1 分钟", m1_cmd, quiet=True)

    # 1b · **收盘数据闸**：定时任务 15:10 跑，早于数据源的收盘汇总。
    # 少了 15:00 那根，图会缺最后一根、收盘价也是错的——而所有检查都会是绿的。
    # 所以这里硬等（每次先删缓存再重取，绝不能读到半截的旧缓存）。
    # 2026-11-06 之前定时任务是 15:35，这个闸不存在也没事；提前 25 分钟就必须有。
    for _try in range(12):
        _ok, _why = _m1_ready(d)
        if _ok:
            print(f"\n▸ 收盘数据闸\n   齐了：{_why}")
            break
        print(f"\n▸ 收盘数据闸\n   {_why} —— 等 60 秒重取（第 {_try + 1}/12 次）")
        (VIDEO / "data" / f"588000_m1_{d}.json").unlink(missing_ok=True)
        time.sleep(60)
        run("取数 · 1 分钟（重试）", m1_cmd, quiet=True)
    else:
        raise SystemExit(f"✗ 等不到 {d} 的收盘分钟数据（末根必须 15:00），"
                         "不跑——静默出片比报错坏得多")

    # 1c · 日K缓存里没有当天就用 1 分钟合成（日线接口当晚常不更新）
    run("补齐当日日K", [sys.executable, str(TOOLS / "ensure_daily.py"), "--date", d])

    # 2 · 开场记账
    run("账本 · 开盘", [sys.executable, str(TRADE / "ledger.py"), "newday", "--date", d])

    # 2b · 回放今天的成交（这才是"今天动了没"的来源）
    #
    # 2026-11-16 起统一：**没有"日线模式"**，同一个 decide() 盘前调一次、盘中每 5 分钟调一次。
    # 所以不再有"上一个交易日算死的一批单"——单子由策略当天自己挂、自己撤。
    # 副作用：「昨天定的单」那一段（ops_recall）随之取消，段数 6 → 5。
    prev = prev_trading_day(d)
    # 无条件绑定：下面画图那一步在**历史期**还要用它。原来它只在 legacy 分支里赋值，
    # 一旦当天分钟数据缺失，走不到那个分支，画图时就会 NameError。
    prev_plan = TRADE / "plans" / f"{prev}.json"
    m1 = VIDEO / "data" / f"588000_m1_{d}.json"
    if m1.exists():
        done = False
        fp = TRADE / "fills.jsonl"
        if fp.exists():
            done = any(json.loads(x).get("date") == d
                       for x in fp.read_text(encoding="utf-8").splitlines() if x.strip())
        if done:
            print(f"\n▸ 回放今日成交\n   跳过（{d} 已有成交记录，避免重复记账）")
        elif d >= INTRADAY_FROM:
            run("日内回放（盘前 + 盘中每 5 分钟重算）",
                [sys.executable, str(RICE / "strategy" / "intraday_live.py"),
                 "--date", d, "--bars", str(m1)])
        else:
            # 历史期：那时候的策略是"收盘算死一批单、次日撮合"，用 replay.py 才能还原
            if prev_plan.exists():
                run("回放昨日挂单", [sys.executable, "replay.py", "--date", d,
                                "--plan", f"plans/{prev}.json",
                                "--bars", str(m1)], cwd=TRADE)
            else:
                print(f"\n▸ 回放昨日挂单\n   跳过（{prev} 没有计划）")
    else:
        print(f"\n▸ 回放今日成交\n   跳过（当日分钟数据缺失）")

    # 2f · 主人当天真实成交（期权账本）
    # 换机器时不用改代码：设 DSH_OPTIONS_DB 指过去，没设就用老路径
    # 期权账本 2026-12 重构后搬进了 option_quant_platform —— 两个候选都找。
    # 12-18 只改了 master_from_ledger.py，忘了这里还有一份拷贝，
    # 于是从那天起 run_daily 一直"账本不存在 → 跳过"，主人段就空了。
    mf_src = Path(os.environ.get("DSH_OPTIONS_DB") or "")
    if not mf_src.exists():
        for _c in (Path(r"D:\deepseek_workspace\invest\option_quant_platform\期权账本\data\positions.db"),
                   Path(r"D:\deepseek_workspace\invest\期权账本\data\positions.db")):
            if _c.exists():
                mf_src = _c
                break
    if mf_src.exists():
        run("取主人成交", [sys.executable, str(TOOLS / "master_from_ledger.py"), "--date", d])
    else:
        print("\n▸ 取主人成交\n   跳过（账本不存在）")

    # 2c · 画当日 5 分钟图，把她的成交钉在挂单价上
    fills_for_chart = []
    fp2 = TRADE / "fills.jsonl"
    if fp2.exists():
        for line in fp2.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            r = json.loads(line)
            if r.get("date") == d:
                fills_for_chart.append({"time": r["time"], "side": r["side"],
                                        "price": r.get("fill_price", r["order_price"]), "lots": r["lots"]})
    chart = [sys.executable, str(TOOLS / "make_kline_minute.py"),
             "--date", d, "--freq", "5",
             "--out", f"kc50_m5_{d.replace('-', '')}.png"]
    # 5 分钟缓存必须每天重取：`fetch()` 是"缓存存在就直接用"，而定时任务 15:10 跑，
    # 那时数据源可能还没汇总完——半截数据会被固化成图，而且所有检查都是绿的。
    # 1 分钟那边有 `收盘数据闸` 兜着，5 分钟没有，所以这里直接删。
    (VIDEO / "data" / f"588000_m5_{d}.json").unlink(missing_ok=True)
    # 挂单线、成本线、成交点**全部画进图里**。
    # 分成"页面叠一层"来画，就要两套坐标各算一遍，任何一处 padding / 缩放 / 偏移
    # 没对上，线就飘——2026-11-05 之前就是这么错位的。画在同一张画布上，位置只有一份定义。
    # --layers 再从中切出 _bg（未成交态）/_bg2（已成交态）/_bars（只有K线）/_lines（只有线）。
    orders_chart = []
    if d >= INTRADAY_FROM:
        # **统一接口：画当天挂出去的每一张单，不只是成交的那些。**
        # （2026-11-17 改）只画成交的话，"她挂过 1.282 又撤了"在画面上完全消失，
        # 而那正是这一拍要讲的事。挂单线要能一条条对上"挂在哪、几手、后来怎么了"。
        _ol = json.loads((TRADE / "orders_today.json").read_text(encoding="utf-8")) \
            if (TRADE / "orders_today.json").exists() else {}
        if str(_ol.get("date") or "") == d:
            for _o in (_ol.get("orders") or []):
                orders_chart.append({
                    "price": _o.get("price"),          # 挂价（市价单为 None）
                    "lots": _o.get("lots"), "side": _o.get("side"),
                    "fill": _o.get("fill_price"),
                    "fill_time": _o.get("closed_at") if _o.get("fill_price") is not None else None,
                    "at": _o.get("at"), "closed_at": _o.get("closed_at"),
                    "outcome": _o.get("outcome"),
                })
        else:                                    # 兜底：没有订单日志就退回成交点
            for _f in fills_for_chart:
                orders_chart.append({"price": _f["price"], "lots": _f["lots"],
                                     "side": _f["side"], "fill": _f["price"],
                                     "fill_time": _f["time"]})
    elif prev_plan.exists():
        try:
            _po = (json.loads(prev_plan.read_text(encoding="utf-8")).get("plan") or {}).get("orders") or []
        except Exception:
            _po = []
        # 成交一一配对（同一份逻辑见 trade/matching.py）
        sys.path.insert(0, str(TRADE))
        from matching import pair_orders
        for _o, _f in pair_orders(_po, fills_for_chart):
            orders_chart.append({"price": _o.get("price"), "lots": _o.get("lots"),
                                 "side": _o.get("side"),
                                 "fill": (_f["price"] if _f else None),
                                 # 成交时刻要跟着传：5 分钟图第 1 根覆盖 09:30–09:35，
                                 # 只拿那根的时间当标签，开盘成交会被写成 09:35。
                                 "fill_time": (_f["time"] if _f else None)})
    ord_path = VIDEO / "data" / f"orders_chart_{d}.json"
    ord_path.write_text(json.dumps(orders_chart, ensure_ascii=False, indent=2),
                        encoding="utf-8", newline="\n")
    _d8 = d.replace("-", "")
    (VIDEO / "assets" / "prop" / f"daily_20_plan_{_d8}.png").unlink(missing_ok=True)   # 旧计划图不能留
    chart += ["--orders", str(ord_path), "--state", "filled", "--layers", "--no-fill-tags",
              "--frames", "48", "--pad-r", "340"]
    chart += ["--emit-coords", str(VIDEO / "data" / f"kline_coords_{d}.json")]
    # 主人成交一起传进去：三角也是"图的一部分"，每一级出一张整图（_m1.._mN），
    # 页面按她念到的时刻逐层叠上去——三角跟 K 线在同一个坐标系里，不可能错位。
    mf = VIDEO / "data" / f"master_fills_{d}.json"
    if mf.exists():
        chart += ["--master-fills", str(mf),
                  "--emit-marks", str(VIDEO / "data" / f"master_marks_{d}.json")]
    run("画当日分K（标成交）", chart)

    # 2d2 · 近 20 日带量日 K（讲盘面那一拍；成本线一起烧进去）
    try:
        acc0 = json.loads((TRADE / "account.json").read_text(encoding="utf-8"))
        cost0 = float(acc0.get("avg_cost") or 0)
    except Exception:
        cost0 = 0.0
    run("画近 20 日 K", [sys.executable, str(TOOLS / "make_daily_chart.py"),
                    "--date", d, "--days", "20",
                    "--cost", f"{cost0:.3f}" if cost0 else "0"])
    # 封面底图：只要 K 线+量柱，不写任何字——带字的图当底会透到标题下面
    run("画封面底图", [sys.executable, str(TOOLS / "make_daily_chart.py"),
                   "--date", d, "--days", "20", "--bare",
                   "--out", str(VIDEO / "assets" / "prop" / f"daily_bg_{d.replace('-', '')}.png")],
        quiet=True)

    # 2e · 取新闻 → 准入筛选 → 写标题
    # --no-llm 表示复用她之前的话，那 facts 也必须复用——否则新闻换了、台词还是旧的，画面和嘴就对不上
    reuse_facts = a.no_llm and facts.exists()
    if reuse_facts:
        print("\n▸ 取新闻 / 组装 facts\n   跳过（--no-llm：沿用她说话时的那份事实）")
    elif not a.news:
        # 2026-11-05 定：**新闻整段砍掉**。
        # 那是全片唯一"说了却没有画面承接"的内容——两只票的事，画面上只有科创 50 的日 K。
        # 台词长不要紧，长在没有对应画面上才要命。
        print("\n▸ 取新闻\n   跳过（默认不跑；要跑加 --news）")
        (VIDEO / "data" / "facts_news.json").write_text(
            json.dumps({"selected": [], "window": {}, "skipped": True}, ensure_ascii=False),
            encoding="utf-8", newline="\n")
    else:
        run("取新闻（新浪 7x24，24 小时窗口）", [sys.executable, str(TOOLS / "fetch_news.py"),
                                        "--hours", "24", "--until", f"{d}T15:30:00"])
        run("新闻准入（实体召回 → LLM 精筛）", [sys.executable, str(TOOLS / "filter_news.py"),
                                    "--in", str(VIDEO / "data" / "news_raw.json"),
                                    "--out", str(VIDEO / "data" / "facts_news.json")])

    # 3 · 收盘记账：不 mark 的话 last_price / nav 还停在昨天，
    #    她读到的账就是错的（2026-11-04 她当场在台词里点破了这个矛盾）
    close = day_close(d)
    if close is None:
        # 日线没补齐时用 5 分钟 K 的最后一根兜底；再取不到就是硬失败——
        # 静默跳过会让 facts 拿到昨天的 nav，开场净值卡和当天涨跌全错，片子照出。
        _m1 = VIDEO / "data" / f"588000_m1_{d}.json"
        try:
            _bars = json.loads(_m1.read_text(encoding="utf-8"))
            close = float(_bars[-1]["close"])
            print(f"\n▸ 账本 · 收盘\n   日线缺失，用 5 分钟 K 最后一口价 {close:.3f} 兜底")
        except Exception:
            raise SystemExit(f"✗ 拿不到 {d} 的收盘价（日线与分钟 K 都没有），账本不记就出片会全错")
    run("账本 · 收盘", [sys.executable, str(TRADE / "ledger.py"),
                    "mark", "--close", f"{close:.3f}"])
    # 记完立刻自证：净值必须等于 现金 + 持仓×收盘价，对不上就是账本坏了
    _acc = json.loads((TRADE / "account.json").read_text(encoding="utf-8"))
    _want = round(float(_acc["cash"]) + int(_acc["lots"]) * 100 * close, 2)
    if abs(float(_acc["nav"]) - _want) > 0.05:
        raise SystemExit(f"✗ 账本自证失败：nav {_acc['nav']} ≠ {_want}"
                         f"（现金 {_acc['cash']} + {_acc['lots']} 手 × {close}）")

    # 3b · 刷新她的记忆（回放结果与收盘价都要先进账本，她才能读到）
    run("账本 · 刷新记忆", [sys.executable, str(TRADE / "journal.py")])

    # 3c · 记录当日净值 + 画累计盈亏曲线（片尾那张图的数据源）
    acc_now = json.loads((TRADE / "account.json").read_text(encoding="utf-8"))
    if acc_now.get("nav"):
        record_nav(TRADE / "nav_history.jsonl", d, float(acc_now["nav"]))
    run("画累计盈亏曲线", [sys.executable, str(TOOLS / "make_nav_chart.py"),
                        "--out", str(VIDEO / "assets" / "prop" / f"nav_curve_{_d8}.png")])

    # 4 · 当日事实
    if not reuse_facts:
        run("组装 facts", [sys.executable, str(TOOLS / "make_facts.py"), "--date", d])

    # 4z · 历史期保护：run_daily 会 mark 账本、写 decisions、重锁计划，
    # 对过去的日子跑一遍就等于把那天改写一遍（11-04 的 decisions 就被 11-05 的重跑冲掉过）。
    # 重出历史期请用 use_episode.py / redress.py——它们不碰账本。
    _today = datetime.now().strftime("%Y-%m-%d")
    if d < _today and not a.force_history:
        raise SystemExit(
            f"✗ {d} 是历史日期，run_daily 会改写账本/计划/决定。\n"
            f"  重出历史期请用：python use_episode.py --episode {d}（或 video/tools/redress.py）\n"
            f"  确认要覆盖历史数据，加 --force-history。")

    # 5 · 她出挂单与台词（唯一的 LLM 环节）
    # 结构性护栏：段数或字数不合规就整段重跑。提示词里的软约束她偶尔会破，
    # 而段数错了 make_script 会直接错位——所以这里不能只靠她自觉。
    # 5a · 先让程序定单。
    # 挂什么单**不由模型决定**——模型只解释。程序跑挂了就退回"今天不下单"，
    # 绝不把模型的单子当成计划（那是它随口说的，不是可复现的规则）。
    #
    # **2026-11-17 起这一步不再为"明天"出单**：统一接口之后，明天开盘前程序会拿着
    # 新数据从零再算一遍，今天算死的一批单明天一定被推翻。所以 `INTRADAY_FROM` 之后
    # 这里只留一个"收盘时它会怎么想"的快照（`program_orders_<date>.json`），不进片子、
    # 也不锁进计划。历史期行为不变。
    PROGRAM_ORDERS_FROM = "2026-11-06"
    prog_orders = VIDEO / "data" / f"program_orders_{d}.json"
    prog_ok = False
    if d < PROGRAM_ORDERS_FROM:
        print(f"\n▸ 程序定单\n   跳过（{d} 早于 {PROGRAM_ORDERS_FROM}，那天的计划按原样保留）")
        prog_orders.write_text("[]", encoding="utf-8")
    else:
      try:
        run("程序定单", [sys.executable, str(RICE / "strategy" / "run_once.py"),
                     "--date", d, "--out", str(prog_orders)])
        prog_ok = True
      except SystemExit:
        print("   ⚠ 策略没跑起来，今天不挂单（模型不会替它下单）")
        prog_orders.write_text("[]", encoding="utf-8")

    # 5b · 程序单进事实：make_script 的"不动日"章要看它。
    # 无条件写——`--no-llm` 重出时也要有，否则那一章会消失。
    fobj = json.loads(facts.read_text(encoding="utf-8"))
    fobj["program_orders"] = json.loads(prog_orders.read_text(encoding="utf-8"))
    facts.write_text(json.dumps(fobj, ensure_ascii=False, indent=2),
                     encoding="utf-8", newline="\n")

    # 5c · 账本表 + 她的事实：**必须排在 whale 之前**。
    # 她要照抄账里的 `next_session_orders`（程序刚定的单），也要读今天的成交和净值——
    # 这三样都在 `ledger_view.json` 里。2026-11-06 之前这两步排在 whale 之后，
    # 于是她手上永远是**前一天的账**：讲"今天动了没"的时候，读的是昨天的成交。
    run("账本表", [sys.executable, str(TRADE / "ledger_view.py")], quiet=True)
    run("给她的事实", [sys.executable, str(TOOLS / "facts_for_her.py"), "--date", d],
        quiet=True)

    # 5d · 她出台词。**机械规则交给 verify_decisions，不靠她自查**：
    # 段数、moods 枚举、价位手数逐字、tape 数字白名单——这些单看都合理，
    # 合起来就是让她一边做算术一边演角色，必漏（11-05 那期五条破了四条）。
    # 不过就带着"哪几处不对"重跑一次；仍不过就停，宁可断更也不出对不上的片。
    if a.no_llm and decisions.exists():
        print(f"\n▸ 她出挂单与台词\n   跳过（复用 {decisions.name}）")
    else:
        hint = ""
        # **给她的话**（2026-12-21 加）：`video/data/whale_hint_<date>.txt` 存在时，
        # 第一次就把这段交给 whale.py，之后这条分支交给 verify 的回灌接管。
        # 读一次就删——话只说一遍，免得每天重复。
        _hf = VIDEO / "data" / f"whale_hint_{d}.txt"
        if _hf.exists():
            try:
                hint = _hf.read_text(encoding="utf-8").strip()
                _hf.unlink()
                print(f"\n▸ 给她的话\n   {hint[:60]}…")
            except OSError:
                pass
        # **回灌次数放到 4 次**（2026-11-18）：两次常常不够——她第一稿会带价格、
        # 用行话、或者某段超一两个字，第二稿改掉这个又冒出那个。每次回灌都会带上
        # 上一次的具体错项，多给两轮基本都能收敛；真收敛不了才停。
        for attempt in (1, 2, 3, 4, 5, 6):
            cmd = [sys.executable, str(RICE / "whale.py"),
                   "--role", str(RICE / "docs" / "PROMPT_SCRIPT.md"),
                   "--memory", str(TRADE / "ledger_view.json"),
                   "--program", str(RICE / "strategy" / "current.py"),
                   "--facts", str(VIDEO / "data" / f"facts_her_{d}.json"),
                   "--out", str(decisions),
                   "--temp", str(a.temp)]
            if hint:
                cmd += ["--hint", hint]
            run("她出挂单与台词", cmd)
            d0 = json.loads(decisions.read_text(encoding="utf-8"))

            # 她要一张没有的立绘：当场停下，今天不出片。
            # 宁可断一天，也不让她拿错的脸去演对的情绪。
            _need = d0.get("need_art") or {}
            if isinstance(_need, dict) and _need.get("name"):
                req = RICE / "art" / "requests"
                req.mkdir(parents=True, exist_ok=True)
                (req / f"{d}.json").write_text(
                    json.dumps(_need, ensure_ascii=False, indent=2),
                    encoding="utf-8", newline="\n")
                print("\n▸ 她要求一张新立绘，今天停在这里")
                print(f"   名字：{_need.get('name')}")
                print(f"   描述：{_need.get('desc')}")
                print(f"   用在哪：{_need.get('use_for')}")
                print(f"   请求已存：{req / f'{d}.json'}")
                raise SystemExit(0)

            vr = _verify(d)
            if vr.get("ok"):
                print("\n▸ 交稿复核\n   通过")
                break
            fails = vr.get("fails") or []
            print(f"\n▸ 交稿复核\n   {len(fails)} 项不符：")
            for f in fails:
                print(f"     {f.get('code')}  {f.get('msg')}")
            if attempt < 6:
                # **每一稿没过都要回灌**（2026-11-20 修）。
                # 原来这里写的是 `if attempt == 1`，于是第 2 稿一失败就直接放弃，
                # 循环里 3、4 两轮从来没跑过——日志却印"四稿都没过"，是假的。
                hint = vr.get("hint") or ""
                print(f"   → 带复核意见重跑（第 {attempt} 稿没过，还有 {6 - attempt} 次）")
            else:
                raise SystemExit(
                    "她六稿都没过复核，今天停在这里。\n"
                    "  常见修法：段序被调换了 / 漏报某张单的价位手数 / moods 自创了词。\n"
                    "  改提示词里对应的那一条，别在剧本上手补——补出来的和她写的对不上。")

    # 她（或 --no-llm 复用的旧文件）交出来的那份 JSON。
    # 必须在下面 5e 之前读出来。
    dec = json.loads(decisions.read_text(encoding="utf-8"))

    # 5e · 单子以程序为准。模型写的 orders 一律作废。
    # **策略没跑起来时也要清空**：否则会拿模型随口写的单去锁定、去拍进片子，
    # 而日志上写着"今天不挂单"——两边相反，还不会报错。
    #
    # 2026-11-17 起这套「定单 → 锁计划」的链路只对**历史期**还有意义：
    # 新学期没有"今天为明天定单"这回事（明天从零再算），所以那两个段/表都不存在了。
    # 这里仍然跑一遍，只为给历史期重放留原样，并把收盘快照落盘备查。
    if isinstance(dec, dict):
        _po = json.loads(prog_orders.read_text(encoding="utf-8")) if prog_ok else []
        dec["orders"] = [{"side": o["side"], "price": o.get("price"), "lots": o["lots"],
                          "note": o.get("note", "")} for o in _po]
        decisions.write_text(json.dumps(dec, ensure_ascii=False, indent=2),
                             encoding="utf-8", newline="\n")

    if d < INTRADAY_FROM:
        # 6 · 锁定计划（历史期：明日单是静态的，要锁进 plans/<date>.json 供次日撮合）
        plan_in = TRADE / "plans" / "_incoming.json"
        plan_in.write_text(json.dumps({"date": d,
                                       "approach": dec.get("approach", ""),
                                       "orders": dec.get("orders", [])},
                                      ensure_ascii=False, indent=2), encoding="utf-8", newline="\n")
        run("锁定计划", [sys.executable, str(TRADE / "ledger.py"), "lock-plan",
                     "--date", d, "--file", str(plan_in)])
        plan_in.unlink(missing_ok=True)
    else:
        print(f"\n▸ 锁定计划\n   跳过（{d} 起单子当天挂当天撤，没有'明天要锁的单'）")

    # 6b · 日 K 的第二张图：同一张图再叠上明日三档挂单。
    # 她要挂了单才知道明天挂什么，所以这一步必须排在她出完台词之后。
    # 两张图除那三根虚线外逐像素相同——页面在后面几秒交叉过去，画面不切。
    # **2026-11-17 起没有「明天挂什么」那一拍，这张图也就不画了。**
    try:
        _po2 = dec.get("orders") or []
        if _po2 and d < INTRADAY_FROM:
            pj = VIDEO / "data" / f"plan_orders_{d}.json"
            pj.write_text(json.dumps([{"price": o.get("price"), "side": o.get("side"),
                                       "lots": o.get("lots")} for o in _po2],
                                     ensure_ascii=False, indent=2),
                          encoding="utf-8", newline="\n")
            run("画日K·明日挂单", [sys.executable, str(TOOLS / "make_daily_chart.py"),
                              "--date", d, "--days", "20",
                              "--cost", f"{cost0:.3f}" if cost0 else "0",
                              "--orders", str(pj),
                              "--out", str(VIDEO / "assets" / "prop" / f"daily_20_plan_{_d8}.png")])
    except SystemExit:
        raise
    except Exception as e:
        print(f"\n▸ 画日K·明日挂单\n   跳过（{type(e).__name__}）")

    # 6c · 标题：台词已定稿，这里由人给（不进角色层，也不是她能起的）。
    # 位置有讲究——放在台词定稿之后、装配台本之前：台词不会再变，人也能先读一遍再起名。
    # 弹窗带倒计时：定时任务 15:10 无人值守，没人应答就自动用日期兜底，绝不挂住整条链。
    title = a.title.strip()
    if title:
        print(f"\n▸ 标题\n   {title}（命令行指定，不弹窗）")
    elif (TOOLS / "ask_title.py").exists():
        # **标题界面里可以「打回重写」**（2026-12-08）。
        # 那个窗口会把盘面/PA 那一段高亮出来——起标题的人先判断它站不站得住，
        # 站不住就回一句理由，台词就地重生成，再弹一次。
        # 机械判卷判不好也判不全（试过：缩量、更高的高点，两头都判错过），
        # 所以判断权交给人，这个按钮就是那个口子。
        for _round in range(1, 5):
            _r = subprocess.run([sys.executable, str(TOOLS / "ask_title.py"), "--date", d],
                                capture_output=True, text=True,
                                encoding="utf-8", errors="replace")
            _out = (_r.stdout or "").strip()
            if _out.startswith("__REWRITE__"):
                # 协议：__REWRITE__\t<要重写的下标,逗号分隔>\t<理由>
                _pp = _out.split("\t")
                _idx = [int(x) for x in (_pp[1] if len(_pp) > 1 else "").split(",")
                        if x.strip().isdigit()]
                _why = _pp[2].strip() if len(_pp) > 2 else ""
                _old = json.loads(decisions.read_text(encoding="utf-8"))
                _ol = list(_old.get("lines") or [])
                _om = list(_old.get("moods") or [])
                if not _idx:
                    print("\n▸ 打回\n   一段都没勾，当作不改")
                    continue
                _keep = [i + 1 for i in range(len(_ol)) if i not in _idx]
                print(f"\n▸ 打回重写（第 {_round} 次）\n"
                      f"   重写：第 {'、'.join(str(i + 1) for i in _idx)} 段"
                      f"｜保留：{'、'.join(map(str, _keep)) if _keep else '无'}"
                      f"\n   理由：{_why or '（没写）'}")
                _hint = ("只重写第 " + "、".join(str(i + 1) for i in _idx) + " 段；"
                         + ("第 " + "、".join(map(str, _keep)) + " 段**一字不改地照抄回来**；"
                            if _keep else "")
                         + "段数和顺序都不许变。被打回的理由："
                         + (_why or "那几段的分析不准确、或有编造、或罗列了原始数据。"
                                    "换个说法，把数字的基准口径说清楚，不要念代码变量名"))
                _rc = [sys.executable, str(RICE / "whale.py"),
                       "--role", str(RICE / "docs" / "PROMPT_SCRIPT.md"),
                       "--memory", str(TRADE / "ledger_view.json"),
                       "--program", str(RICE / "strategy" / "current.py"),
                       "--facts", str(VIDEO / "data" / f"facts_her_{d}.json"),
                       "--out", str(decisions), "--temp", str(a.temp),
                       "--hint", _hint]
                run("她出挂单与台词", _rc)
                _new = json.loads(decisions.read_text(encoding="utf-8"))
                _nl = list(_new.get("lines") or [])
                _nm = list(_new.get("moods") or [])
                if len(_nl) != len(_ol):
                    print(f"   ⚠ 重写后段数变了（{len(_ol)} → {len(_nl)}），"
                          f"不敢拼，保留上一版")
                    decisions.write_text(
                        json.dumps(_old, ensure_ascii=False, indent=2) + "\n",
                        encoding="utf-8", newline="\n")
                    continue
                # **没勾的段原样保留**——重写只替换勾上的那几段
                _sl = [_ol[i] if i not in _idx else _nl[i] for i in range(len(_ol))]
                _sm = [_om[i] if (i not in _idx and i < len(_om)) else
                       (_nm[i] if i < len(_nm) else "平静") for i in range(len(_ol))]
                _new["lines"], _new["moods"] = _sl, _sm
                decisions.write_text(json.dumps(_new, ensure_ascii=False, indent=2) + "\n",
                                     encoding="utf-8", newline="\n")
                _v2 = _verify(d)
                if not _v2.get("ok"):
                    for _f in (_v2.get("fails") or []):
                        print(f"     {_f.get('code')}  {_f.get('msg')}")
                    print("   ⚠ 拼出来的这版没过复核，回退到上一版")
                    decisions.write_text(
                        json.dumps(_old, ensure_ascii=False, indent=2) + "\n",
                        encoding="utf-8", newline="\n")
                else:
                    print("   重写+拼接通过复核")
                continue
            title = _out
            if title:
                print(f"\n▸ 标题\n   {title}")
            else:
                # 没人给就用日期当标题：文件名统一成「股怪日记 - Day N - 某某」，
                # 不退化成 daily-<date>.mp4——那样投稿时要手工改名，迟早忘。
                try:
                    title = f"{int(d[5:7])} 月 {int(d[8:10])} 日"
                except Exception:
                    title = d
                print(f"\n▸ 标题\n   没给，用日期兜底：{title}")
            break
        else:
            title = f"{int(d[5:7])} 月 {int(d[8:10])} 日" if len(d) >= 10 else d
            print(f"\n▸ 标题\n   打回 4 次仍未定，用日期兜底：{title}")

    # 7 · 装配台本
    #
    # 额外段（可选）：目前只有 `sys_report`——她交代自己的交易系统。
    #
    # **这一段不走 LLM。** 台词和表情都是人工写死在 `docs/SYSTEM_INTRO_TEXT.json` 里的：
    # 它要压在一个时间预算内（≤30 秒），而且必须和画面（三段来历 + 伪代码）严丝合缝。
    # 让模型写，长度和事实都会漂——2026-11-17 实测它写了 624 字 / 133 秒。
    # **今天是不是某个新版策略的生效日？** 是才讲系统（2026-11-17 定）。
    # 判据只看 `strategy/changelog.md` 里最后一处 `生效日：YYYY-MM-DD`——
    # 只有那天观众才知道"她的系统变了"，其余日子讲系统是重复。
    _ver_today = _version_effective_today(d)
    _extra = RICE / "docs" / "SYSTEM_INTRO_TEXT.json"
    # **台词和伪代码必须属于生效的这一版**（2026-11-18 补）。
    # 它们原来是"一份写死的通稿"，版本一改就悄悄过时——
    # 11-18 那天伪代码还写着"把还挂着的单全部撤掉"，而那正是当天改掉的行为。
    # 所以两边都打上 `for_version`，和今天生效的版本对不上就**当场停**，不出错片。
    if _ver_today:
        try:
            _jt = json.loads(_extra.read_text(encoding="utf-8"))
        except Exception as e:
            raise SystemExit(f"系统自述文件读不了：{e}")
        _want = _latest_version_date()
        _got = str(_jt.get("for_version") or "")
        if _got != _want:
            # **不再停机**（2026-12-11）：系统改动已经改成"当天、日线分析之后"讲，
            # 内容来自她当天的 `sys_report`，`SYSTEM_INTRO_TEXT.json` 不再进片子。
            # 这道闸原本是为了防"通稿悄悄过时"，现在只是提示。
            print(f"   ⚠ SYSTEM_INTRO_TEXT for_version={_got or '（没标）'}，"
                  f"今天生效 {_want}（新流程不用它，仅提示）")
        _ps = RICE / "docs" / "SYSTEM_PSEUDOCODE.txt"
        if _ps.exists():
            _pt = _ps.read_text(encoding="utf-8")
            if f"for_version: {_want}" not in _pt:
                # 卡片已改成"改动前后对比"（来自 strategy/diffs），不再整页贴伪代码。
                print(f"   ⚠ 伪代码 for_version 不是 {_want}（卡片改用 diff，仅提示）")
    _ms_cmd = [sys.executable, str(TOOLS / "make_script.py"),
               "--decisions", str(decisions), "--facts", str(facts), "--date", d,
               "--label", label, "--title", title]
    # **系统改动放到今天、日线分析之后**（2026-12-09 定，12-10 上线）。
    # 她当天把系统改了，就在当天讲完——留到第二天片头播，跟当天发生的事是断开的。
    # 触发＝她交了 `strategy` 且有 `sys_report`，**并且预检通过**（只跑两套回测，不改东西）。
    # 预检不过就不播：片子里说"我改了"而实际被退回，比不播更糟。
    # 真正 adopt 仍留在成片之后（14b），不然今天的单和程序就对不上了。
    _dec_early: dict = {}
    try:
        _dec_early = json.loads(decisions.read_text(encoding="utf-8"))
    except Exception:
        pass
    _sr = [str(x).strip() for x in (_dec_early.get("sys_report") or []) if str(x).strip()]
    _strat_src = _dec_early.get("strategy")
    _strat_ok, _strat_err = False, ""
    if _sr and isinstance(_strat_src, str) and _strat_src.strip():
        try:
            sys.path.insert(0, str(RICE / "strategy"))
            import edit as _E                      # noqa: PLC0415
            _strat_ok, _strat_err, _ = _E.verify(_strat_src)
        except Exception as _e:
            _strat_ok, _strat_err = False, f"{type(_e).__name__}: {_e}"

    if _strat_ok:
        _ex_json = VIDEO / "data" / f"sys_report_{d}.json"
        _ex_json.write_text(
            json.dumps({"section": "sys_report", "lines": _sr,
                        "moods": _dec_early.get("sys_report_moods") or []},
                       ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8", newline="\n")
        # **卡片只放"这一条逻辑改动前后"**（2026-12-10）。
        # 原来整页贴伪代码，观众得自己在几十行里找哪里变了。
        # 现在从 `strategy/diffs/` 里取今天那次改动的那一段，写成"改前 / 改后"。
        _pseudo = RICE / "docs" / "SYSTEM_PSEUDOCODE.txt"
        _dcard = VIDEO / "data" / f"sys_diff_{d}.txt"
        _built = False
        try:
            _ds = sorted((RICE / "strategy" / "diffs").glob("*.json"))
            if _ds:
                _df = json.loads(_ds[-1].read_text(encoding="utf-8"))
                _lines = [x for x in (_df.get("diff") or [])
                          if x[:1] in "+-" and not x.startswith(("+++", "---"))]
                _old = [x[1:].strip() for x in _lines if x.startswith("-")]
                _new = [x[1:].strip() for x in _lines if x.startswith("+")]
                if _old or _new:
                    _dcard.write_text(
                        "改前\n"
                        + "\n".join("    " + x for x in _old)
                        + "\n\n改后\n"
                        + "\n".join("    " + x for x in _new) + "\n",
                        encoding="utf-8", newline="\n")
                    _built = True
        except Exception as _e:
            print(f"   ⚠ 改动对比读不出来（{type(_e).__name__}），退回伪代码卡片")
        _cc = [sys.executable, str(TOOLS / "make_code_card.py"),
               "--title", "系统更新日志",
               "--out", str(VIDEO / "assets" / "prop" / "system_card.png")]
        if _built:
            _cc += ["--pseudo", str(_dcard)]
        elif _pseudo.exists():
            _cc += ["--pseudo", str(_pseudo)]
        else:
            _cc += ["--src", str(RICE / "strategy" / "current.py")]
            print("   ⚠ 没有 SYSTEM_PSEUDOCODE.txt，退回源码")
        run("画系统代码卡", _cc, quiet=True)
        _ms_cmd += ["--extra", str(_ex_json), "--extra-pos", "after_ops"]
        print(f"\n▸ 附加段\n   她今天改了系统（{len(_sr)} 段）→ 放在日线分析之后")
    elif _sr:
        print(f"\n▸ 附加段\n   预检没过（{_strat_err}）→ 今天不播系统改动")
    else:
        print("\n▸ 附加段\n   跳过（今天没改系统）")
    run("装配台本", _ms_cmd)

    # 8 · 配音
    run("配音", [sys.executable, str(TOOLS / "tts.py")], cwd=VIDEO)

    # 9 · 时间轴
    run("时间轴", [sys.executable, str(TOOLS / "timing.py")], cwd=VIDEO)

    # 10 · 编译
    run("编译页面", [sys.executable, str(TOOLS / "build_episode.py"),
                 str(VIDEO / "script.json"), str(VIDEO / "index.html")], cwd=VIDEO)

    # 11 · 质检
    run("结构质检", [sys.executable, str(TOOLS / "check_episode.py"), "--root", str(VIDEO)])
    run("渲染契约", ["node", str(LAUNCHER), "check", "--json"], cwd=VIDEO, quiet=True)

    if a.no_render:
        print("\n（--no-render，到此为止）")
        return

    # 12 · 渲染
    import time as _time
    _t0 = _time.time() - 2          # 渲染开始时刻（容 2 秒文件系统误差）
    run("渲染", ["node", str(LAUNCHER), "render"], cwd=VIDEO, quiet=True)
    # 一期一个目录：成片直接进 episodes/<date>/，renders/ 只当渲染器的临时输出区
    _cands = [p for p in (VIDEO / "renders").glob("*.mp4") if p.stat().st_mtime >= _t0]
    if not _cands:
        raise SystemExit("渲染结束但 renders/ 里没有本次新产出的 mp4"
                         "（残留的旧文件不算——这正是跨期串片的路）")
    _cands.sort(key=lambda p: p.stat().st_mtime)
    ep_dir = VIDEO / "episodes" / d
    ep_dir.mkdir(parents=True, exist_ok=True)
    final = ep_dir / f"daily-{d}.mp4"
    final.unlink(missing_ok=True)
    _cands[-1].replace(final)

    # 12b · 生成投稿封面；**正片不再拼封面**——第一帧就是开场净值卡，
    # 拼接那 1.2 秒静帧等于把全片唯一不动的一段放在最前面。
    sc = json.loads((VIDEO / "script.json").read_text(encoding="utf-8"))
    title = (sc.get("title") or "").strip()
    label = (sc.get("episode_label") or "").strip()
    if title:
        cover = VIDEO / "assets" / "cover" / f"cover_{label.lower().replace(' ', '')}.png"
        run("生成封面", [sys.executable, str(TOOLS / "make_cover.py"),
                    "--title", title or f"{int(d[5:7])} 月 {int(d[8:10])} 日",
                    "--label", label, "--out", str(cover),
                    "--bg", f"daily_bg_{d.replace('-', '')}.png"], quiet=True)
        # 没有标题就按日期命名：标题由人后期给，流程不等它
        # 文件名：Windows 只禁**半角** `? * : " < > |`，全角的「？：」是合法字符。
        # 所以半角一律转全角（保留标点语义），路径分隔符直接删。描述（meta.json）留原文。
        _safe = (title or "").translate(str.maketrans({
            "?": "？", "*": "＊", ":": "：", '"': "＂", "<": "＜", ">": "＞", "|": "｜",
            "/": "", "\\": "", "\r": "", "\n": "", "\t": " ",
        })).strip()
        stem = (f"股怪日记 - {label} - {_safe}" if _safe
                else f"股怪日记 - {label or 'Day'} - {d}")
        named = ep_dir / f"{stem}.mp4"
        if final != named:
            named.unlink(missing_ok=True)
            final.replace(named)
            final = named

    # 12c · 铺 BGM（有 bgm 文件才做）。混音放在渲染之后：音量、淡入淡出、循环都能单独调，
    # 不用动台本和页面。normalize=0，否则 amix 会把两路各压一半，人声突然变小。
    # **每天随机挑一首 + 从中间随机截一段**（2026-11-18 定）。
    # 每期都用同一首、都从第一秒开始，观众听两天就腻；随机让听感每天不同。
    _bgm_dir = VIDEO / "assets" / "bgm"
    _pool = (sorted([q for q in _bgm_dir.glob("*")
                     if q.suffix.lower() in (".mp3", ".m4a", ".wav", ".ogg", ".flac")])
             if _bgm_dir.exists() else [])
    if _pool:
        import random as _rnd
        _pick = _rnd.choice(_pool)
        run("铺 BGM", [sys.executable, str(TOOLS / "add_bgm.py"),
                   "--video", str(final), "--bgm", str(_pick),
                   "--vol", "0.12", "--random-start"], quiet=True)
        mixed = final.with_name(final.stem + "_bgm.mp4")
        if mixed.exists():
            final.unlink(missing_ok=True)
            mixed.rename(final)
        print(f"   曲子：{_pick.name}（{len(_pool)} 首里抽的）")
    else:
        print(f"\n▸ 铺 BGM\n   跳过（{_bgm_dir} 里没有音频文件）")

    # 12d · 成片自检：音轨是硬门槛（Day 0 出过两次哑片，都是事后才发现）
    info = probe_media(final)
    vol = mean_volume(final) if info["has_audio"] else None
    print(f"\n▸ 成片自检\n   {info['duration']}s｜音轨 {'有' if info['has_audio'] else '无'}"
          f"｜平均音量 {f'{vol:.1f} dB' if vol is not None else '—'}")
    if not info["has_audio"]:
        raise SystemExit(f"✗ 成片没有音轨：{final.name}")
    if vol is not None and vol < -40:
        raise SystemExit(f"✗ 平均音量 {vol:.1f} dB 低于 -40 dB：{final.name}")

    # 13 · 归档：成片已经在这个目录里了，再补齐台本/页面/数据
    ep = ep_dir
    for src, dst in ((VIDEO / "index.html", "index.html"),
                     (VIDEO / "script.json", "script.json"),
                     (decisions, "decisions.json"),
                     (facts, "facts.json"),
                     (VIDEO / "data" / "facts_news.json", "facts_news.json")):
        (ep / dst).write_bytes(src.read_bytes())

    sc = json.loads((VIDEO / "script.json").read_text(encoding="utf-8"))
    fnews_p = VIDEO / "data" / "facts_news.json"
    fnews = json.loads(fnews_p.read_text(encoding="utf-8")) if fnews_p.exists() else {}
    meta = {
        "date": d, "label": label, "title": sc.get("title") or "",
        "beats": len(sc["beats"]),
        "chars": sum(len(b["text"]) for b in sc["beats"]),
        "script_seconds": sc["total"], "video_seconds": info["duration"],
        "mean_volume_db": vol, "temp": a.temp,
        "news": {"raw": fnews.get("raw_count"), "recall": fnews.get("recall_count"),
                 "selected": len(fnews.get("selected") or []),
                 "prompt_sha": fnews.get("prompt_sha")},
        "rendered_at": datetime.now().strftime("%Y-%m-%dT%H:%M:%S"),
    }
    (ep / "meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2),
                                  encoding="utf-8", newline="\n")

    # 14 · 收尾：封面补进这一期目录（成片和台本已经在了）
    try:
        run("收尾", [sys.executable, str(TOOLS / "finalize.py"), "--date", d], quiet=True)
    except SystemExit as e:
        print(f"\n▸ 收尾\n   ✗ {e}（成片与台本已在 {ep}，封面可手工拷）")

    # 14b · 她可能自己改了交易系统（2026-11-30 定：她有这个权力）。
    # **必须放在成片出完之后**：今天的回放、账、图、台词全部是按旧版发生的，
    # 新版只从下一个交易日生效——所以这里采用它，不会回溯影响今天。
    _dec_auth = json.loads(decisions.read_text(encoding="utf-8"))
    _new_src = _dec_auth.get("strategy")
    if isinstance(_new_src, str) and _new_src.strip():
        print("\n▸ 她自己改了交易系统")
        try:
            sys.path.insert(0, str(RICE / "strategy"))
            import edit as EDIT                      # noqa: PLC0415
            _ok, _err, _res = EDIT.verify(_new_src)
        except Exception as _e:                      # 她交的代码连语法都过不了
            _ok, _err, _res = False, f"{type(_e).__name__}: {_e}", {}
        # **已经是这一版就跳过**（2026-12-08）：同一天重渲时，decisions 里还带着
        # 她今天交的那份 `strategy`，不加这道闸就会第二次 adopt ——
        # changelog 多一条、versions 多两份、系统自述被再写一遍。
        try:
            _cur_src = (RICE / "strategy" / "current.py").read_text(encoding="utf-8").strip()
        except Exception:
            _cur_src = ""
        _already = bool(_cur_src and _new_src.strip() == _cur_src)
        if _already:
            print("   （这一版已经是当前版本，跳过重复采纳）")
        if _already:
            pass
        elif _ok:
            print("   两套回测都通过：")
            for _k in ("daily", "intraday"):
                _v = (_res or {}).get(_k)
                if _v:
                    print(f"     {_k}: {_v}")
            # **她写的那段"节目里要这么说"**：既作明天的台词，也进 changelog。
            # 来源是她的输出，不是人工写死的通稿——所以版本一改，台词自动跟上，
            # 不会再出现"文件里的文案过期 → 硬失败"那种卡壳。
            _note = _dec_auth.get("sys_report")
            if isinstance(_note, str):
                _note_lines = [x.strip() for x in _note.split("\n") if x.strip()]
            elif isinstance(_note, list):
                _note_lines = [str(x).strip() for x in _note if str(x).strip()]
            else:
                _note_lines = []
            _eff = EDIT._next_trading_day(datetime.now().strftime("%Y-%m-%d"))
            if _note_lines:
                _mf = _dec_auth.get("sys_report_moods") or []
                _moods = [str(x) for x in _mf if str(x) in MOODS] if _mf else []
                if len(_moods) != len(_note_lines):
                    _moods = [("平静", "专注", "倔强")[i % 3] for i in range(len(_note_lines))]
                _intro = RICE / "docs" / "SYSTEM_INTRO_TEXT.json"
                _intro.write_text(json.dumps({
                    "for_version": _eff,
                    "_note": "她自己在 " + d + " 收盘后写的，随这一版一起生效。",
                    "section": "sys_report",
                    "title": "我的交易系统",
                    "sub": "她刚刚改过的地方",
                    "lines": _note_lines,
                    "moods": _moods,
                }, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
                print(f"   明天的系统自述已写成她的原话（{len(_note_lines)} 段，生效 {_eff}）")
            else:
                print("   ⚠ 她没写 sys_report —— 明天的系统自述还是旧文案，"
                      "版本对不上会停在出版前")
            EDIT.adopt(_new_src, note="\n".join(_note_lines))
            print("   已采用 → strategy/current.py（下一个交易日生效）")
            # **伪代码由她自己写**（2026-12-21）。原来那份是维护方照源码翻译的，
            # 一排排 if/return，没有可读性。她交 `pseudo` 就用它覆盖
            # `docs/SYSTEM_PSEUDOCODE.txt`（带上生效日），没有就留着旧的。
            _pseudo_new = str(_dec_auth.get("pseudo") or "").strip()
            if _pseudo_new:
                try:
                    _pf = RICE / "docs" / "SYSTEM_PSEUDOCODE.txt"
                    _pf.write_text(f"# for_version: {_eff}\n" + _pseudo_new + "\n",
                                   encoding="utf-8", newline="\n")
                    print(f"   伪代码已换成她自己写的（{len(_pseudo_new)} 字）")
                except Exception as _e:
                    print(f"   ⚠ 伪代码没写进去：{_e}")
        elif not _already:
            print(f"   ✗ 校验没过，**不采用**，继续跑旧版：{_err}")

    print(f"\n✓ 完成：{final.name}")
    print(f"  归档：{ep}")
    _git_step(d)


if __name__ == "__main__":
    sys.exit(main() or 0)
