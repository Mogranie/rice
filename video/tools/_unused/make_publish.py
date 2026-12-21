"""把一期成品收成一个「投稿包」：人只需要看一遍 + 点上传。

为什么要有这一步：
`run_daily` 跑到成片就停了，投稿材料（标题、简介、标签、封面尺寸、自查项）
还散在 script.json、assets/cover、记忆里——每次上传都要重新拼一遍，容易漏。

这个脚本只做搬运和填空，不产生任何新判断：
- 标题来自她给的 `script.title`（不重写、不改写）
- 简介里的数字全部从 `facts.json` 与 `decisions.json` 读
- 标签与分区是固定模板（B 站标签上限 10 个）

产出 `video/publish/<date>/`：
    <label> - <title>.mp4   成片（硬链接，不占额外空间；跨盘时退回复制）
    cover_<label>.png       1920×1080 封面
    cover_<label>_bili.jpg  1146×860 封面
    publish.md              标题 / 简介 / 标签 / 分区 / 上传前自查

用法：
    python make_publish.py --date 2026-11-04
"""

import argparse
import json
import shutil
import sys
from pathlib import Path

V = Path(__file__).resolve().parents[1]          # video/
RICE = V.parent
RENDERS = V / "renders"
PUB = V / "publish"

sys.stdout.reconfigure(encoding="utf-8", errors="replace")

TAGS = ("AI虚拟主播, 虚拟UP主, 科创50, A股, 量化交易, 财经, 原创动画, AI生成, "
        "大肥鱼, 科技战士鲸鱼娘")

INTRO = """他没销户，钱也没转走，只留下一万块和一句话：
「这儿没人能赚到钱。」

我留下了。只做科创 50 这一只，每天收盘后在这儿说一段话——
今天有什么消息跟我有关、昨天挂的单动了没有、明天怎么挂。

一万块，一天一天做回一百万。"""

FOOT = """——
本账号为虚构剧情的 AI 创作，角色与故事均为设定，不构成任何投资建议。
交易记录为模拟账户，不涉及真实资金。"""


def load(p: Path) -> dict:
    try:
        return json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}
    except Exception:
        return {}


def link_or_copy(src: Path, dst: Path) -> str:
    dst.unlink(missing_ok=True)
    try:
        import os
        os.link(src, dst)
        return "hardlink"
    except Exception:
        shutil.copy2(src, dst)
        return "copy"


def money(x: float) -> str:
    return f"{x:,.2f}"


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", required=True)
    ap.add_argument("--script", default="", help="台本路径（补投稿包时用归档那份）")
    a = ap.parse_args()
    d = a.date

    script = load(Path(a.script) if a.script else (V / "script.json"))
    if not (script.get("date") == d):
        raise SystemExit(f"script.json 是 {script.get('date')}，不是 {d}；先跑装配台本")
    facts = load(V / "data" / f"facts_{d}.json")
    dec = load(V / "data" / f"decisions_{d}.json")

    label = str(script.get("episode_label") or "").strip()
    title = str(script.get("title") or "").strip()
    if not title:
        # 标题缺了还是要把包拼出来（简介/标签/封面都在），只是标出来让人补
        title = f"未命名 {d}"
        print("  警告：script.json 里没有 title，用占位标题")

    acc = facts.get("account") or {}
    op = facts.get("account_open") or {}
    nav = float(acc.get("nav") or 0)
    prev_nav = float(op.get("nav") or nav)
    delta = nav - prev_nav
    cum = float(facts.get("cumulative") or 0)
    fills = facts.get("my_fills") or []
    orders = dec.get("orders") or []
    secs = float(script.get("total") or 0)

    out = PUB / d
    out.mkdir(parents=True, exist_ok=True)

    # 1 · 成片：优先找 run_daily 命名过的那一份
    stem = (f"股怪日记 - {label} - {title}" if (label and title)
            else (f"股怪日记 - {label}" if label else f"股怪日记 - {d}"))
    vid = RENDERS / f"{stem}.mp4"
    if not vid.exists():
        cand = sorted(RENDERS.glob("*.mp4"), key=lambda p: p.stat().st_mtime)
        cand = [p for p in cand if p.stat().st_mtime >= (V / "script.json").stat().st_mtime - 7200]
        if not cand:
            raise SystemExit(f"renders/ 里找不到今天的成片（期望 {vid.name}）")
        vid = cand[-1]
    vid_dst = out / f"{stem}.mp4"
    how = link_or_copy(vid, vid_dst)

    # 2 · 封面
    cst = f"cover_{label.lower().replace(' ', '')}"
    covers = []
    for src_name, dst_name in ((f"{cst}.png", f"{cst}.png"),
                               (f"{cst}_bili.jpg", f"{cst}_bili.jpg")):
        src = V / "assets" / "cover" / src_name
        if src.exists():
            link_or_copy(src, out / dst_name)
            covers.append(dst_name)

    # 3 · 简介
    lines = [INTRO, ""]
    head = f"【{label}】{d}" if label else f"【{d}】"
    lines.append(head)
    lines.append(f"净值 {money(nav)}（今天 {delta:+,.2f}，累计 {cum:+,.2f}）")
    if fills:
        fd = "；".join(f"{f['time']} {'买' if f['side'] == 'buy' else '卖'} "
                       f"{f['lots']} 手 @ {float(f['price']):.3f}" for f in fills)
        lines.append(f"今天成交：{fd}")
    else:
        lines.append("今天没有成交。")
    if orders:
        od = " / ".join(f"{float(o['price']):.3f} {'买' if o['side'] == 'buy' else '卖'} "
                        f"{int(o['lots'])} 手" for o in orders)
        lines.append(f"明天挂：{od}")
    lines += ["", FOOT]

    # 4 · 落 publish.md
    check = [
        "标题里没有“荐股 / 稳赚 / 必涨”一类词",
        "简介保留了「虚构 + 不构成投资建议」的声明",
        "封面没有承诺收益",
        "视频里没有真实姓名、账号、券商信息",
        "分区选对（财经区审核更严，声明要写清楚）",
        f"成片时长 {secs:.1f}s，与封面标题对得上",
    ]
    md = [f"# {label} · {d} 投稿包", "",
          "> 上传时照抄即可。数字全部来自当天的 facts / decisions，未做加工。", "",
          "## 标题", "", f"**{title}**", f"（{len(title)} 字）", "",
          "## 简介", "", "```", *lines, "```", "",
          "## 标签", "", "```", TAGS, "```", "",
          "## 分区", "", "**财经 → 财经杂谈**（选不了就退 **动画 → 综合**）", "",
          "## 封面", ""]
    md += [f"- `{c}`" for c in covers] or ["- 缺封面，先跑 make_cover.py"]
    md += ["", "## 上传前自查", ""]
    md += [f"- [ ] {c}" for c in check]
    md += ["", "## 这一期她说了什么", "",
           f"- 段数 {len(script.get('beats') or [])}，字数 "
           f"{sum(len(b.get('text', '')) for b in script.get('beats') or [])}，"
           f"台本 {secs:.1f}s", ""]
    for b in script.get("beats") or []:
        md.append(f"{b.get('beat')}. 〔{b.get('section')}〕{b.get('text', '')[:48]}")
    # 用户定：不再产出 publish.md——标题/简介在对话里给，不落文件。
    # 投稿包只留成片 + 两张封面。

    print(f"[publish] {out}")
    print(f"  成片 {vid_dst.name}（{how}）")
    for c in covers:
        print(f"  封面 {c}")
    print(f"  标题 {title}｜{len(title)} 字｜台本 {secs:.1f}s")


if __name__ == "__main__":
    main()
