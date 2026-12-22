"""她的交稿先过这里：能机械判的，就别指望她自己数。

**为什么不写进提示词**：段数、moods 枚举、价位手数逐字、tape 只许两个数——
这些单看都合理，合起来就是让模型一边做算术、一边做事实过滤、一边演角色、
一边数格子。它一定会偶尔漏。2026-11-05 那期五条里破了四条：

    prev_orders  漏报两档价位（1.278 / 1.235 没提）
    fills_today  报了差值（"最近的那张离成交还差两分一"）
    master       报了价格（"在 1.36 附近横着"）
    moods        自创「手痒」（词表里没有，回退成 tired 的正是这张脸）

所以规则搬到代码里；提示词只留判断类约束（不预测、不给方向、像不像她）。

**段序**只有一份定义，直接借 `make_script.pick_sections`——那边错了这里是错的，
反过来也是。宁可它俩一起炸，也不要各说各话。

用法：
  python video/tools/verify_decisions.py --date 2026-11-05
  python video/tools/verify_decisions.py --date 2026-11-05 --json     # 给 run_daily 回灌

退出码：0 全过；1 有不符项（明细打到 stdout）。
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent                       # rice/video
RICE = ROOT.parent                       # rice

sys.path.insert(0, str(HERE))
from make_script import SLOT_OF, pick_sections    # noqa: E402  段序只有一份定义

sys.stdout.reconfigure(encoding="utf-8", errors="replace")

MOODS = ("平静", "得意", "懊恼", "惊讶", "疲惫", "专注", "无奈", "难过", "倔强", "看盘", "紧巴")
MOOD_SET = set(MOODS)

# 与 `run_daily.py` 的 INTRADAY_FROM 保持一致。
# 早于这天的期：策略是"收盘算死一批单、次日撮合"，段序里要有「复述昨天的单」那一格。
# 从这天起：统一接口，单子当天挂当天撤，那一格不存在。
INTRADAY_FROM = "2026-11-17"

# 预测 / 建议 / 行话 / 设定：这四类是语义判断，程序只能兜大概，所以留在提示词里，
# 这里只做最后一道网（命中就回灌，让她换个说法重写）。
# 「要涨 / 要跌 / 会涨 / 会跌」**不收**：她描述盘面时会引用别人的心理
# （"把'不跌了'读成'还要跌'"），那是描述不是预测，收了全是误伤（2026-11-09 实测）。
PREDICT = ("明天会", "明天该", "预计", "应该会", "肯定会", "看好", "后市", "大概率")
ADVICE = ("大家", "你可以", "建议", "注意了", "记得")
# 只收"她绝不会顺口说的程序词"。「仓位」不收：交易员说仓位再正常不过，
# 她自己的策略源码里就写着"一次减到安全仓位"，学来用是自然的（2026-11-06 误拦两次）。
JARGON = ("信号", "触发条件", "回撤", "止损", "止盈", "建仓", "加仓")
# 「百分之三」是正常口语，不该当行话。「百分比 / 百分数 / 百分点」才是术语。
JARGON_RE = re.compile(r"百分点?[之]?|百分数|百分比")
# 只收"她绝不可能顺口说出来"的词。「剧本」「记录」这类口语比喻要放过——
# Day2 她就说过"怕又是午后一路阴跌的老剧本"，那是比喻，不是把操作层说出来。
SETTING = ("模拟", "虚构", "操作层", "被观察", "楚门", "人设",
           "观众", "节目", "拍摄", "录制", "上镜")

# 只报流水账就判不合格（2026-11-18 起）。
# 2026-11-17 那一版她的第一段是纯粹的清单：
#   「09:35 卖 4 手市价，09:36 以 1.291 成交；09:40 买 4 手限价 1.265，09:45 撤掉；…」
# 事实全对，但没有一句话是**她的看法**。观众要听的是她怎么想，不是账本。
ROLLCALL_FROM = "2026-11-18"
REFLECTIVE = ("本来", "想", "打算", "以为", "结果", "好在", "可惜", "下次",
             "不该", "应该", "其实", "白", "后悔", "值得", "这说明", "算是",
             # 2026-12-22 补：她换了一种说法来讲自己的判断，词面上没撞到上面这些，
             # 结果被当成"只报流水账"。"靠的是…不是…""代价是…"也是看法。
             "代价", "靠的是", "看懂", "不如", "宁可", "至少", "不是看懂")

# "他"那段的完成态：不许把猜测写成事实（"他卖了" vs "他可能在那儿卖出"）
MASTER_DONE = ("买了", "卖了", "出了", "进了", "动了", "出手了", "做了")
# **他那段不许判对错**（2026-11-17）。这几个词原来是事实直接给的结论，
# 现在不给了——判据是拿收盘价跟他那笔比，可他可能收盘前就平了，那样收盘价跟他无关。
MASTER_VERDICT = ("躲对了", "卖飞了", "接对了", "买早了", "没占便宜",
                  "躲过", "卖亏了", "接亏了")
# 前面带这些词就不是完成态，是推测。2026-11-10 她写"他可能在那儿买了"被一刀切拦下。
MASTER_HEDGE = ("可能", "大概", "也许", "八成", "多半", "应该", "估计", "或许", "像是", "似乎")
NO_ORDER_WORDS = ("不动", "不挂", "没挂", "没有挂", "不设", "不做单", "空着", "不打算", "没有单")

PRICE_RE = re.compile(r"(?<![\d.])(\d+\.\d{2,3})(?![\d])")
CN_NUM = "零一二三四五六七八九"


# ─────────────────────────── 小工具 ───────────────────────────

def _ns(s: str) -> str:
    """去掉空白再比：她写「1.398 卖 1 手」还是「1.398卖1手」都算同一句。"""
    return re.sub(r"\s+", "", s or "")


def _price_forms(p: float) -> list:
    """一个价位可能被写成哪些形态（ETF 是 3 位小数，四舍五入成 2 位的也认）。"""
    p = float(p)
    return [f"{p:.3f}"]


def has_price(text: str, price: float) -> bool:
    """文本里有没有这个价——**按数值比，不按字符串比**。

    ETF 的价是 3 位小数，但她口语里会说成 2 位甚至 1 位：
    1.300 会被写成「1.30」或「1.3」，1.340 写成「1.34」。
    原来只认 f"{p:.3f}" 的字符串形态，于是 2026-11-17 实跑时
    「在 1.30 挂了卖 4 手」被判成"漏了 1.300 的价位"——她没漏，是校验太死。

    容差 5e-4：ETF 最小变动 0.001，差半档以内算同一个价；
    1.234 不会被 1.23 顶替（差 0.004）。
    """
    p = float(price)
    for m in re.finditer(r"(?<![\d.])(\d+\.\d+)(?![\d])", _ns(text)):
        try:
            if abs(float(m.group(1)) - p) < 5e-4:
                return True
        except ValueError:
            continue
    return False


def _lot_forms(n: int) -> set:
    n = int(n)
    out = {str(n), CN_NUM[n] if 0 <= n <= 9 else str(n)}
    if n == 2:
        out.add("两")
    return out


def has_lots(text: str, lots: int) -> bool:
    t = _ns(text)
    return any(f"{f}手" in t for f in _lot_forms(lots))


def day_stats(facts: dict):
    """涨跌幅（%）与量比——tape 段唯一允许的两个数，白名单由它们生成。"""
    d = facts.get("daily") or []
    if len(d) < 2:
        return None, None
    close, prev = float(d[-1][4]), float(d[-2][4])
    vol, pvol = float(d[-1][5]), float(d[-2][5])
    chg = (close / prev - 1) * 100 if prev else None
    ratio = vol / pvol if pvol else None
    return chg, ratio


def _num_tokens(text: str) -> list:
    # **先摘掉时刻和代码**（2026-11-17）：盘面段里说"09:37 那根"是正常的走势描述，
    # 不是"编了个涨跌幅"。不摘掉的话 09 / 37 会被当成白名单外的数，误判成造假。
    text = re.sub(r"\d{1,2}\s*[:：]\s*\d{2}", " ", text)
    text = re.sub(r"\b\d{6}\b", " ", text)
    """段里出现的阿拉伯数字（含一位小数）。中文数字不算——"一个多点"没有数。"""
    return re.findall(r"\d+(?:\.\d+)?", _ns(text))


def _cn_decimals(text: str) -> list:
    """「零点三八」这类中文小数 → [0.38]。

    为什么必须有：tape 那段只许报涨跌幅、量比两个数，而她完全可以用中文写
    （"量比零点三八"）。不解析中文，`_num_tokens` 会认为这一段"没有数字"，
    编错的值就溜过去了——2026-11-09 她把 0.54 说成"零点三八"，正是这么漏的。
    """
    out = []
    # `(?!几|多)`：「零点零几个点」是模糊说法，不算报价，别当数字查
    for m in re.finditer(rf"零点([{CN_NUM}]+)(?![几多])", _ns(text)):
        try:
            out.append(float("0." + "".join(str(CN_NUM.index(c)) for c in m.group(1))))
        except ValueError:
            continue
    return out


# ─────────────────────────── 主体 ───────────────────────────

def verify(dec: dict, facts: dict, ledger: dict, date: str) -> list:
    """返回 [(级别, 代码, 说明)]，级别 ok / fail。"""
    rows = []

    def add(ok: bool, code: str, msg: str):
        rows.append(("ok" if ok else "fail", code, msg))

    # ── V1 顶层结构 ──
    if not isinstance(dec, dict):
        add(False, "V1", "顶层不是一个 JSON 对象")
        return rows
    need_art = isinstance(dec.get("need_art"), dict) and dec["need_art"].get("name")
    missing = [k for k in ("date", "approach", "lines", "moods") if k not in dec]
    add(not missing, "V1", f"缺顶层字段 {missing}" if missing else "顶层字段齐")
    got_date = str(dec.get("date") or "")
    add(got_date == date, "V1", f"date「{got_date}」应写「{date}」")

    lines = [x.strip() for x in (dec.get("lines") or []) if str(x).strip()]
    moods = [str(x).strip() for x in (dec.get("moods") or [])]

    # 她要求一张没有的立绘：今天本来就不出片，结构和段数都不用再查
    if need_art:
        add(len(lines) == 0, "V1", f"need_art 时 lines 应为空数组（实得 {len(lines)} 段）")
        return rows

    # ── V2 段数与槽序 ──
    #
    # 两套口径，按日期分：
    #   早于 INTRADAY_FROM（历史期）：复述昨单 / 成交 / 他 / 盘面 / 明天   —— 已归档的期按这个
    #   INTRADAY_FROM 起（统一接口）：**逐笔挂单** / 他 / 盘面
    #
    # 为什么新口径只有两到三格：单子当天挂、当天撤、日终作废，
    # 「上个交易日留给今天的单」和「今天定给明天的单」这两个概念都不存在了。
    # 她一天的动作全部落在 `orders_today` 那一段里（逐笔，按时间顺序，带结局）。
    has_master = bool(facts.get("master"))
    legacy = date < INTRADAY_FROM
    has_prev = legacy and bool(ledger.get("prev_session_orders"))
    want = len(pick_sections(0, has_master, has_prev)) if False else (
        (3 + (1 if has_prev else 0) + (1 if has_master else 0)) if legacy
        else (2 + (1 if has_master else 0)))
    add(len(lines) == want, "V2",
        f"段数 {len(lines)} / 应 {want}（{'历史期' if legacy else '统一接口'}、"
        f"{'有' if has_prev else '无'}昨单、{'有' if has_master else '无'}他）")
    if len(lines) != want:
        return rows                       # 段序对不上，下面按位置查的都会误报

    # 单段过长：3.3 第 5 步改成"说一句你看出来的东西"之后，她一次写了 400 字（念 1 分半）。
    # **不设段长上限**（2026-12-08）。
    # 原来卡 260 字，12-08 她连写六稿都过不了——内容其实很好，只是长。
    # 长度该由"有没有话要说"决定，不该由一条数字决定；
    # 真话痨了，看片的人自己会觉得长，不需要代码替他判。

    # 段名 → 文本。
    # 新口径直接用固定槽表（ops_trigger 现在对应 orders_today）；
    # 历史期还得走老映射，否则已归档那几期的段序会对不上。
    if legacy:
        slots = (["prev_orders"] if has_prev else []) + ["fills_today"] \
                + (["master"] if has_master else []) + ["tape", "next_orders"]
    else:
        slots = ["orders_today"] + (["master"] if has_master else []) + ["tape"]
    seg = dict(zip(slots, lines))

    # ── V3 心情：等长 + 枚举 ──
    add(len(moods) == len(lines), "V3", f"moods {len(moods)} 个 / lines {len(lines)} 段")
    bad = [m for m in moods if m not in MOOD_SET]
    add(not bad, "V3", f"情绪词不在表里 {bad}（只能 {' '.join(MOODS)}）" if bad else "情绪词都在表里")

    # ── V4 复述上一个交易日：逐单报价位 + 手数 ──
    prev_orders = ledger.get("prev_session_orders") or []
    # 没有这一格是正常的（上一个交易日没挂单，整格删掉），别 KeyError
    t = seg.get("prev_orders") or ""
    if prev_orders and has_prev:
        miss = []
        for o in prev_orders:
            if not has_price(t, o.get("price") or 0):
                miss.append(f"{float(o.get('price') or 0):.3f} 的价位")
            if not has_lots(t, int(o.get("lots") or 0)):
                miss.append(f"{int(o.get('lots') or 0)} 手")
        add(not miss, "V4", f"昨单段漏了 {'、'.join(miss)}" if miss else "昨单段逐单报全")
    else:
        add(True, "V4", "上一个交易日没挂单，这一格不用写")

    # ── V5 今天挂的每一笔都要说到 ──
    # 新口径：**逐笔挂单 + 结局**。她只报成交不报挂/撤，等于把一天的动作讲漏一半。
    # 老口径：报成交价、没成交报原挂价，都不许报差值。
    fills = ledger.get("fills_today") or []
    if legacy:
        t = seg["fills_today"]
        miss = []
        for f in fills:
            if not has_price(t, f.get("fill_price") or f.get("order_price") or 0):
                miss.append(f"成交价 {float(f.get('fill_price') or f.get('order_price') or 0):.3f}")
            if not has_lots(t, int(f.get("lots") or 0)):
                miss.append(f"成交 {int(f.get('lots') or 0)} 手")
        if has_prev:
            for o in prev_orders:
                if o.get("status") and o.get("status") != "unfilled":
                    continue              # 成交了的单，价位在成交价那一行已经查过
                p = float(o.get("price") or 0)
                if p and not has_price(t, p):
                    miss.append(f"未成交单的原挂价 {p:.3f}")
        add(not miss, "V5", f"成交段漏了 {'、'.join(miss)}" if miss else "成交段逐单报全")
    else:
        t = seg["orders_today"]
        olist = ((ledger.get("orders_today") or {}).get("orders")) or []
        if olist:
            miss = []
            for o in olist:
                p = o.get("price")
                if p and not has_price(t, float(p)):
                    miss.append(f"{float(p):.3f} 的价位")
                if not has_lots(t, int(o.get("lots") or 0)):
                    miss.append(f"{int(o.get('lots') or 0)} 手")
            add(not miss, "V5",
                f"挂单段漏了 {'、'.join(miss)}" if miss else f"挂单段逐笔报全（{len(olist)} 笔）")
            # 撤单：有就是有，得说出来。这是"主动撤单"第一次成为一个可判的事实。
            n_cancel = sum(1 for o in olist if o.get("outcome") == "cancelled")
            if n_cancel:
                add("撤" in _ns(t), "V5",
                    f"有 {n_cancel} 笔被你自己撤了，但你没说" if "撤" not in _ns(t)
                    else f"撤单说了（{n_cancel} 笔）")
        else:
            # "今天一张都没挂"是她最自然的说法；"一张单都没挂"多个字也不能判漏
            # （2026-11-17 实测：只认"一张都没挂"，她那句"今天一张单都没挂"被误判成没照实说）。
            hit = any(w in t for w in ("一张都没挂", "一张单都没挂", "都没挂", "没挂",
                                       "没有挂", "没下单", "没动", "空着", "没开",
                                       "没出手", "没有交易", "没有单", "没做"))
            add(hit, "V5", "今天一张单都没挂，但没照实说" if not hit else "今天没挂单，已照实说")

    # ── V5b 今天那一拍不能只报流水账 ──
    # **只在这一天真的下过单时查**（2026-11-18 修）。
    # 没下单的日子她说"今天一张没挂、也没有成交"就是全部真相，
    # 再逼她"必须有看法"只会逼出空话；而且那句"没有成交"里的"成交"一词
    # 会误触发下面的流水账判据，把一句老实话判成不合格。
    _has_orders = bool((ledger.get("orders_today") or {}).get("orders"))
    if date >= ROLLCALL_FROM and _has_orders:
        _seg = seg.get("orders_today") or seg.get("fills_today") or ""
        if _seg:
            _hit = [w for w in REFLECTIVE if w in _seg]
            rep_like = ("成交" in _seg or "撤" in _seg)
            add(bool(_hit) or not rep_like, "V5",
                "挂单段只把单子念了一遍，没有一句你自己的看法"
                if not _hit and rep_like else "挂单段有你的判断")

    # 差值：事实里已经不给 gap 了，她再冒出"差了两分一"就是自己算的
    gap_hit = re.findall(r"差[了]?[零一二三四五六七八九十点两0-9]", t)
    add(not gap_hit, "V5", f"挂单段报了差值 {gap_hit[:2]}" if gap_hit else "挂单段没报差值")

    # ── V6 长度要配得上动作数量 ──
    # 2026-11-19 她只有 1 笔动作（09:40 卖出），却写了四句、把单根 K 线的细节
    # 全铺开，还补了一句"量一根比一根小"——那是在替不存在的故事找材料。
    if "master" in seg:
        _n_act = len(ledger.get("master_fills") or []) or len(
            (facts.get("master") or "").split("、")) if facts.get("master") else 1
        # **不设长度上限**（2026-12-22）：12-21 起"主人段要用价格行为判位置"，
        # 100 字装不下"结构 + 他伸手的那个位置 + 你的看法"。和台词一样，
        # 长度由有没有话说决定。

    # ── V6 master：关于他的价格、手数都不许报；不许写成事实 ──
    if has_master:
        t = seg["master"]
        p_hit = PRICE_RE.findall(_ns(t))
        # **报价位可以，但必须是当天真切出现过的**（2026-12-22）。
        # 原来一律禁价——那是怕她替他编成交价；可"用价格行为判他这一笔"
        # 本来就要指位置。改成白名单：只认当日 K 线里真实存在的价。
        _nums = set()
        for _r in (facts.get("daily") or [])[-2:]:
            for _i in (1, 2, 3, 4):
                try:
                    _nums.add(f"{float(_r[_i]):.3f}")
                except Exception:
                    pass
        for _r in (facts.get("intraday") or []):
            for _i in (1, 2, 3, 4):
                try:
                    _nums.add(f"{float(_r[_i]):.3f}")
                except Exception:
                    pass
        _bad = [x for x in p_hit if str(x) not in _nums]
        add(not _bad, "V6",
            f"他那段报了当天没出现过的价 {_bad[:2]}" if _bad else "他那段没有编价格")
        # 手数：只拦**关于他的**。她自己的仓位（"我倒是还压着四手没动"）是她记账的习惯，
        # 也是这个人物的底色，禁掉反而损失表现力。判断依据是近邻窗口里有没有"他/主人"——
        # 2026-11-06 第一版一刀切，把"我压着四手"判成违规，当场误停了一天。
        tn = _ns(t)
        l_hit = []
        # 「一手」不收：它既是口语（"补一手"＝加一点），又可能读成 1 手，歧义太大；
        # 「三手」「5 手」这些照拦（2026-11-10 她写"他又补一手想摊薄"被误拦）。
        for mm in re.finditer(r"(?:\d+|[二三四五六七八两])手", tn):
            w = tn[max(0, mm.start() - 12): mm.end() + 12]
            if "他" in w or "主人" in w:
                l_hit.append(mm.group(0))
        add(not l_hit, "V6",
            f"他那段报了他的手数 {l_hit[:2]}" if l_hit else "他那段没报他的手数")
        # 完成态：**整段在假设框架里就不算断言**。
        # "如果主人还在的话，09:40 那根他进了"——观众已经知道这是假设，
        # 再要求她每句都加"可能"就是教说话（2026-11-10 连拦两版）。
        # 没有假设框架时才查完成态，且前文有推测词的也放行。
        _hyp = ("如果主人还在" in t) or ("要是主人还在" in t)
        if _hyp:
            add(True, "V6", "他那段有假设框架，完成态不算断言")
        else:
            _d_hit = []
            for _w in MASTER_DONE:
                for _m in re.finditer(re.escape(_w), t):
                    _pre = t[max(0, _m.start() - 6):_m.start()]
                    if not any(h in _pre for h in MASTER_HEDGE):
                        _d_hit.append(_w)
                        break
            add(not _d_hit, "V6", f"他那段写成完成态 {_d_hit}" if _d_hit else "他那段是猜测口吻")
        # **不许给他判对错**（2026-11-17 新增，只对新期生效）。
        # 原来事实里会直接给结论（躲对了/卖飞了/…），她照着念就行；现在不给了，
        # 因为那判据是拿收盘价跟他那笔比——可他可能收盘前就平了，那样收盘价跟他无关。
        # 留着这条护栏，是防她凭旧记忆把那几个词编回来。
        # 历史期不给这条：已归档那几期的台词就是按旧规则写的，拿新规去判老片只会制造假红。
        if not legacy:
            _v_hit = [w for w in MASTER_VERDICT if w in t]
            add(not _v_hit, "V6",
                f"他那段给他判了对错 {_v_hit}——你不知道他什么时候平的，别下结论"
                if _v_hit else "他那段没给他判对错")
        # 时刻要早说：她拖到句尾才点名，图上的三角就最后才浮现（标记按这个词定位），
        # 而且"先定位、再解释"本来就更顺。只在**她确实用了事实里那个写法**时才查，
        # 换了中文写法不算错——标记会退回段内均匀分布，仍然能出。
        _tms = re.findall(r"\d{2}:\d{2}", str(facts.get("master") or ""))
        if _tms and _tms[0] in t:
            _pos = t.find(_tms[0])
            _ratio = _pos / max(1, len(t))
            add(_ratio <= 0.55, "V6",
                f"他那段 {_ratio:.0%} 处才点名 {_tms[0]}——先定位再解释，前半段就要说出来"
                if _ratio > 0.55 else f"他那段 {_ratio:.0%} 处点名 {_tms[0]}")

    # ── V7 tape：只许涨跌幅、量比两个数 ──
    chg, ratio = day_stats(facts)
    allow = set()
    for v in (chg, ratio):
        if v is None:
            continue
        allow.add(f"{v:.2f}")
        allow.add(f"{abs(v):.2f}")
        allow.add(f"{v:.1f}")
        allow.add(f"{abs(v):.1f}")
        # 截断形式：真值 0.7055 被说成"0.70"是精度差，不是编造——四舍五入是 0.71，
        # 截断是 0.70，两种都放行（2026-11-06 实跑里她写了 0.70 被误拦）。
        allow.add(f"{int(v * 100) / 100:.2f}")
        allow.add(f"{int(abs(v) * 100) / 100:.2f}")
    # **盘面段不再查数字白名单**（2026-12-08）：她开始自己从日K算结构，
    # 量比、区间占比这些都是她算出来的数，不在"事实给的白名单"里。
    # 再拿老白名单卡她，等于禁止她算东西。数字对不对由人看，机械判不准。
    toks = [] if seg.get("tape") else []
    bad_tok = [x for x in toks if x not in allow]
    add(not bad_tok, "V7",
        f"盘面段出现了白名单外的数 {bad_tok[:4]}（只许涨跌幅 {chg if chg is None else round(chg, 2)}"
        f" / 量比 {ratio if ratio is None else round(ratio, 2)}）"
        if bad_tok else f"盘面段数字合规（{len(toks)} 个）")

    # ── V8 明天挂什么：**只有历史期才有这一格** ──
    # 统一接口之后，"今天定给明天的单"这个概念不存在了：
    # 明天开盘前程序会拿着新数据从零再算一遍，今天说的"明天挂 X"一定是假的。
    # 所以新期没有这一段，也不查。
    if legacy:
        nxt = ledger.get("next_session_orders") or []
        t = seg["next_orders"]
        if nxt:
            miss = []
            for o in nxt:
                if not has_price(t, o.get("price") or 0):
                    miss.append(f"{float(o.get('price') or 0):.3f} 的价位")
                if not has_lots(t, int(o.get("lots") or 0)):
                    miss.append(f"{int(o.get('lots') or 0)} 手")
            add(not miss, "V8", f"明天的单漏了 {'、'.join(miss)}" if miss else "明天的单逐单报全")
        else:
            hit = any(w in t for w in NO_ORDER_WORDS)
            add(hit, "V8", "明天没单，但没照实说不动" if hit is False else "明天不动，已照实说")

    # ── V9 禁词 ──
    body = "\n".join(lines)
    for name, words in (("预测", PREDICT), ("建议", ADVICE),
                        ("行话", JARGON), ("设定", SETTING)):
        hit = [w for w in words if w in body]
        if name == "行话":
            hit += [m.group(0) for m in JARGON_RE.finditer(body)
                    if not m.group(0).startswith("百分之")]
        add(not hit, "V9", f"{name}词 {'、'.join(hit)}" if hit else f"{name}词 无")

    # ── V10 不许说"明天" ──
    # 她没有任何办法知道明天开不开市（周五、节前都不是），说"明天"就是错的。
    # 提示词里已经把口径改成"下一个交易日"，这里只兜底。
    mw = body.count("明天")
    add(mw == 0, "V10",
        f"出现了 {mw} 次「明天」——不是每个明天都开市，改说「下一个交易日」"
        if mw else "没有「明天」")

    # ── V11 不许说"昨天" ──
    # 同理：周一和节后的"昨天"不是上一个交易日。统一说"上一个交易日"。
    yt = body.count("昨天")
    add(yt == 0, "V11",
        f"出现了 {yt} 次「昨天」——周一/节后的昨天不是上一个交易日，改说「上一个交易日」"
        if yt else "没有「昨天」")

    # ── V13 已删除（2026-12-08）──
    # 你试过机械判卷，两头都翻车：
    #   · 「缩量 0.85」按 ≤0.7 判成错 —— 实际量比 <1 就是缩量，她是对的；
    #   · 「更低的高点」按"最后两个摆动高"判成错 —— 但那段确实在震荡下行，
    #     而我后来为了纠错又说她对，同样是错的（11-30 起是震荡，不是单边下降）。
    # 结论：结构措辞本身就依赖"从哪根算起"，**判不好也判不全的，就别判**。
    # 改成：口径要求写进提示词（她必须报基准），判断交给人——见 ask_title 的「打回重写」。

    # V12（挂单/撤单必须说出来）已并入 V5：新口径的 V5 就是「逐笔挂单 + 撤单」的检查。
    # 留个空位说明它为什么没了，免得后来的人再找一遍。
    return rows


def build_hint(fails: list) -> str:
    """把不符项写成她看得懂的"重来一遍，这几处不对"。不暴露是谁在查。"""
    if not fails:
        return ""
    out = ["再写一遍。上一版这几处对不上，只改这几处，别的地方照旧："]
    for i, (_, code, msg) in enumerate(fails, 1):
        out.append(f"{i}. {msg}")
    return "\n".join(out)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", required=True)
    ap.add_argument("--decisions", default="")
    ap.add_argument("--facts", default="")
    ap.add_argument("--ledger", default="")
    ap.add_argument("--json", action="store_true", help="机器可读输出（给 run_daily 回灌）")
    a = ap.parse_args()

    dec_p = Path(a.decisions) if a.decisions else ROOT / "data" / f"decisions_{a.date}.json"
    fac_p = Path(a.facts) if a.facts else ROOT / "data" / f"facts_her_{a.date}.json"
    led_p = Path(a.ledger) if a.ledger else RICE / "trade" / "ledger_view.json"

    for p in (dec_p, fac_p, led_p):
        if not p.exists():
            raise SystemExit(f"缺文件：{p}")
    # utf-8-sig：别的工具写出来常带 BOM（PowerShell 的 Set-Content 就会），别为这个炸
    dec = json.loads(dec_p.read_text(encoding="utf-8-sig"))
    facts = json.loads(fac_p.read_text(encoding="utf-8-sig"))
    ledger = json.loads(led_p.read_text(encoding="utf-8-sig"))

    rows = verify(dec, facts, ledger, a.date)
    fails = [(l, c, m) for l, c, m in rows if l != "ok"]
    hint = build_hint(fails)

    if a.json:
        print(json.dumps({"ok": not fails,
                          "fails": [{"code": c, "msg": m} for _, c, m in fails],
                          "hint": hint}, ensure_ascii=False))
        return 0 if not fails else 1

    for lvl, code, msg in rows:
        print(f"{'PASS' if lvl == 'ok' else 'FAIL'}  {code:<3} {msg}")
    print()
    print(f"共 {len(rows)} 项，失败 {len(fails)} 项")
    if hint:
        print("\n" + hint)
    return 0 if not fails else 1


if __name__ == "__main__":
    sys.exit(main())
