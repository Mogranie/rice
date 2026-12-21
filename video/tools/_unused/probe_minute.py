"""探测分钟线数据源（东财在本机被代理断开）。"""

import traceback


def try_sina(period):
    import akshare as ak
    df = ak.stock_zh_a_minute(symbol="sh588000", period=period, adjust="")
    return df.shape, list(df.columns), df.iloc[0].to_dict(), df.iloc[-1].to_dict()


def try_bao(freq):
    import baostock as bs
    bs.login()
    rs = bs.query_history_k_data_plus(
        "sh.588000", "time,open,high,low,close,volume",
        start_date="2026-11-03", end_date="2026-11-03", frequency=freq)
    rows = []
    while rs.error_code == "0" and rs.next():
        rows.append(rs.get_row_data())
    bs.logout()
    return len(rows), rows[:2], rows[-2:] if rows else []


for p in ("1", "5"):
    try:
        shape, cols, first, last = try_sina(p)
        print(f"OK    sina-{p}min  shape={shape} cols={cols}")
        print(f"      first={first}")
        print(f"      last ={last}")
    except Exception as e:
        print(f"FAIL  sina-{p}min  {type(e).__name__}: {str(e)[:90]}")

for f in ("5", "15"):
    try:
        n, head, tail = try_bao(f)
        print(f"OK    baostock-{f}min  rows={n}")
        print(f"      head={head}")
        print(f"      tail={tail}")
    except Exception as e:
        print(f"FAIL  baostock-{f}min  {type(e).__name__}: {str(e)[:90]}")
