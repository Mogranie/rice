"""把成交一一配到挂单上。

同一个方向可能有好几张单，而成交是一笔一笔的：随手按方向 next() 会把同一笔
成交塞给好几张单，画面上就变成"三档全成交、全落在同一个价"。这个 bug 在
run_daily 和 make_script 里各出现过一次，所以抽出来共用。
"""


def pair_orders(plan_orders, fills):
    """返回 [(order, fill|None)]，一笔成交只被认领一次。

    plan_orders: [{"price","lots","side"}]
    fills:       [{"side","price",...}]（按时间升序）
    """
    used, out = set(), []
    for o in plan_orders or []:
        hit = None
        for i, f in enumerate(fills or []):
            if i in used or f.get("side") != o.get("side"):
                continue
            hit = f
            used.add(i)
            break
        out.append((o, hit))
    return out
