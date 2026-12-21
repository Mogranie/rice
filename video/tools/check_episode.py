"""日更片自动质检：字幕一致性 + 槽位完整性 + 时间轴对齐

只做能机械判定的部分；"画面好不好看"仍然由人签字。

用法：
  python check_episode.py                 # 检查同目录的 script.json 与 index.html
  python check_episode.py --root <dir>

检查项：
  C1 拍数与场景数一致
  C2 每条字幕 == script.json 的 text（逐字，防"只截前半句"复发）
  C3 每个立绘文件存在
  C4 每个 visual 引用的素材文件存在
  C5 每个配音文件存在
  C6 每个 audio 的 data-start / data-duration 与 script.json 一致
  C7 根节点 data-duration 与 script.json total 一致
  C8 每拍的 section data-start 符合边界推导规则
"""

import argparse
import json
import re
import sys
from pathlib import Path

SECT_RE = re.compile(r'<section id="(s\d+)" class="clip scene" data-start="([\d.]+)" data-duration="([\d.]+)"')
CAP_RE = re.compile(r'<div class="cap clip" data-start="([\d.]+)" data-duration="([\d.]+)">([^<]*)</div>')
CHAR_RE = re.compile(r'<img id="(s\d+)ch" class="ch" src="([^"]+)"')
AUD_RE = re.compile(r'<audio id="(a\d+)" data-start="([\d.]+)" data-duration="([\d.]+)" src="([^"]+)"')
ROOT_RE = re.compile(r'id="root".{0,160}?data-duration="([\d.]+)"')
PROP_RE = re.compile(r'src="(assets/prop/[^"]+)"')


