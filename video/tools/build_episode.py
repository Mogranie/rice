"""把 script.json 编译成 HyperFrames 的 index.html。

用法：
    python build_episode.py script.json            # 输出到同目录 index.html
    python build_episode.py script.json index.html

设计：模板只写这一次，之后每天只产 script.json。
"""

import json
import re
import sys
from pathlib import Path

# ---------- 常量 ----------
CHAR_H = 500
CHAR_BOTTOM = 132
CHAR_RIGHT = 96
CAP_BOTTOM = 66
VIS_LEFT = 120
VIS_TOP = 150
VIS_W = 1060
VOICE = Path(__file__).resolve().parents[1] / "assets" / "voice"

CSS_RAW = """
@font-face{font-family:"Deng";src:url("assets/fonts/Deng.ttf") format("truetype");font-weight:400}
@font-face{font-family:"DengBold";src:url("assets/fonts/Dengb.ttf") format("truetype");font-weight:700}
:root{--ground:#06080b;--ink:#eaf0f7;--dim:#8b99a8;--accent:#6ea8ff;--up:#ef5c60;--down:#3ebf7f}
*{margin:0;padding:0;box-sizing:border-box}
html,body{width:1920px;height:1080px;overflow:hidden;background:var(--ground)}
#root{position:relative;width:1920px;height:1080px;overflow:hidden;
 background:
  radial-gradient(110% 72% at 50% 24%,rgba(40,72,116,.55) 0%,rgba(14,22,33,0) 62%),
  repeating-linear-gradient(0deg,rgba(110,168,255,.030) 0 1px,transparent 1px 84px),
  repeating-linear-gradient(90deg,rgba(110,168,255,.030) 0 1px,transparent 1px 84px),
  radial-gradient(120% 90% at 50% 42%,#0b1018 0%,#070a0f 62%,#040507 100%);
 font-family:"Deng",sans-serif;color:var(--ink)}
.scene{position:absolute;inset:0}
.num{font-family:Inter,"Deng",sans-serif;font-weight:800;letter-spacing:-0.045em;
 font-variant-numeric:tabular-nums;line-height:1}
.ch{position:absolute;bottom:__CB__px;right:__CR__px;height:__CH__px}
.cap{position:absolute;left:__VL__px;bottom:__CAP__px;width:1080px;text-align:left;
 font-size:38px;line-height:1.5;letter-spacing:0.02em;color:#c7d3df}
.big{position:absolute;left:0;width:100%;text-align:center;
 font-family:"DengBold","Deng",sans-serif}
.label{font-size:30px;letter-spacing:0.36em;color:var(--dim)}
.datetext{font-family:"DengBold","Deng",sans-serif;font-weight:700;letter-spacing:0.02em;
 font-variant-numeric:normal;line-height:1}
.datebadge{position:absolute;right:120px;top:58px;font-family:"Deng","DengBold",sans-serif;
 font-size:42px;letter-spacing:0.10em;color:rgba(199,211,223,.62)}
.vis{position:absolute;left:__VL__px;top:__VT__px}
/* 转场：段边界压暗一下再回来。压在 everything 之上，不影响布局 */
#fader{position:absolute;inset:0;background:#04060a;opacity:0;pointer-events:none;z-index:999}
"""

CSS = (CSS_RAW.replace("__CB__", str(CHAR_BOTTOM)).replace("__CR__", str(CHAR_RIGHT))
       .replace("__CH__", str(CHAR_H)).replace("__CAP__", str(CAP_BOTTOM))
       .replace("__VL__", str(VIS_LEFT)).replace("__VT__", str(VIS_TOP)))



def esc(s: str) -> str:
    return (s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
             .replace('"', "&quot;"))


# 挂单标签的右边界（场景坐标）。再往右就进立绘的地盘了——1324 是立绘的左缘，
# 留 90px 余量：标签宁可停在图中间，也不能被人物压掉半截。
ORDER_LABEL_RIGHT = 1230
TRI_W, TRI_H = 13, 21      # 主人标记三角：半宽 / 高（像素，随图一起缩放）


def _chart_geom(vis: dict):
    """返回 (宽, 左, 上, 价格→y 的函数)。

    价格到像素的映射必须和 make_kline_minute 的 ym() 完全一致：用含 6% 留白的
    pmin/pmax 与同一组 padding，否则线画上去会整体偏几分钱。
    """
    w = int(vis.get("width", VIS_W))
    left = int(vis.get("left", VIS_LEFT))
    top = int(vis.get("top", VIS_TOP))
    pmin, pmax = vis.get("pmin"), vis.get("pmax")
    if pmin is None or pmax is None or float(pmax) <= float(pmin):
        return w, left, top, None
    sc = w / 1600.0
    # 首选图里直接导出的两行像素：pmax 落在第 y_top 行、pmin 落在第 y_bot 行。
    # 页面不用再复刻 padding / 量柱高度那套版式——图怎么排都不会错位。
    y0, y1 = vis.get("y_top"), vis.get("y_bot")
    if y0 is None or y1 is None:
        pt, pb, sh = vis.get("pad_t"), vis.get("pad_b"), vis.get("src_h")
        if None in (pt, pb, sh):
            return w, left, top, None
        y0, y1 = float(pt), float(sh) - float(pb)
    y0, y1 = float(y0), float(y1)
    span = float(pmax) - float(pmin)

    def py(p):
        return (y0 + (float(pmax) - p) / span * (y1 - y0)) * sc

    return w, left, top, py


def _orders_html(vis: dict, bid: str, w: int, left: int, top: int, py, static: bool) -> str:
    """挂单线 + 成本线 + 成交点。

    图里不烧任何标注（`make_kline_minute --no-paint`）：只有画在页面上，
    "虚线触发后变实线"这件事才做得出来，标签也才躲得开立绘。

    static=True：这一拍是静置的（复述计划 / 主人对照），线一上来就在；
    static=False：随 K 线描出，由 beat_anim 按触发那根换虚实。
    """
    orders = vis.get("orders") or []
    if not orders or py is None:
        return ""
    sc = w / 1600.0
    lr = max(240, min(ORDER_LABEL_RIGHT - left, w - 40))
    # 线从"绘图区左缘"起（分 K 图的 PAD_L = 120/1600），不要从 0 起：
    # 从最左边窜出来会在没有图的那一拍直接顶到画框外，像被切了。
    x0 = int(round(120 * sc))
    lw = w - x0
    rows = []
    for j, o in enumerate(orders):
        price = float(o["price"])
        y = py(price)
        fill = float(o["fill"]) if o.get("fill") else None
        yc = py(fill) if fill else y
        side = "买" if o.get("side") == "buy" else "卖"
        lots = int(o.get("lots") or 0)
        if static:
            dash_op, cost_op = (0, 1) if fill else (1, 0)
        else:
            dash_op = cost_op = 0
        cost_txt = ("成本 %.3f %d手" % (fill, lots)) if fill else ""
        dot = ""
        if fill and o.get("x") is not None:
            dot = (f'<div id="{bid}f{j}" style="position:absolute;'
                   f'left:{float(o["x"]) * sc - 9:.0f}px;top:{yc - 9:.0f}px;width:18px;'
                   f'height:18px;border-radius:50%;background:#ef5c60;'
                   f'box-shadow:0 0 0 3px rgba(239,92,96,.28);opacity:{cost_op}"></div>')
        rows.append(
            f'<div id="{bid}o{j}" style="position:absolute;left:{x0}px;top:{y:.0f}px;width:{lw}px;'
            f'border-top:2px dashed rgba(176,188,202,.7);opacity:{dash_op}"></div>'
            f'<div id="{bid}o{j}t" style="position:absolute;left:0;width:{lr}px;'
            f'top:{y - 34:.0f}px;text-align:right;font-size:26px;color:#b0bcca;'
            f'opacity:{dash_op};white-space:nowrap;text-shadow:0 2px 8px rgba(0,0,0,.95)">'
            f'挂 {price:.3f} {side}{lots}手</div>'
            f'<div id="{bid}c{j}" style="position:absolute;left:{x0}px;top:{yc:.0f}px;width:{lw}px;'
            f'border-top:2px solid #ef5c60;opacity:{cost_op}"></div>'
            f'<div id="{bid}c{j}t" style="position:absolute;left:0;width:{lr}px;'
            f'top:{yc - 34:.0f}px;text-align:right;font-size:26px;color:#ef5c60;'
            f'opacity:{cost_op};white-space:nowrap;text-shadow:0 2px 8px rgba(0,0,0,.95)">'
            f'{cost_txt}</div>{dot}')
    return "".join(rows)



