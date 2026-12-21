"""新闻准入：机械召回（只认实体，不判相关性）→ LLM 精筛（判相关性、写关系）。

**为什么必须分两段**
24 小时约 3000 条 / 30 万字，超模型上下文 2~3 倍，全量塞不进去。
但"这跟我有什么关系"只能语义判断，所以规则**不做相关性判断**，只做四件机械的事：
时间窗 · 去重 · 聚合拆条 · 实体识别与无关品种排除。
被规则放进来但仍然无关的条目（"宝岛牌电动自行车召回"）正是留给 LLM 排掉的——
在规则里再写一张"相关性词表"，就是原来那版的老路。

**为什么不让它重写原文**
它只回候选编号，原文由 Python 按编号取回。它没法凭空造一条新闻出来。

**为什么不再给"多空方向"**
`direction` 是关键词表硬造的结论：既违反"只给原始数据"的接口纪律，
又会被拿去驱动立绘表情。她本来就能自己判断（"国外那条虚，跟我这四手没关系"）。

用法：
  python filter_news.py --in ../data/news_raw.json --out ../data/facts_news.json
  python filter_news.py --in ... --out ... --dry-run    # 只打印召回规模，不调模型
"""

import argparse
import hashlib
import json
import re
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]          # rice/video
RICE = ROOT.parent                                  # rice
sys.path.insert(0, str(RICE))

# Windows 控制台/管道默认 cp936，快讯里的 `・`、emoji 会直接把进程写崩。
sys.stdout.reconfigure(encoding="utf-8", errors="replace")
sys.stderr.reconfigure(encoding="utf-8", errors="replace")

from whale import call  # noqa: E402

CN = timezone(timedelta(hours=8))

# 科技实体：出现即召回，**不代表**跟她有关（那是 LLM 的活）
SECTOR = ("半导体", "芯片", "存储", "算力", "光模块", "人工智能", "AI", "数据中心",
          "PCB", "液冷", "先进封装", "HBM", "DDR", "服务器", "GPU", "晶圆",
          "国产替代", "光刻", "封测", "代工", "内存", "闪存", "科创", "ETF",
          "集成电路", "英伟达", "台积电", "三星", "SK海力士", "存储器", "机器人",
          "自动驾驶", "消费电子", "算力租赁", "电子元器件", "设备厂商")

# 宏观变量：分母端与风险偏好。只在焦点/宏观/央行/国际类里算，避免被个股稿淹没
MACRO = ("央行", "降准", "降息", "LPR", "美债", "美联储", "关税", "出口管制",
         "汇率", "人民币", "财政部", "证监会", "国务院", "发改委", "工信部",
         "美股", "纳指", "纳斯达克", "标普", "道指", "特朗普", "白宫", "欧盟")
MACRO_TAGS = {"焦点", "宏观", "央行", "国际"}

# 明确无关的品种与题材：这些不可能是她这只 ETF 的事，直接不进候选
JUNK = ("黄金", "原油", "燃料油", "聚丙烯", "天然气", "农产品", "生猪", "白糖",
        "三胎", "乡村振兴", "文化传媒", "光伏", "锂电", "白酒", "地产", "北交所",
        "巴西雷亚尔", "煤炭", "低硫", "体育", "娱乐", "电影", "医药", "医保",
        "疫苗", "房地产", "钢铁", "水泥", "旅游", "彩票", "福利", "明星", "综艺")

SPLIT_RE = re.compile(r"(?:\n|\s)(?:\d{1,2}[、.．]|[①②③④⑤⑥⑦⑧⑨⑩])")