class Report:
    def __init__(self):
        self.rows = []

    def add(self, ok: bool, code: str, msg: str):
        self.rows.append((ok, code, msg))

    def emit(self) -> int:
        bad = 0
        for ok, code, msg in self.rows:
            print(f"{'PASS' if ok else 'FAIL'}  {code:<3} {msg}")
            if not ok:
                bad += 1
        print()
        print(f"共 {len(self.rows)} 项，失败 {bad} 项")
        return 1 if bad else 0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", default=".")
    a = ap.parse_args()
    root = Path(a.root).resolve()

    script_p = root / "script.json"
    html_p = root / "index.html"
    if not script_p.exists() or not html_p.exists():
        print(f"缺文件：{script_p} 或 {html_p}")
        return 2

    script = json.loads(script_p.read_text(encoding="utf-8"))
    html = html_p.read_text(encoding="utf-8")
    beats = script["beats"]
    rep = Report()

    secs = SECT_RE.findall(html)
    caps = CAP_RE.findall(html)
    chars = dict(CHAR_RE.findall(html))
    auds = AUD_RE.findall(html)
    props = PROP_RE.findall(html)
    root_dur = ROOT_RE.search(html)

    # C1
    rep.add(len(secs) == len(beats), "C1",
            f"场景数 {len(secs)} / 拍数 {len(beats)}")
    rep.add(len(caps) == 0 or len(caps) >= len(beats), "C1",
            f"字幕数 {len(caps)} / 拍数 {len(beats)}（0 = 本期不放字幕）")
    rep.add(len(auds) == len(beats), "C1",
            f"音轨数 {len(auds)} / 拍数 {len(beats)}")

    # C2 字幕拼接后逐字一致（一句台词可能被切成多条字幕，按顺序拼回去比）
    idx = 0
    if not caps:
        rep.add(True, "C2", "本期不放字幕，跳过逐字比对")
    for i, b in enumerate(beats if caps else []):
        got, want = "", b["text"].strip()
        while idx < len(caps) and len(got) < len(want):
            got += caps[idx][2].strip()
            idx += 1
        rep.add(got == want, "C2",
                f"第{i+1}拍字幕{'一致' if got == want else f'不一致：得「{got[:30]}」应为「{want[:30]}」'}")
    if idx < len(caps):
        rep.add(False, "C2", f"多出 {len(caps) - idx} 条字幕没人认领")

    # C3 立绘存在
    for i, b in enumerate(beats):
        src = chars.get(f"s{i+1}")
        if src is None:
            rep.add(False, "C3", f"第{i+1}拍没有立绘 img")
            continue
        rep.add((root / src).exists(), "C3", f"第{i+1}拍立绘 {src}")

    # C4 素材存在
    for p in sorted(set(props)):
        rep.add((root / p).exists(), "C4", f"素材 {p}")

    # C5 / C6 配音存在 + 时间轴对齐
    for i, b in enumerate(beats):
        if i >= len(auds):
            break
        _, st, dur, src = auds[i]
        rep.add((root / src).exists(), "C5", f"第{i+1}拍配音 {src}")
        ok = abs(float(st) - float(b["start"])) < 0.011 and abs(float(dur) - float(b["dur"])) < 0.011
        rep.add(ok, "C6", f"第{i+1}拍音轨 起{st}/持久{dur} vs 台本 {b['start']}/{b['dur']}")

    # C7 总时长
    if root_dur:
        ok = abs(float(root_dur.group(1)) - float(script["total"])) < 0.011
        rep.add(ok, "C7", f"根时长 {root_dur.group(1)} vs 台本 {script['total']}")
    else:
        rep.add(False, "C7", "找不到根节点 data-duration")

    # C8 场景边界
    bounds = [0.0 if i == 0 else max(0.0, float(b["start"]) - 0.35) for i, b in enumerate(beats)]
    for i, (sid, st, dur) in enumerate(secs):
        if i >= len(bounds):
            break
        ok = abs(float(st) - bounds[i]) < 0.011
        rep.add(ok, "C8", f"{sid} 起点 {st} vs 推导 {bounds[i]:.2f}")

    # ── 以下是"内容对不对"，不是"东西在不在" ──
    # 跨期串片事故（Day 1 的成片里是 Day 2 的日 K）就是 C1–C8 全绿时漏掉的：
    # 结构检查证明不了数字对不对。

    trade = root.parent / "trade"          # root 是 video/，trade 在 rice/ 下
    date = str(script.get("date") or "")

    # C9 净值/涨跌 vs 账本
    facts_p = root / "data" / f"facts_{date}.json"
    if facts_p.exists():
        f = json.loads(facts_p.read_text(encoding="utf-8"))
        acc = f.get("account") or {}
        nav = float(acc.get("nav") or 0)
        html_nav = re.search(r'class="num"[^>]*>([\d,]+\.\d\d)<', html)
        if html_nav and nav:
            shown = float(html_nav.group(1).replace(",", ""))
            rep.add(abs(shown - nav) < 0.02, "C9",
                    f"画面净值 {shown:,.2f} vs 账本 {nav:,.2f}")
        # 计划价必须等于当天她交出来的那份（`decisions_<date>.json` 和视频一起归档，
        # 才配得上"那一天到底挂了几张单"）。锁定文件 `plans/<date>.json` 只做交叉提醒：
        # 历史期被重跑过就会被覆写，不能当唯一真源。
        # 以"当天真正回放、真正画进图里的单"为准（orders_chart_<date>.json）。
        # decisions_<date>.json 会被历史期重跑改写，不能当唯一真源。
        dec_p = root / "data" / f"orders_chart_{date}.json"
        if not dec_p.exists():
            dec_p = root / "data" / f"decisions_{date}.json"
        if dec_p.exists():
            dec = json.loads(dec_p.read_text(encoding="utf-8"))
            # 两种格式都认：decisions 是 {"orders": [...]}，orders_chart 是裸 list
            _ords = dec.get("orders") if isinstance(dec, dict) else dec
            # **去重再比**（2026-11-17）：同一天可能有好几张同价的挂单
            # （比如反复挂在 1.265 买回但一直没成），下面 got 是集合，
            # want 若保留重复项，两边永远不相等。
            want = sorted({round(float(o["price"]), 3)
                           for o in (_ords or []) if o.get("price")})
            got = sorted({round(float(o["price"]), 3)
                          for b in beats for o in ((b.get("visual") or {}).get("orders") or [])
                          if o.get("price")})
            rep.add(want == got, "C10", f"画面挂单价 {got} vs 当天计划 {want}")
            plan_p = trade / "plans" / f"{date}.json"
            if plan_p.exists():
                plan = json.loads(plan_p.read_text(encoding="utf-8"))
                locked = sorted(round(float(o["price"]), 3)
                                for o in (plan.get("plan") or {}).get("orders") or [])
                if locked and locked != want:
                    print(f"WARN  C10  锁定计划 {locked} 与当天决定 {want} 不一致"
                          f"（历史期被重跑改写过？以决定为准）")

    # C11 每个 tl.to("#id") 的目标必须在 HTML 里存在
    ids = set(re.findall(r'id="([^"]+)"', html))
    targets = set(re.findall(r'"#([A-Za-z0-9_\-]+)"', html))
    missing = sorted(t2 for t2 in targets if t2 not in ids)
    rep.add(not missing, "C11",
            "动画目标都在页面上" if not missing else f"动画指向不存在的 id：{missing[:6]}")

    return rep.emit()


if __name__ == "__main__":
    sys.exit(main())