def visual_html(vis: dict, bid: str) -> str:
    """按类型产出该拍的画面前景。坐标默认落在左侧安全区。"""
    t = vis.get("type", "none")
    if t == "none":
        return ""
    if t in ("kline", "kline_marked"):
        src = esc(vis["src"])
        w, left, top, py = _chart_geom(vis)
        out = (f'<img id="{bid}k" class="vx" src="{src}" style="position:absolute;'
               f'left:{left}px;top:{top}px;width:{w}px" alt="" />')
        sc = w / 1600.0
        # 三角也是图的一部分：每一级是一张"多了这一个三角"的整图，
        # 按她念到的时刻逐层叠上去。几张图除三角外逐像素相同，叠加不会闪。
        layers = vis.get("mark_layers") or []
        for j, p in enumerate(layers):
            out += (f'<img id="{bid}k{j + 1}" src="{esc(p)}" style="position:absolute;'
                    f'left:{left}px;top:{top}px;width:{w}px;opacity:0" alt="" />')
        if not layers:
            # 没有整图分层时退回"页面画三角"（老素材的兼容路径）
            for j, m in enumerate(vis.get("marks") or []):
                mx = left + float(m["x"]) * sc
                buy = m["side"] == "buy"
                if buy:
                    ay = top + float(m.get("y_low", m["y"])) * sc + 3
                    box_top = ay
                    border = f"border-bottom:{TRI_H}px solid #6ea8ff"
                else:
                    ay = top + float(m.get("y_high", m["y"])) * sc - 3
                    box_top = ay - TRI_H
                    border = f"border-top:{TRI_H}px solid #6ea8ff"
                out += (f'<div id="{bid}m{j}" style="position:absolute;left:{mx - TRI_W:.0f}px;'
                        f'top:{box_top:.0f}px;width:0;height:0;'
                        f'border-left:{TRI_W}px solid transparent;'
                        f'border-right:{TRI_W}px solid transparent;{border};'
                        f'filter:drop-shadow(0 0 7px rgba(110,168,255,.6));opacity:0"></div>')
        # 同一张图上再"长"出明日挂单（日 K 那一拍的后半段，画面不切）
        if vis.get("plan_src"):
            out += (f'<img id="{bid}kp" src="{esc(vis["plan_src"])}" style="position:absolute;'
                    f'left:{left}px;top:{top}px;width:{w}px;opacity:0" alt="" />')
        # 不动日：没有挂单，就盖一枚章。画面只负责"今天没动"，话由她自己说。
        if vis.get("stamp"):
            out += (f'<div id="{bid}st" style="position:absolute;left:{left}px;'
                    f'top:{top + int(w * 0.30)}px;width:{w}px;text-align:center;'
                    f'pointer-events:none">'
                    f'<span style="display:inline-block;transform:rotate(-7deg) scale(1.6);'
                    f'border:4px solid rgba(239,92,96,.82);color:rgba(239,92,96,.95);'
                    f'font-size:{int(60 * w / 1480)}px;letter-spacing:0.26em;'
                    f'padding:8px 40px 14px 46px;border-radius:6px;opacity:0">'
                    f'{esc(str(vis["stamp"]))}</span></div>')
        if t == "kline_marked":
            dx = int(vis.get("dotX", w - 40))
            dy = int(vis.get("dotY", h - 40))
            out += (f'<div id="{bid}dot" style="position:absolute;left:{left + dx - 11}px;'
                    f'top:{top + dy - 11}px;width:22px;height:22px;border-radius:50%;'
                    f'background:#ef5c60"></div>')
        return out
    if t == "orders_only":
        # 只摆三张单，不铺 K 线。线是图里画好的（`_lines.png`），
        # 和分 K 图同一张画布切出来，位置分毫不差——这一拍不需要任何叠画。
        w, left, top, _ = _chart_geom(vis)
        src = esc(vis.get("lines_src") or "")
        # 幕标题：在画面区居中，不挂在左上角——左上角是"字幕位"，标题放那儿
        # 既不像标题也容易被忽略。日期那行没有信息量，去掉。
        head = (f'<div id="{bid}h" class="vx" style="position:absolute;left:0;top:250px;'
                f'width:{left + w}px;text-align:center">'
                f'<div class="label" style="font-size:40px;letter-spacing:0.5em;'
                f'text-indent:0.5em">{esc(str(vis.get("title") or "昨 天 定 的 单"))}</div></div>')
        img = (f'<img id="{bid}ln" class="vx" src="{src}" style="position:absolute;'
               f'left:{left}px;top:{top}px;width:{w}px" alt="" />') if src else ""
        return head + img

    if t == "replay":
        _l = vis.get("left", 30)
        _tp = vis.get("top", 70)
        _w = vis.get("width", 1280)
        _op = "0.22" if vis.get("dim") else "1"
        cap = ""
        if vis.get("text"):
            cap = (f'<div id="{bid}q" class="big vx" style="top:380px;font-size:84px;'
                   f'line-height:1.55;color:#dfe7f0">'
                   f'{esc(str(vis["text"])).replace(chr(10), "<br/>")}</div>')
        return (f'<div id="{bid}rp" style="position:absolute;left:{_l}px;top:{_tp}px;'
                f'width:0;overflow:hidden">'
                f'<img src="{esc(str(vis["src"]))}" alt="" '
                f'style="width:{_w}px;display:block;opacity:{_op}"/></div>' + cap)
    if t == "quote":
        # sub：大字底下一行小字（ep0 的"科创50ETF华夏 / 588000"）；bg：垫一张半透明底图
        sub = str(vis.get("sub") or "")
        sub_html = (f'<div style="margin-top:34px;font-size:38px;letter-spacing:0.16em;'
                    f'color:#7d8b9a;opacity:0" id="{bid}qs">'
                    f'{esc(sub).replace(chr(10), "<br/>")}</div>') if sub else ""
        bg_html = ""
        if vis.get("bg_src"):
            _bl = vis.get("bg_left", VIS_LEFT)
            _bt = vis.get("bg_top", 70)
            _bw = vis.get("bg_width", VIS_W)
            _bo = vis.get("bg_op", 0.18)
            bg_html = (f'<img src="{esc(str(vis["bg_src"]))}" alt="" '
                       f'style="position:absolute;left:{_bl}px;top:{_bt}px;'
                       f'width:{_bw}px;opacity:{_bo}"/>')
        return (bg_html +
                f'<div id="{bid}q" class="big vx" style="top:360px;font-size:84px;'
                f'line-height:1.55;color:#dfe7f0">'
                f'{esc(vis["text"]).replace(chr(10), "<br/>")}{sub_html}</div>')
    if t == "number":
        # num 存在时做滚动计数：静态数字在那停 13 秒，观众会以为画面卡住了
        num = vis.get("num")
        inner = (f'<span id="{bid}cnt">0.0</span>{esc(str(vis.get("unit") or ""))}'
                 if num is not None else esc(str(vis.get("value", ""))))
        return (f'<div id="{bid}n" class="num vx" style="position:absolute;left:{VIS_LEFT}px;'
                f'top:330px;width:{VIS_W}px;text-align:center;font-size:140px">'
                f'{inner}</div>')
    if t == "list":
        items = vis.get("items", [])
        rows = "".join(f'<div class="nm" style="opacity:0">{esc(x)}</div>' for x in items)
        return (f'<div id="{bid}l" class="vis vx" style="font-size:40px;line-height:2.05;'
                f'color:#8b99a8">{rows}</div>')
    if t == "plan":
        # 明天的挂单是这一集唯一"往下一天递"的东西，不能摆成三行裸文本：
        # 价格当主角（大字、等宽），方向用颜色分，行间加细线，
        # 顶上一行说明这是哪一段。
        rows_v = vis.get("rows") or []
        if rows_v:
            body = ""
            for r in rows_v:
                side = str(r.get("side") or "")
                col = "#ef5c60" if side == "买" else "#3ebf7f"
                body += (
                    f'<div class="pl" style="opacity:0;display:flex;align-items:baseline;'
                    f'gap:26px;padding:16px 4px;border-bottom:1px solid rgba(255,255,255,.09)">'
                    f'<span class="num" style="font-size:60px;color:#eaf0f7">'
                    f'{esc(str(r.get("price")))}</span>'
                    f'<span style="font-size:34px;color:{col}">{esc(side)} '
                    f'{esc(str(r.get("lots")))} 手</span></div>')
            rows_html = body
        else:
            rows = vis.get("lines", [])
            rows_html = "".join(f'<div class="pl" style="opacity:0">{esc(x)}</div>' for x in rows)
        title = str(vis.get("title") or "明 日 挂 单")
        return (f'<div id="{bid}p" class="vis vx" style="top:250px;width:1000px">'
                f'<div class="label" style="font-size:28px">{esc(title)}</div>'
                f'<div style="margin-top:26px;font-size:44px;line-height:1.9;'
                f'color:#c7d3df">{rows_html}</div></div>')
    if t == "panel":
        # 开场用：日期当角标，净值当主角，今天挪了多少 + 离目标还有多远
        delta = vis.get("delta")
        d_html = ""
        if delta is not None:
            dv = float(delta)
            # 红涨绿跌，跟 K 线一个口径——开场是绿的"+49.50"等于把涨说成跌
            dc = "#ef5c60" if dv >= 0 else "#3ebf7f"
            d_html = (f'<div style="margin-top:18px;font-size:50px;color:{dc}">'
                      f'今天 {dv:+,.2f}</div>')
        note = str(vis.get("note") or "")
        n_html = (f'<div class="label" style="margin-top:20px;font-size:28px;letter-spacing:0.06em">'
                  f'{esc(note)}</div>') if note else ""
        return (f'<div id="{bid}pn" class="vis vx" style="top:296px">'
                f'<div class="label" style="letter-spacing:0.3em;font-size:34px">'
                f'{esc(str(vis.get("label", "账 户")))}</div>'
                f'<div class="num" style="font-size:132px;margin-top:14px">'
                f'{esc(str(vis.get("value", "")))}</div>'
                f'{d_html}'
                f'<div style="position:relative;height:8px;margin-top:36px;background:'
                f'rgba(255,255,255,0.07);border-radius:4px">'
                f'<div id="{bid}fill" style="position:absolute;left:0;top:0;height:100%;'
                f'width:0%;background:#6ea8ff;border-radius:4px"></div></div>'
                f'{n_html}</div>')
    if t == "bars":
        return f'<div id="{bid}b" class="vis vx" style="top:300px;width:900px;height:400px"></div>'
    if t == "kline_reveal":
        w = int(vis.get("width", 1100))
        left = int(vis.get("left", 56))
        top = int(vis.get("top", 140))
        src = vis.get("src", "")
        mk = vis.get("marks") or []
        scale = w / float(vis.get("img_w", 1600))
        # **分帧出图**（2026-11-17）：48 张整图叠着，按时间换。
        # 不用遮罩，所以挂单线/信息不会被"擦"出来——它们出现在自己那一帧里。
        if vis.get("frames_n"):
            _N = int(vis["frames_n"])
            _pat = vis["frames_src"]
            return "".join(
                f'<img id="{bid}f{k}" src="{esc(_pat % (k + 1))}" style="position:absolute;'
                f'left:{left}px;top:{top}px;width:{w}px;'
                f'opacity:{1 if k == 0 else 0}" alt="" />'
                for k in range(_N))
        pins = ""
        for k, m in enumerate(mk):
            mx = left + m["x"] * scale
            my = top + m["y"] * scale
            side = "买" if m.get("side") == "buy" else "卖"
            pins += (f'<div id="{bid}mk{k}" style="position:absolute;left:{mx - 8}px;top:{my - 8}px;'
                     f'width:16px;height:16px;background:#6ea8ff;opacity:0"></div>'
                     f'<div id="{bid}ml{k}" style="position:absolute;left:{mx - 30}px;top:{my + 18}px;'
                     f'font-size:30px;color:#6ea8ff;opacity:0;white-space:nowrap">'
                     f'{esc(m.get("time",""))} 主人{side}</div>')
        # 底图（含挂单线）钉死不动，只把"只有 K 线和量柱"那一层从左边擦出来。
        # 底图有两张：触发前（三档全虚线）与触发后（成交那档换成本实线 + 成交点），
        # 到点做一次 0.3 秒交叉——两张图除了那根线完全一样，所以画面不会闪。
        _, left, top, py = _chart_geom(vis)
        h = int(round(w * vis.get("aspect", 900 / 1600)))
        bg_src = vis.get("bg_src") or ""
        bg2_src = vis.get("bg2_src") or ""
        bars_src = vis.get("bars_src") or src

        def _layer(img_id, path, op=1):
            return (f'<img id="{bid}{img_id}" src="{esc(path)}" style="position:absolute;'
                    f'left:{left}px;top:{top}px;width:{w}px;opacity:{op}" alt="" />')

        bg_img = (_layer("bg", bg_src) + _layer("bg2", bg2_src, 0)) if bg_src and bg2_src else (
            _layer("bg", bg_src) if bg_src else "")
        # **成交标签不进遮罩**（2026-11-17 定）。
        # 放进去会被遮罩"擦"出来，看起来像标签自己在回放；而且画在图内会压到 K 线。
        # 现在改成页面元素：钉在底部空白带，到事件时刻淡入——既不擦，也不遮 K 线。
        _tag_html = ""
        _tords = sorted([o for o in (vis.get("orders") or []) if o.get("fill")],
                        key=lambda o: float(o.get("x") or 0))
        _px = -1e9
        for k, o in enumerate(_tords):
            txt = f"{float(o['fill']):.3f} ×{int(o.get('lots') or 0)}手"
            if o.get("fill_time"):
                txt += f" @{o['fill_time']}"
            tx = left + float(o.get("x") or 0) / 1600.0 * w
            tw = len(txt) * 14.5                     # 22px 字号下的大致宽度
            tx = max(tx - tw / 2, _px + 10)           # 向右错开，绝不回退
            _px = tx + tw
            tx = max(min(tx, left + w - tw - 4), left + 4)
            col = "#ff8096" if o.get("side") == "buy" else "#68e8ba"
            _tag_html += (f'<div id="{bid}tg{k}" style="position:absolute;left:{tx:.0f}px;'
                          f'top:{top + h + 4}px;font-size:24px;color:{col};'
                          f'opacity:0;white-space:nowrap;font-variant-numeric:tabular-nums">'
                          f'{esc(txt)}</div>')
        return (f'{bg_img}'
                f'<div id="{bid}rev" style="position:absolute;left:{left}px;top:{top}px;'
                f'width:0;height:{h}px;overflow:hidden">'
                f'<img src="{esc(bars_src)}" style="width:{w}px;display:block" alt="" /></div>'
                f'{pins}{_tag_html}'
                )

    if t == "news":
        # 卡片只放事实：时间、一句标题、关键数字、跟她什么关系。
        # 不再有"偏多/偏空"徽章——方向是从关键词表猜的，而且画面不该替她下结论。
        when = str(vis.get("time") or "")
        head = str(vis.get("headline") or "")
        key = str(vis.get("key") or "")
        rel = str(vis.get("relation") or "")
        scope = str(vis.get("scope") or "")
        label = "国 内" if scope == "domestic" else ("外 盘" if scope == "foreign" else "")
        tone_c = "#6ea8ff" if scope == "domestic" else "#b48cff"
        stamp = esc(when) + "　·　消 息" if when else "消 息"
        body = (f'<div style="margin-top:26px;font-size:36px;line-height:1.5;color:#a9b8c8">'
                f'{esc(key)}</div>') if key else ""
        # 关系句用她的第一人称，卡片上直接当旁白——不再写「跟她」，那是第三人称视角。
        rel_html = (f'<div style="margin-top:32px;font-size:32px;line-height:1.45;'
                    f'color:#8fa0b2">「{esc(rel)}」</div>') if rel else ""
        tag_html = (f'<div style="font-size:28px;color:{tone_c};border:1px solid {tone_c};'
                    f'border-radius:5px;padding:1px 14px">{label}</div>') if label else ""
        return (f'<div id="{bid}card" class="vis vx" style="top:240px;width:1024px">'
                f'<div style="display:flex;align-items:center;gap:18px">'
                f'<div style="width:6px;height:36px;background:{tone_c};border-radius:3px"></div>'
                f'<div style="font-size:28px;letter-spacing:0.2em;color:#8492a0">{stamp}</div>'
                f'{tag_html}</div>'
                f'<div style="margin-top:34px;font-size:62px;line-height:1.35;'
                f'color:#eaf0f7;font-family:\'DengBold\',\'Deng\',sans-serif">{esc(head)}</div>'
                f'{body}'
                f'{rel_html}'
                f'</div>')
    if t == "date":
        raw = str(vis.get("date", ""))
        try:
            import datetime as _dt
            _d = _dt.date.fromisoformat(raw)
            shown = f"{_d.month} 月 {_d.day} 日"
            weekday = "星期" + "一二三四五六日"[_d.weekday()]
        except Exception:
            shown, weekday = raw, ""
        return (f'<div id="{bid}d" class="vis vx" style="top:296px;width:1000px">'
                f'<div class="label" style="font-size:30px;letter-spacing:0.4em;color:#8492a0">'
                f'{esc(weekday)}</div>'
                f'<div class="datetext" style="font-size:126px;margin-top:14px">{esc(shown)}</div>'
                f'<div style="margin-top:24px;font-size:40px;color:#c7d3df">'
                f'收 {esc(str(vis.get("close", "")))}　{esc(str(vis.get("chg", "")))}%</div>'
                f'</div>')
    raise SystemExit(f"未知 visual.type: {t}")