PROMPT = """你在给一个只做科创 50（代码 588000）的交易者筛消息。她手上是这只 ETF，
而 ETF 的涨跌由 50 只成分股决定——所以**成分股公司的实质消息，比宏观资金面更值得说**。

下面是她过去 24 小时的财经快讯，已经粗筛过一遍（命中成分股名 / 科技实体 / 宏观变量），
但仍然混着噪音。请挑出 1–2 条，最多 3 条，标准是「这会不会改变她对某只成分股或整条链的判断」：

- **优先**：科创 50 成分股公司的实质消息——订单、产能、涨价、业绩、技术进展、被管制/被放行；
- **其次**：会改变整条链预期的行业事件或政策；
- **不要**：股价异动、研报评级/目标价、股东减持、指数调样预测、纯资金面数字——这些是噪音。

一条都没有就返回空数组——硬凑比少说更糟。

每条给五个字段：
- id：候选编号，原样抄，不许自己编号
- scope：domestic（国内 A 股 / 中国政策）或 foreign（海外市场 / 海外政策 / 外盘）
- headline：一句话标题，不超过 16 个字，说清"是什么事"。不要省略号，不要来源，不要"据悉/表示/称"
- key：关键数字，不超过 30 个字，只写数字、比例、金额、时间；没有数字就给空字符串
- relation：一句话，用**第一人称**说清这条跟她什么关系，不超过 24 个字。
  她是说话的人，所以写「我手上就是它，钱在往这边走」；
  不要写「她持有…」「该 ETF…」，那是第三人称，画面上也别扭。

**不要给多空判断**：不要说利好、利空、偏多、偏空。那不是你能替她下的结论。
**不要改写原文**：headline 和 relation 是你的话，原文我们按 id 自己取。

只输出 JSON，不要解释：

{"picks": [{"id": 12, "scope": "domestic", "headline": "…", "key": "…", "relation": "…"}]}

她现在的状况：
%s

候选（编号 | 时间 | 类别 | 正文）：

%s
"""


def load_cons() -> list:
    """科创 50 成分股名（akshare 抓一次缓存，季度调整后重抓）。

    她持有的是 588000 这只 ETF，价格由这 50 只成分股决定——
    所以「成分股公司的实质消息」比宏观资金面更值得说，召回时先认名字。
    """
    p = ROOT / "data" / "star50_cons.json"
    if not p.exists():
        return []
    try:
        return json.loads(p.read_text(encoding="utf-8")).get("names") or []
    except Exception:
        return []


def norm(s: str) -> str:
    return re.sub(r"[\s\u3000，。；：、“”（）()\[\]【】]", "", s)


def split_items(text: str):
    """聚合快讯（"1、… 2、…"）先拆开，否则一条聚合会把真正重要的那条吞掉。"""
    parts = [p.strip() for p in SPLIT_RE.split(text) if p and len(p.strip()) >= 8]
    return parts if len(parts) >= 2 else [text]


def in_window(ts: str, start: str, end: str) -> bool:
    return start <= ts <= end


def recall(raw: dict, hours: float, until: str):
    """机械召回：时间窗 → 拆条 → 去重 → 排除无关品种 → 实体命中。不做排序、不打分。"""
    win = raw.get("window") or {}
    if win.get("from") and win.get("to"):
        start, end = win["from"].replace("T", " "), win["to"].replace("T", " ")
    else:
        end_dt = datetime.fromisoformat(until).replace(tzinfo=CN) if until else datetime.now(CN)
        start = (end_dt - timedelta(hours=hours)).strftime("%Y-%m-%d %H:%M:%S")
        end = end_dt.strftime("%Y-%m-%d %H:%M:%S")

    cons = load_cons()
    seen, out = set(), []
    for item in raw.get("news") or []:
        ts = (item.get("time") or "").replace("T", " ")
        if len(ts) < 16 or not in_window(ts[:19], start, end):
            continue
        tags = item.get("tag") or []
        for frag in split_items(item.get("title") or ""):
            if any(j in frag for j in JUNK):
                continue
            hit_cons = [n for n in cons if n in frag]
            hit_sector = any(k in frag for k in SECTOR)
            if not hit_cons and not hit_sector and not (
                    any(k in frag for k in MACRO) and any(t in MACRO_TAGS for t in tags)):
                continue
            key = norm(frag)[:60]
            if key in seen:
                continue
            seen.add(key)
            out.append({"time": ts[:16].replace(" ", " "), "iso": ts[:19].replace(" ", "T"),
                        "tags": tags, "text": frag.strip(), "cons": hit_cons[:3]})
    return out, start, end


def build_ctx(date: str) -> str:
    """给筛选器看的账户上下文——它要判断「跟她什么关系」，就得知道她手上有什么。"""
    acc_p = RICE / "trade" / "account.json"
    acc = json.loads(acc_p.read_text(encoding="utf-8")) if acc_p.exists() else {}
    lines = [f"日期：{date}"]
    if acc:
        lines.append(f"持仓 {acc.get('lots', 0)} 手，现金 {acc.get('cash', 0):.2f} 元，"
                     f"净值 {acc.get('nav', 0):.2f} 元")
    d = date.split("-")
    if d[0]:
        rows = None
        for p in (ROOT / "data").glob("588000_daily_*.json"):
            try:
                r = json.loads(p.read_text(encoding="utf-8"))
            except Exception:
                continue
            if r and r[-1]["date"] >= date and (rows is None or len(r) > len(rows)):
                rows = r
        if rows:
            idx = next((k for k, x in enumerate(rows) if x["date"] == date), None)
            if idx is not None:
                c = float(rows[idx]["close"])
                prev = float(rows[idx - 1]["close"]) if idx else c
                lines.append(f"当日收盘 {c:.3f}，涨跌 {(c / prev - 1) * 100:+.2f}%")
    return "\n".join(lines)


