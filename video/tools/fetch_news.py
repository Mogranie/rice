"""取财经快讯（新浪财经 7×24），窗口默认 24 小时。

**为什么是 24 小时而不是"当天"**：她在收盘后说话，要判断的是"今天的盘 + 明天的单"。
隔夜的消息（外盘、昨夜的公告、昨夜的政策）今天开盘才反应——只抓当天，等于把因果链砍掉一半。

**为什么从最新一页往回翻**：新浪 7×24 是滚动流，page 越大越旧。
原来只抓 4 页（400 条），覆盖的只是最近 1.5 小时，早盘和盘中整段缺失。
实测 24 小时约 3000 条 / 30 万字，超模型上下文 2~3 倍，
所以下游必须先做机械召回再交模型（见 filter_news.py），这里只管取全。

用法：
  python fetch_news.py                       # 最近 24 小时
  python fetch_news.py --hours 12            # 只抓半天
  python fetch_news.py --date 2026-11-04     # 补跑历史：窗口截到该日 23:59
  python fetch_news.py --until 2026-11-04T15:35
"""

import argparse
import json
import sys
import urllib.request
from datetime import datetime, timezone, timedelta
from pathlib import Path

# Windows 控制台/管道默认 cp936，快讯里的 `・`、emoji 会直接把进程写崩。
sys.stdout.reconfigure(encoding="utf-8", errors="replace")
sys.stderr.reconfigure(encoding="utf-8", errors="replace")

OUT = Path(__file__).resolve().parents[1] / "data"
API = ("https://zhibo.sina.com.cn/api/zhibo/feed"
       "?page={page}&page_size={size}&zhibo_id=152&tag_id=0")
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"
CN = timezone(timedelta(hours=8))
FMT = "%Y-%m-%d %H:%M:%S"


def fetch_page(page: int, size: int) -> list:
    req = urllib.request.Request(API.format(page=page, size=size),
                                 headers={"User-Agent": UA,
                                          "Referer": "https://finance.sina.com.cn"})
    raw = urllib.request.urlopen(req, timeout=20).read().decode("utf-8")
    d = json.loads(raw)
    feed = d.get("result", {}).get("data", {}).get("feed", {})
    return feed.get("list") or []


def clean(text: str) -> str:
    import re
    t = re.sub(r"<[^>]+>", "", text or "")
    return re.sub(r"\s+", " ", t).strip()


def parse_until(a) -> datetime:
    """窗口终点：--until 优先，其次 --date 的当天 23:59，否则就是现在。"""
    if a.until:
        d = datetime.fromisoformat(a.until)
        return d.replace(tzinfo=CN) if d.tzinfo is None else d.astimezone(CN)
    if a.date:
        return datetime.fromisoformat(a.date + "T23:59:59").replace(tzinfo=CN)
    return datetime.now(CN)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--hours", type=float, default=24.0, help="窗口长度，默认 24 小时")
    ap.add_argument("--until", default="", help="窗口终点（ISO 时间），默认现在")
    ap.add_argument("--date", default="", help="补跑历史：窗口终点取该日 23:59")
    ap.add_argument("--pages", type=int, default=45, help="最多翻多少页（每页 page-size 条）")
    ap.add_argument("--page-size", type=int, default=100)
    ap.add_argument("--out", default="")
    a = ap.parse_args()

    until = parse_until(a)
    start = until - timedelta(hours=a.hours)
    until_s, start_s = until.strftime(FMT), start.strftime(FMT)

    seen, items, used = set(), [], 0
    for page in range(1, a.pages + 1):
        try:
            rows = fetch_page(page, a.page_size)
        except Exception as e:
            print(f"  第 {page} 页失败：{type(e).__name__}")
            break
        if not rows:
            break
        used = page
        reached_start = False
        for x in rows:
            ts = (x.get("create_time") or "").strip()
            if not ts:
                continue
            if ts < start_s:
                reached_start = True          # 页内大体有序，见到早于窗口的就该停
                continue
            if ts > until_s:
                continue                       # 补跑历史时，晚于终点的不要
            cid = x.get("id")
            if cid in seen:
                continue
            seen.add(cid)
            txt = clean(x.get("rich_text") or "")
            if len(txt) < 8:
                continue
            items.append({"time": ts.replace(" ", "T"), "title": txt,
                          "url": x.get("docurl") or "",
                          "tag": [t.get("name") for t in (x.get("tag") or [])
                                  if t.get("name")]})
        if reached_start:
            break

    items.sort(key=lambda r: r["time"])
    out = {"generated_at": datetime.now(CN).strftime("%Y-%m-%dT%H:%M:%S"),
           "source": "sina-7x24", "date": a.date or until.strftime("%Y-%m-%d"),
           "window": {"from": start_s, "to": until_s, "hours": a.hours},
           "pages": used, "news": items}

    dst = Path(a.out) if a.out else OUT / "news_raw.json"
    dst.write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8", newline="\n")

    print(f"[news] {a.hours:g}h 窗口 {start_s} ~ {until_s}｜{used} 页｜{len(items)} 条 → {dst.name}")
    if items:
        print(f"   最早 {items[0]['time'][5:16]}   最晚 {items[-1]['time'][5:16]}")


if __name__ == "__main__":
    main()