def _word_offset(idx: int, token: str):
    """在她的这句配音里找某个词（如 10:22）出现的时间，相对本拍音频起点。

    主人那几个点位必须在她念到的时候亮。按段长均分虽然"有节奏"，
    但会提前十几秒亮起来——观众听到"14:12"时，三角早就摆在那儿了。

    **注意 words.json 里存的是读音，不是原文**：字幕写 "10:05"，词表里是
    "十点零五"（TTS 念的就是中文）。拿原文去找永远匹配不上，标记会静默退回
    均匀分布——2026-11-10 那期 B/S 和台词差好几秒，就是这里。
    """
    p = VOICE / f"b{idx + 1:02d}.words.json"
    if not p.exists():
        return None
    cands = {token.strip()}
    m = re.fullmatch(r"(\d{1,2}):(\d{2})", token.strip())
    if m:
        try:
            from make_script import cn_clock      # 同一份读法，别在这儿再抄一遍
            cands.add(cn_clock(int(m.group(1)), int(m.group(2))))
        except Exception:
            pass
    try:
        for w in json.loads(p.read_text(encoding="utf-8")):
            if str(w.get("w", "")).strip() in cands:
                return float(w.get("t") or 0)
    except Exception:
        return None
    return None


def beat_anim(beat: dict, bid: str, scene_start: float, scene_end: float,
              is_first: bool = False, wlabel: str = "") -> str:
    """生成这一拍的 GSAP 语句。所有时间都是绝对秒。"""
    s = scene_start
    e = scene_end
    dur = max(0.8, e - s)
    js = []
    # 转场 B：这一拍的视觉元素从右侧 22px 滑入（只动 x，不碰各自的淡入）。
    # 图表容器不滑：它里面装着按像素对齐的 K 线/挂单线/三角，x 一旦没回到 0，
    # 整张图就右移 20 像素——线还在原位，看着就是"标注全错位"。图改用淡入。
    _vis0 = beat.get("visual", {})
    if _vis0.get("type") in ("kline", "kline_marked", "kline_reveal", "orders_only"):
        js.append(f'gsap.set("#{bid} .vx",{{x:0}});')
    else:
        js.append(f'gsap.fromTo("#{bid} .vx",{{x:22}},{{x:0,duration:0.7,'
                  f'ease:"power2.out"}},{s + 0.12:.2f});')
    # 和上一拍"图一样、脸一样"时，这一拍**不做任何进场动画**——
    # 两拍之间观众看不出切换，立绘也就不用淡入。
    _no_cut = bool(beat.get("_same_as_prev"))
    if is_first:
        js.append(f'gsap.set("#{bid}ch",{{opacity:1}});')
        js.append(f'tl.fromTo("#{bid}ch",{{scale:0.975}},{{scale:1,duration:0.8,ease:"power2.out"}},0);')
    elif _no_cut:
        # 同一张脸接着演：保持不透明，也不重新弹一次
        js.append(f'gsap.set("#{bid}ch",{{opacity:1}});')
    else:
        js.append(f'enterCh("#{bid}ch",{s + 0.15:.2f});')
    # 每拍都给立绘一段缓慢推进，消灭长时间静止
    _sc0 = beat.get("_scale0", 1.0)
    _sc1 = beat.get("_scale1", 1.045)
    js.append(f'tl.fromTo("#{bid}ch",{{scale:{_sc0:.4f}}},'
              f'{{scale:{_sc1:.4f},duration:{dur:.2f},ease:"none"}},{s + 0.1:.2f});')
    vis = beat.get("visual", {})
    t = vis.get("type", "none")

    if t in ("kline", "kline_marked"):
        # instant 的图是"接着上一幕摆着"，不能再来一次从左到右的描出——
        # 那会让主人段看起来像是把当天行情又快速回放了一遍。
        if vis.get("reveal", not vis.get("instant", False)):
            # 行情图从左往右描出来，比整张淡入更像"线在走"
            js.append(f'gsap.set("#{bid}k",{{opacity:0,clipPath:"inset(0 100% 0 0)"}});')
            js.append(f'tl.to("#{bid}k",{{opacity:1,duration:0.25}},{s + 0.05:.2f});')
            js.append(f'tl.to("#{bid}k",{{clipPath:"inset(0 0% 0 0)",duration:1.6,'
                      f'ease:"power1.inOut"}},{s + 0.3:.2f});')
        else:
            if vis.get("instant"):
                js.append(f'gsap.set("#{bid}k",{{opacity:1}});')   # 接着上一幕，不重播
            else:
                js.append(f'gsap.set("#{bid}k",{{opacity:0}});')
                js.append(f'tl.to("#{bid}k",{{opacity:1,duration:0.3}},{s + 0.08:.2f});')
        mk = vis.get("marks") or []
        layers = vis.get("mark_layers") or []
        if mk and (e - s) > 6 and layers:
            # 每一级整图在她说出那个时刻时叠上来（只加不撤，前面的三角留在画面上）
            step = (e - s) / len(mk)
            for j in range(len(mk)):
                t0 = None
                off = _word_offset(int(beat.get("beat") or 0) - 1,
                                   str(mk[j].get("time") or ""))
                if off is not None:
                    t0 = float(beat.get("start") or s) + off
                if t0 is None or t0 < s + 0.25:
                    t0 = s + 0.5 + step * j
                js.append(f'tl.to("#{bid}k{j + 1}",{{opacity:1,duration:0.35}},{t0:.2f});')
        elif mk and (e - s) > 6:
            step = (e - s) / len(mk)
            for j in range(len(mk)):
                t0 = None
                off = _word_offset(int(beat.get("beat") or 0) - 1,
                                   str(mk[j].get("time") or ""))
                if off is not None:
                    t0 = float(beat.get("start") or s) + off
                if t0 is None or t0 < s + 0.25:
                    t0 = s + 0.5 + step * j
                js.append(f'gsap.set("#{bid}m{j}",{{opacity:0,scale:2.2}});')
                js.append(f'tl.to("#{bid}m{j}",{{opacity:1,scale:1,duration:0.45,'
                          f'ease:"back.out(2.5)"}},{t0:.2f});')
                if j > 0:      # 前一个退成陪衬，视线跟着走
                    js.append(f'tl.to("#{bid}m{j - 1}",{{opacity:0.35,duration:0.35}},{t0:.2f});')
            ids = ",".join(f'"#{bid}m{k}"' for k in range(len(mk)))
            js.append(f'tl.to([{ids}],{{opacity:0,duration:0.3}},{e - 1.0:.2f});')
        # "明天挂什么"已经是独立一拍：计划图**从这一拍开始就摆在那儿**，
        # 不再用交叉淡入把它"长"出来（那属于上一版的并拍做法）。
        if vis.get("plan_src"):
            js.append(f'gsap.set("#{bid}kp",{{opacity:1}});')
        if vis.get("stamp"):
            # 盖章：从上往下砸下来，稍微回弹一点点——像真的按了一下
            js.append(f'tl.to("#{bid}st span",{{opacity:1,duration:0.12}},{s + 2.2:.2f});')
            js.append(f'tl.fromTo("#{bid}st span",{{scale:1.9,rotation:-12}},'
                      f'{{scale:1,rotation:-7,duration:0.38,ease:"back.out(2.2)"}},{s + 2.2:.2f});')
        if t == "kline_marked":
            js.append(f'gsap.set("#{bid}dot",{{opacity:0,scale:3}});')
            js.append(f'tl.to("#{bid}dot",{{opacity:1,scale:1,duration:0.8,ease:"power3.out"}},{s + 0.9:.2f});')
            js.append(f'tl.to("#{bid}dot",{{boxShadow:"0 0 30px 8px rgba(239,92,96,0.5)",'
                      f'duration:1.6,ease:"sine.inOut"}},{s + 1.7:.2f});')
    elif t == "quote":
        js.append(f'gsap.set("#{bid}q",{{opacity:0,y:16}});')
        js.append(f'tl.to("#{bid}q",{{opacity:1,y:0,duration:1.0,ease:"power2.out"}},{s + 0.3:.2f});')
        if vis.get("sub"):
            js.append(f'tl.to("#{bid}qs",{{opacity:1,duration:0.8}},{s + 0.9:.2f});')
    elif t == "replay":
        # 画面：一张日 K 从左到右"逐根回放"（mask 撑开）。
        # 两个要点：
        #   1) 时长按台词走（末尾只留 0.2s），不能比台词先跑完；
        #   2) 裁切只推到**最后一根 K 的右边**（reveal_to），不是 0%——
        #      图右边有留白，推到 0% 的话 K 线会比日期早一点停住。
        _rdur = float(vis.get("dur") or max(1.0, e - s - 0.2))
        _rto = float(vis.get("reveal_to") or 0)
        _rw = float(vis.get("width", 1280)) * (1 - _rto / 100.0)
        js.append(f'gsap.set("#{bid}rp",{{width:0}});')
        js.append(f'tl.to("#{bid}rp",{{width:{_rw:.1f},duration:{_rdur:.2f},ease:"none"}},{s:.2f});')
        if vis.get("text"):
            js.append(f'gsap.set("#{bid}q",{{opacity:0,y:16}});')
            js.append(f'tl.to("#{bid}q",{{opacity:1,y:0,duration:1.0,ease:"power2.out"}},{s + 0.3:.2f});')
        _dates = vis.get("dates") or []
        if _dates:
            _djs = "[" + ",".join(f'"{x}"' for x in _dates) + "]"
            _v0 = float(vis.get("value_from") or 0) / 10000.0
            _v1 = float(vis.get("value_to") or 0) / 10000.0
            js.append(f'const rdt{bid} = {_djs};')
            js.append(f'const robj{bid} = {{p:0}};')
            js.append(f'tl.to(robj{bid},{{p:1,duration:{_rdur:.2f},ease:"none",'
                      f'onUpdate:()=>{{'
                      f'const i=Math.min(rdt{bid}.length-1,Math.max(0,Math.floor(robj{bid}.p*(rdt{bid}.length-1))));'
                      f'const p=rdt{bid}[i].split("-");'
                      f'document.getElementById("pdate").textContent=parseInt(p[1],10)+" 月 "+parseInt(p[2],10)+" 日";'
                      f'document.getElementById("pnav").textContent='
                      f'(({_v0:.4f}+({_v1:.4f}-{_v0:.4f})*robj{bid}.p)*10000)'
                      f'.toLocaleString("en-US",{{minimumFractionDigits:2,maximumFractionDigits:2}});'
                      f'}}}},{s:.2f});')
            # 回放结束后把日期恢复成"星期几 + 日期"
            js.append(f'tl.call(()=>{{document.getElementById("pdate").textContent='
                      f'"{wlabel}"}},null,{e - 0.5:.2f});')
    elif t == "number":
        js.append(f'tl.to("#{bid}n",{{opacity:1,duration:0.3}},{s + 0.05:.2f});')
        num = vis.get("num")
        if num is not None:
            js.append(f'const o{bid}={{v:0}};')
            js.append(f'tl.to(o{bid},{{v:{float(num)},duration:3.0,ease:"power2.out",'
                      f'onUpdate:()=>{{document.getElementById("{bid}cnt").textContent='
                      f'o{bid}.v.toFixed(1);}}}},{s + 0.3:.2f});')
            # 滚完再轻轻呼吸一下，别让后面几秒完全静止
            js.append(f'tl.to("#{bid}n",{{scale:1.015,duration:1.5,ease:"sine.inOut",'
                      f'yoyo:true,repeat:1}},{s + 3.4:.2f});')
    elif t == "list":
        n = len(vis.get("items", []))
        js.append(f'[...document.querySelectorAll("#{bid}l .nm")].forEach((el,i)=>'
                  f'tl.to(el,{{opacity:1,duration:0.18}},{s + 0.05:.2f}+i*0.11));')
    elif t == "plan":
        n = len(vis.get("lines", []))
        js.append(f'[...document.querySelectorAll("#{bid}p .pl")].forEach((el,i)=>'
                  f'tl.to(el,{{opacity:1,duration:0.35}},{s + 0.05:.2f}+i*0.5));')
    elif t == "panel":
        if is_first:
            # 第一帧就得有内容：观众是在自动播放里决定要不要留的，
            # 0.6 秒的空镜等于把开场净值卡白送掉
            js.append(f'gsap.set("#{bid}pn",{{opacity:1,y:0}});')
        else:
            js.append(f'gsap.set("#{bid}pn",{{opacity:0,y:14}});')
            js.append(f'tl.to("#{bid}pn",{{opacity:1,y:0,duration:0.9}},{s + 0.05:.2f});')
        js.append(f'tl.fromTo("#{bid}fill",{{width:"0%"}},{{width:"{vis.get("pct", 1.12)}%",'
                  f'duration:1.8,ease:"power2.out"}},{s + 1.0:.2f});')
    elif t == "kline_reveal" and vis.get("frames_n"):
        # 分帧回放：只换透明度，没有遮罩、没有裁切。
        # 事件帧（挂单/成交/撤单所在的那一张）停 1 秒——停顿的意义就是让人看清
        # "这一刻她挂了单 / 成了 / 撤了"。停顿时间从推进时间里扣，整拍不超时。
        _N = int(vis["frames_n"])
        _dur = float(vis.get("reveal", max(2.5, (e - s) * 0.8)))
        _evf = set()
        # **x → 帧号必须用图上真实的每根 K 的横坐标，不能拿 1600 等分**（2026-12-09）。
        # 原来用 `x / 1600 * N` 线性折算，可绘图区左右都有留白（PAD_L/PAD_R），
        # 折算出来整体偏前好几根：今天 14:05 的事件被算到第 30 根（13:35），
        # 于是回放在 13:35、13:40 连停两次——看着就是莫名其妙卡两下。
        # 现在改成找"横坐标最接近的那一根"：图上画在哪，就停在哪。
        _bx = [float(_v) for _v in (vis.get("bars_x") or [])]
        for _e in (vis.get("events") or []):
            if _e.get("x") is None:
                continue
            if _bx:
                _k = min(range(len(_bx)), key=lambda _j: abs(_bx[_j] - float(_e["x"])))
            else:
                _k = int(round(float(_e["x"]) / 1600.0 * _N))
            _evf.add(max(0, min(_N - 1, _k)))
        _pause = 1.0 if _evf else 0.0
        if _evf and _dur < (len(_evf) + 1) * _pause:
            _pause = max(0.35, _dur / (len(_evf) + 2))
        _move = max(0.6, _dur - len(_evf) * _pause)
        _step = _move / max(1, _N - 1)
        # **右上角净值跟着帧走**（2026-12-04）。
        # 原来它是按"拍内时间"线性滚的，而回放是按"帧 + 事件停顿"推进的，
        # 两套时间轴不同步 → 数字跑到 K 线前面或后面。
        # 现在每换一帧就写一次这一帧对应的净值（`nav_by_frame` 由 make_script 算好）。
        _navs = vis.get("nav_by_frame") or []
        if _navs:
            _fmt = [f"{float(v):,.2f}" for v in _navs]
            js.append(f'const navs{bid} = {json.dumps(_fmt)};')
            # **在拍开始那一刻就把净值设成第一帧的值**。
            # 原来挂在 s+0.4（等遮罩动起来），于是这 0.4 秒里右上角还停着
            # 上一拍的数（往往是日终净值）——K 线才刚露第一根，钱数已经是收盘的。
            # **用 tl.set 而不是 tl.call**（2026-12-04）。
            # 帧切换用的是 `tl.set(el,{opacity:..})`，而净值原来用 `tl.call(回调)`——
            # 实测下来回调在时间轴上的落点和 set 不同步：16 秒时 K 线才露出第一根，
            # 右上角却已经是第 11 帧的数了。改成同样的 `tl.set` 写 textContent
            # （textContent 是元素的普通属性，GSAP 能直接 set），两者就严格同刻。
            js.append(f'tl.set("#pnav",{{textContent:"{_fmt[0]}"}},{s:.2f});')
        _cur = s + 0.4
        for _k in range(1, _N):
            _cur += _step
            if _k in _evf:
                _cur += _pause
            js.append(f'tl.set("#{bid}f{_k - 1}",{{opacity:0}},{_cur:.2f});')
            js.append(f'tl.set("#{bid}f{_k}",{{opacity:1}},{_cur:.2f});')
            if _navs:
                js.append(f'tl.set("#pnav",{{textContent:"'
                          f'{_fmt[min(_k, len(_fmt) - 1)]}"}},{_cur:.2f});')

    elif t == "kline_reveal":
        w = int(vis.get("width", 1100))
        dur = float(vis.get("reveal", max(2.5, (e - s) * 0.8)))
        curve = vis.get("curve") or []
        # 账户数字在常驻层（#pnav）里滚，这里不再管
        # 只用推到"最后一根 K 的右边缘"：图右边是留白，推到整图宽度会让
        # K 线提前两秒画完，而右上角的账户数字还在跳——观众看到的就是错位。
        _rto = float(vis.get("reveal_to") or 0)
        _rw = w * (1 - _rto / 100.0)
        # **走到"她动手的那一刻"要停一停**（2026-11-17 定）。
        # 匀速推过去，观众根本看不见"09:25 挂了一张、09:31 成交了"——
        # 快速回放里那两条线一闪就没了。所以按事件把整段拆成几段，
        # 每到一个事件点停 >=1 秒；停顿的总时长从移动时间里扣，段长不变。
        _x_last = 1.0 - _rto / 100.0
        _marks = sorted({min(round(float(e["x"]) / 1600.0, 4), _x_last)
                         for e in (vis.get("events") or []) if e.get("x") is not None})
        _pause = 1.0 if _marks else 0.0
        # 停太多次会把整拍撑爆：事件多于 3 个就缩短单次停顿
        if _marks and dur < (_marks.__len__() + 2) * _pause:
            _pause = max(0.4, dur / (len(_marks) + 2))
        _move = max(0.5, dur - len(_marks) * _pause)
        _t0 = s + 0.4
        _th = None
        if _marks:
            _cur, _prev = _t0, 0.0
            for _m in _marks:
                _seg = _move * (_m - _prev)
                if _th is None:
                    _th = _cur + _seg          # 第一次停下来的时刻 = 底图交叉的点
                if _seg > 0.02:
                    js.append(f'tl.to("#{bid}rev",{{width:{w * _m:.1f},'
                              f'duration:{_seg:.2f},ease:"none"}},{_cur:.2f});')
                    _cur += _seg
                _cur += _pause                 # ← 就停在这里
                _prev = _m
            _seg = _move * (1.0 - _prev)
            js.append(f'tl.to("#{bid}rev",{{width:{_rw:.1f},'
                      f'duration:{max(0.02, _seg):.2f},ease:"none"}},{_cur:.2f});')
        else:
            js.append(f'tl.to("#{bid}rev",{{width:{_rw:.1f},duration:{dur:.2f},'
                      f'ease:"none"}},{s + 0.4:.2f});')
        # 底图两张：触发前（三档全虚线）与触发后（成交那档换成本实线 + 成交点）。
        # 交叉点放在**第一次停顿那一刻**——线走到成交那根、停下来的同一瞬间换图。
        _orders = vis.get("orders") or []
        _bars_n = int(vis.get("bars_n") or 1)
        if _th is None:
            for _o in _orders:
                if _o.get("fill") and _o.get("bar") is not None:
                    # 触发时刻要按**图上真实的横坐标**算，不能按"第几根 / 总根数"：
                    # 图左边有 PAD_L 的刻度留白，按根数算会早 1~2 秒——线还没画到那儿就先没了。
                    if _o.get("x") is not None:
                        _fx = float(_o["x"]) / 1600.0
                    else:
                        _fx = (120.0 + (float(_o["bar"]) + 0.5) * 30.0) / 1600.0
                    _th = s + 0.4 + dur * _fx
                    break
        if _th is not None and vis.get("bg2_src"):
            js.append(f'tl.to("#{bid}bg",{{opacity:0,duration:0.3}},{_th:.2f});')
            js.append(f'tl.to("#{bid}bg2",{{opacity:1,duration:0.3}},{_th:.2f});')
        if curve:
            # 账户数字已经挪到常驻层（#pnav）里滚，这里不再重复声明——
            # 同一个作用域里 `const curs3` 出现两次会直接 SyntaxError，整个时间轴都不跑。
            pass
        # 不撤：账户数字要一直挂到片尾
        js.append(f'tl.to("#{bid}rev",{{opacity:1,duration:0.01}},{s:.2f});')
        # 成交标签按同一条时间表淡入：遮罩走到它那一刻亮起来。
        # 顺序必须和 HTML 里一致（都按 x 升序），否则 id 会对错。
        _tords2 = sorted([_o for _o in (vis.get("orders") or []) if _o.get("fill")],
                         key=lambda o: float(o.get("x") or 0))
        for _k, _o in enumerate(_tords2):
            _fx2 = min(float(_o.get("x") or 0) / 1600.0, _x_last)
            _tk = (_t0 + _move * _fx2
                   + _pause * sum(1 for _m2 in _marks if _m2 <= _fx2))
            js.append(f'tl.to("#{bid}tg{_k}",{{opacity:1,duration:0.35}},{_tk:.2f});')
        # 线走完之后，主人的标记才浮出来
        for k, m in enumerate(vis.get("marks") or []):
            t0 = s + 0.4 + dur + 0.5 + k * 1.1
            js.append(f'tl.to("#{bid}mk{k}",{{opacity:1,duration:0.4}},{t0:.2f});')
            js.append(f'tl.to("#{bid}ml{k}",{{opacity:1,duration:0.4}},{t0 + 0.15:.2f});')

    elif t == "orders_only":
        # 线在图上，页面只负责让标题落下来
        js.append(f'gsap.set("#{bid}h",{{opacity:0,y:12}});')
        js.append(f'tl.to("#{bid}h",{{opacity:1,y:0,duration:0.7,ease:"power2.out"}},{s + 0.05:.2f});')

    elif t == "news":
        js.append(f'gsap.set("#{bid}card",{{opacity:0,y:14}});')
        js.append(f'tl.to("#{bid}card",{{opacity:1,y:0,duration:0.9,ease:"power2.out"}},{s + 0.05:.2f});')
    elif t == "date":
        js.append(f'gsap.set("#{bid}d",{{opacity:0,y:16}});')
        js.append(f'tl.to("#{bid}d",{{opacity:1,y:0,duration:0.9,ease:"power2.out"}},{s + 0.05:.2f});')
    elif t == "bars":
        js.append(f'buildBars("{bid}b");')
        js.append(f'[...document.querySelectorAll("#{bid}b div")].forEach((el,i)=>'
                  f'tl.to(el,{{height:el.dataset.h*1,opacity:0.9,duration:0.4,'
                  f'ease:"power2.out"}},{s + 0.3:.2f}+i*0.09));')

    # 收尾淡出：**只淡文字和立绘，不淡图**。
    # 图一淡，段与段之间就空 0.35 秒，观众看到的就是"画面闪了一下"。
    # 图留给场景硬切：相邻两拍是同一张图时看不出接缝，换图时切换点本身就是内容。
    out = max(s + 0.6, e - 0.35)
    targets = [f'"#{bid}ch"']
    # 用**精确的 id 集合**判断，不能用子串："#s1pn" 里包含 "s1p"，
    # 于是淡出目标里混进了不存在的 #s1p / #s3b，GSAP 静默 no-op。
    _ids = set(re.findall(r'id="([^"]+)"', beat.get("_html", "")))
    _ids |= set(re.findall(r'"#([A-Za-z0-9_\-]+)"', "".join(js)))
    for suf in ("q", "n", "l", "p", "pn", "b", "dot", "card", "d", "box", "h", "m", "mt"):
        if f"{bid}{suf}" in _ids:
            targets.append(f'"#{bid}{suf}"')
    txt = ",".join(targets)
    js.append(f'tl.to([{txt}],{{opacity:0,duration:0.35}},{out:.2f});')
    return "\n      ".join(js)