def llm_pick(cands: list, ctx: str, temp: float) -> tuple:
    body = "\n".join(f"{i + 1} | {c['time'][5:]} | {'/'.join(c['tags']) or '—'} | {c['text']}"
                     for i, c in enumerate(cands))
    prompt = PROMPT % (ctx, body)
    sha = hashlib.sha256(prompt.encode("utf-8")).hexdigest()[:16]

    last = ""
    for attempt in range(3):
        # max_tokens 给足：思考模式会先吃掉一大块预算，给小了 content 直接是空的
        raw = call(prompt, temp, 16384)
        if raw and "{" in raw:
            s = raw.strip()
            s = re.sub(r"^```(?:json)?\s*", "", s)
            s = re.sub(r"\s*```$", "", s)
            i, j = s.find("{"), s.rfind("}")
            try:
                return json.loads(s[i:j + 1]).get("picks") or [], sha
            except Exception as e:
                last = str(e)[:120]
        else:
            last = "空内容"
        print(f"[news] 第 {attempt + 1} 次解析失败（{last}），重试", file=sys.stderr)
    raise SystemExit(f"精筛连续三次失败：{last}")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--in", dest="inp", required=True)
    ap.add_argument("--out", dest="out", required=True)
    ap.add_argument("--hours", type=float, default=24.0)
    ap.add_argument("--until", default="")
    ap.add_argument("--temp", type=float, default=0.2)
    ap.add_argument("--dry-run", action="store_true", help="只打印召回规模，不调模型")
    a = ap.parse_args()

    raw = json.loads(Path(a.inp).read_text(encoding="utf-8"))
    cands, start, end = recall(raw, a.hours, a.until)
    chars = sum(len(c["text"]) for c in cands)
    print(f"[news] 窗口 {start} ~ {end}｜原始 {len(raw.get('news') or [])} 条｜"
          f"召回 {len(cands)} 条 / {chars} 字")

    if a.dry_run:
        for c in cands[:15]:
            print(f"   {c['time'][5:]} {'/'.join(c['tags']):<8} {c['text'][:56]}")
        return

    ctx = build_ctx((raw.get("date") or end[:10]))
    picks, sha = llm_pick(cands, ctx, a.temp) if cands else ([], "")

    # 校验：编号必须落在召回表内，去重，最多 3 条
    seen, sel = set(), []
    for p in picks:
        try:
            i = int(p.get("id")) - 1
        except Exception:
            continue
        if not (0 <= i < len(cands)) or i in seen:
            continue
        seen.add(i)
        c = cands[i]
        scope = p.get("scope") if p.get("scope") in ("domestic", "foreign") else (
            "foreign" if "国际" in c["tags"] else "domestic")
        sel.append({
            "id": i + 1, "iso": c["iso"], "time": c["time"],
            "scope": scope, "tags": c["tags"], "title": c["text"],
            "headline": (p.get("headline") or "").strip()[:24],
            "key": (p.get("key") or "").strip()[:40],
            "relation": (p.get("relation") or "").strip()[:60],
        })
        if len(sel) == 3:
            break

    out = {"generated_at": datetime.now(CN).strftime("%Y-%m-%dT%H:%M:%S"),
           "window": {"from": start, "to": end},
           "raw_count": len(raw.get("news") or []),
           "recall_count": len(cands),
           "selected": sel, "model": "deepseek-flash", "prompt_sha": sha}
    Path(a.out).write_text(json.dumps(out, ensure_ascii=False, indent=2),
                           encoding="utf-8", newline="\n")

    print(f"[news] 入选 {len(sel)} 条 → {Path(a.out).name}")
    for s in sel:
        print(f"   [{s['scope']:<8}] {s['time'][5:]}  {s['headline']}")
        if s["relation"]:
            print(f"              → {s['relation']}")


if __name__ == "__main__":
    main()