def build(script: dict) -> str:
    date = script["date"]
    beats = script["beats"]
    total = float(script["total"])

    # 场景边界：以音频 start 为准，前后各留一点
    bounds = []
    for i, b in enumerate(beats):
        st = 0.0 if i == 0 else max(0.0, float(b["start"]) - 0.35)
        bounds.append(st)
    scenes = []
    for i, b in enumerate(beats):
        st = bounds[i]
        en = bounds[i + 1] if i + 1 < len(beats) else total
        scenes.append((st, max(0.8, en - st)))

    # 相邻两拍"图一样、脸一样" → 不做过渡，立绘接着演（呼吸也接着算，别弹回 1.0）
    def _pic(b: dict) -> str:
        v = b.get("visual") or {}
        return "|".join(str(v.get(k) or "") for k in ("type", "src", "plan_src", "stamp"))

    _run_start, _run_len = {}, {}
    i = 0
    while i < len(beats):
        j = i
        while (j + 1 < len(beats)
               and beats[j + 1].get("emotion") == beats[i].get("emotion")
               and _pic(beats[j + 1]) == _pic(beats[i])):
            j += 1
        span = sum(scenes[k][1] for k in range(i, j + 1)) or 1.0
        acc = 0.0
        for k in range(i, j + 1):
            beats[k]["_same_as_prev"] = (k > i)
            beats[k]["_scale0"] = 1.0 + 0.045 * (acc / span)
            acc += scenes[k][1]
            beats[k]["_scale1"] = 1.0 + 0.045 * (acc / span)
        i = j + 1

    sections, audios, anims = [], [], []
    try:
        import datetime as _dt
        _d = _dt.date.fromisoformat(date)
        weekday_label = f"星期{'一二三四五六日'[_d.weekday()]}　{_d.month} 月 {_d.day} 日"
    except Exception:
        weekday_label = date
    for i, b in enumerate(beats):
        bid = f"s{i + 1}"
        st, dur = scenes[i]
        b["_html"] = visual_html(b.get("visual", {}), bid)
        # 字幕：timing.py 按标点切好的逐句窗口；没有就退回整段一条
        subs = [dict(s) for s in (b.get("subs") or [])] or [{
            "text": b["text"],
            "start": 0.0 if i == 0 else float(b["start"]) + 0.15,
            "dur": float(b["dur"]) + (0.15 if i == 0 else 0.0)}]
        if i == 0 and subs:
            # 第一拍前面有 0.6s 前导静音，第一句提前到 0 秒亮，别让画面空着
            s0 = subs[0]
            s0["dur"] = round(float(s0["start"]) + float(s0["dur"]), 2)
            s0["start"] = 0.0
        # 不放字幕：她要靠声音讲，画面留给 K 线
        caps_html = ""
        vis = b.get("visual", {})
        # 右上角常驻日期；只有分K回放（右上角被账户余额占用）时让位
        badge = ""      # 日期与账户改成常驻层，不跟场景一起进场出场
        sections.append(
            f'      <section id="{bid}" class="clip scene" data-start="{st:.2f}" '
            f'data-duration="{dur:.2f}" data-track-kind="graphics">\n'
            f'{badge}'
            f'        {b["_html"]}\n'
            f'        <img id="{bid}ch" class="ch" src="assets/char/{b["emotion"]}.png" alt="" />\n'
            f'{caps_html}\n'
            f'      </section>'
        )
        audios.append(
            f'      <audio id="a{i + 1}" data-start="{float(b["start"]):.2f}" '
            f'data-duration="{float(b["dur"]):.2f}" src="{esc(b["audio"])}"></audio>'
        )
        anims.append(beat_anim(b, bid, st, st + dur, is_first=(i == 0),
                               wlabel=weekday_label))

    # 常驻信息层：日期一直在（不进场不出场，也就不闪）；
    # 账户数字从"K 线回放"开始滚，滚完**不撤**，一直挂到片尾。
    # 放在 #root 里、场景之外，所以场景怎么切都碰不到它。
    curve_i, curve_vis = None, {}
    for _i, _b in enumerate(beats):
        _v = _b.get("visual") or {}
        if _v.get("curve"):
            curve_i, curve_vis = _i, _v
            break
    nav_final_txt = ""
    for _b in beats:
        _v = _b.get("visual") or {}
        if _v.get("type") == "panel" and _v.get("value"):
            nav_final_txt = str(_v["value"])
    pnav_start = str(curve_vis.get("curve_start") or nav_final_txt
                     or script.get("nav") or "—")
    persist_js = []
    # 免责小字跟着"说明天挂单"那一拍出现（那之后的画面里全是价位）
    _disc_t = 0.0
    for _i, _b in enumerate(beats):
        _v = _b.get("visual") or {}
        if _v.get("plan_src") or _v.get("stamp"):
            _disc_t = bounds[_i]
            break
    persist_js.append(f'tl.to("#pdisc",{{opacity:1,duration:0.6}},{_disc_t + 0.4:.2f});')
    # **有逐帧净值时，常驻层不许再自己算一条曲线**（2026-12-04）。
    # 原来这里无条件生成 `pcur`（12 点日间曲线）+ 一个贯穿全片的 onUpdate tween，
    # 每帧把 `#pnav` 覆盖成曲线插值——把 K 线回放的逐帧值全盖掉了。
    # 结果就是"K 线才露第一根，右上角已经是第 11 帧的数"。
    _has_frames_nav = any((_b.get("visual") or {}).get("nav_by_frame") for _b in beats)
    if curve_i is not None and curve_vis.get("curve") and not _has_frames_nav:
        _cv = curve_vis["curve"]
        _s = bounds[curve_i]
        _e = bounds[curve_i + 1] if curve_i + 1 < len(beats) else total
        _d = float(curve_vis.get("reveal", max(2.5, (_e - _s) * 0.8)))
        _arr = "[" + ",".join(f"{float(x):.2f}" for x in _cv) + "]"
        persist_js += [
            'gsap.set("#pbox",{opacity:0});',
            f'tl.to("#pbox",{{opacity:1,duration:0.5}},{_s + 0.05:.2f});',
            f'const pcur = {_arr};',
            'const pobj = {p:0};',
            f'tl.to(pobj,{{p:1,duration:{_d:.2f},ease:"none",onUpdate:()=>{{'
            'const i=Math.min(pcur.length-1,Math.max(0,Math.floor(pobj.p*(pcur.length-1))));'
            'document.getElementById("pnav").textContent='
            'pcur[i].toLocaleString("en-US",{minimumFractionDigits:2,maximumFractionDigits:2});'
            f'}}}},{_s + 0.4:.2f});',
        ]
    else:
        persist_js.append('gsap.set("#pbox",{opacity:1});')

    persist_html = (
        f'    <div id="persist" style="position:absolute;right:96px;top:54px;text-align:right;z-index:6">\n'
        f'      <div style="font-size:40px;letter-spacing:0.10em;'
        f'color:rgba(199,211,223,.62)" id="pdate">{esc(weekday_label)}</div>\n'
        f'      <div id="pbox" style="margin-top:16px">\n'
        f'        <div style="font-size:22px;letter-spacing:0.30em;color:#8492a0">账 户</div>\n'
        f'        <div id="pnav" class="num" style="font-size:56px;margin-top:6px">{esc(pnav_start)}</div>\n'
     f'        <div id="pdisc" style="margin-top:10px;font-size:18px;letter-spacing:0.10em;'
     f'color:#96a2b0;opacity:0">不构成投资建议</div>\n'
        f'      </div>\n'
        f'    </div>\n')

    # 转场：**不再整屏压暗**。压暗会把 K 线一起压掉，看着就是"画面闪了一下"。
    # 段与段之间只让立绘淡入淡出（enterCh + 收尾淡出），画面本身是硬切的——
    # 相邻两拍如果是同一张图，硬切看不出接缝；如果要换图，切换点本身就是内容。
    faders = []
    faders.append(f'tl.to("#fader",{{opacity:0.5,duration:0.4}},{max(0.0, total - 0.45):.2f});')

    head = f"""<!doctype html>
<html lang="zh-CN">
  <head>
    <meta charset="UTF-8" />
    <meta name="viewport" content="width=1920, height=1080" />
    <script src="assets/js/gsap.min.js"></script>
    <style>{CSS}</style>
  </head>
  <body>
    <div id="root" data-composition-id="main" data-start="0" data-duration="{total:.2f}"
         data-width="1920" data-height="1080">
    <div id="fader"></div>"""

    tail = f"""{persist_html}    </div>
    <script>
      window.__timelines = window.__timelines || {{}};
      const tl = gsap.timeline({{ paused: true }});
      function enterCh(sel, t) {{
        gsap.set(sel, {{ opacity: 0, y: 30 }});
        tl.to(sel, {{ opacity: 1, y: 0, duration: 0.45, ease: "power2.out" }}, t);
      }}
      function buildBars(id) {{
        const box = document.getElementById(id);
        let s = 12345;
        const rnd = () => {{ s = (s * 1103515245 + 12345) % 2147483648; return s / 2147483648; }};
        for (let i = 0; i < 22; i++) {{
          const d = document.createElement("div");
          const h = Math.round((26 + Math.pow(i / 22, 1.7) * 300) * (0.8 + rnd() * 0.45));
          d.dataset.h = h;
          d.style.cssText = "position:absolute;bottom:0;width:26px;background:#6ea8ff;" +
            "border-radius:2px 2px 0 0;height:0px;left:" + i * 39 + "px;opacity:0";
          box.appendChild(d);
        }}
      }}
      {chr(10).join("      " + a for a in anims)}
      {chr(10).join("      " + p for p in persist_js)}
      {chr(10).join("      " + f for f in faders)}
      window.__timelines["main"] = tl;
      tl.seek(0);
    </script>
  </body>
</html>
"""
    return head + "\n\n" + "\n\n".join(sections) + "\n\n" + "\n".join(audios) + "\n" + tail


if __name__ == "__main__":
    src = Path(sys.argv[1]) if len(sys.argv) > 1 else Path("script.json")
    out = Path(sys.argv[2]) if len(sys.argv) > 2 else src.parent / "index.html"
    script = json.loads(src.read_text(encoding="utf-8"))
    html = build(script)
    out.write_text(html, encoding="utf-8", newline="\n")
    print(f"built {out}  beats={len(script['beats'])} total={script['total']}s")
