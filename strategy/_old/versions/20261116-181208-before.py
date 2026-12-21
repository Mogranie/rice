def decide(bars, acct):
    if not bars:
        return []
    closes = [float(b['close']) for b in bars]
    highs = [float(b['high']) for b in bars]
    lows = [float(b['low']) for b in bars]
    n = len(closes)
    close = closes[-1]
    acct_close = acct.get('close', acct.get('last_price', close))
    try:
        close_ref = float(acct_close)
    except:
        close_ref = close

    def sma(seq, k):
        if not seq:
            return 0.0
        k2 = min(k, len(seq))
        return sum(seq[-k2:]) / float(k2)

    ma5 = sma(closes, 5)
    ma20 = sma(closes, 20)

    trs = []
    start = max(1, n - 14)
    for i in range(start, n):
        prev = closes[i - 1]
        tr = max(highs[i] - lows[i], abs(highs[i] - prev), abs(lows[i] - prev))
        trs.append(tr)
    atr = sum(trs) / float(len(trs)) if trs else close * 0.03
    if atr <= 0:
        atr = close * 0.03

    ret1 = close / closes[-2] - 1.0 if n >= 2 and closes[-2] > 0 else 0.0
    ret3 = close / closes[-4] - 1.0 if n >= 4 and closes[-4] > 0 else 0.0

    risk_off = False
    if n >= 20 and close < ma20 and ma5 < ma20:
        risk_off = True
    if ret3 <= -0.05 or ret1 <= -0.025:
        risk_off = True

    hot = ma5 > 0 and close > ma5 * 1.06

    cash = float(acct.get('cash', 0.0))
    lots = int(acct.get('lots', 0))
    nav = float(acct.get('nav', cash + lots * close_ref))
    if nav <= 0:
        nav = cash + lots * close_ref
    avg_cost = float(acct.get('avg_cost', 0.0) or 0.0)
    sellable = acct.get('sellable', lots)
    try:
        sellable = int(sellable)
    except:
        sellable = lots
    sellable = max(0, min(lots, sellable))

    orders = []

    # ── 断粮兜底（2026-11-06 定的硬规则，压过一切）──
    # 现金不够付下一期的开销了，就把一手按跌停价挂出去换钱。
    # 科创板 ETF 涨跌幅限制是 **20%**（不是 10%，588000 自己就涨停过），
    # 所以跌停价 = 昨收 × 0.8；挂在那儿基本必定成交，钱到账够撑很久。
    # 这时候不该再试错、不该再等位置——先活着，别的都是后话。
    if cash < 2.0:
        if sellable > 0:
            floor_px = max(0.001, round(close_ref * 0.8, 3))
            return [{'side': 'sell', 'price': floor_px, 'lots': 1,
                     'note': '现金不够付开销量了，跌停价挂一手换钱'}]
        return []

    if sellable > 0:
        profit = (close_ref / avg_cost - 1.0) if avg_cost > 0 else 0.0
        if avg_cost > 0 and close_ref < avg_cost * 0.93:
            sell_price = close_ref * 0.98
            sell_price = max(0.001, round(sell_price, 3))
            orders.append({'side': 'sell', 'price': sell_price, 'lots': sellable, 'note': '跌破成本7%一次减到安全仓位'})
        elif profit >= 0.06:
            sell_price = max(avg_cost * 1.03, close_ref - 0.5 * atr)
            sell_price = min(sell_price, close_ref * 0.995)
            sell_price = max(0.001, round(sell_price, 3))
            qty = min(sellable, 1)
            orders.append({'side': 'sell', 'price': sell_price, 'lots': qty, 'note': '有盈利先减一手，卖价留在可成交的ATR缓冲内'})

    allow_buy = (n >= 20) and (not risk_off) and (not hot) and cash > 0 and nav > 0
    if allow_buy and len(orders) < 3:
        max_single = nav * 0.05
        max_total = nav * 0.15
        used_amt = 0.0

        p1 = min(close_ref - 0.6 * atr, close_ref * 0.985)
        p2 = min(close_ref - 1.2 * atr, p1 * 0.985)

        def lots_for(price):
            if price <= 0:
                return 0
            by_single = int(max_single / (price * 100.0))
            by_total = int((max_total - used_amt) / (price * 100.0))
            by_cash = int((cash - used_amt) / (price * 100.0))
            return max(0, min(3, by_single, by_total, by_cash))

        l1 = lots_for(p1)
        if l1 > 0:
            amt = p1 * 100.0 * l1
            if amt <= max_single and used_amt + amt <= max_total and amt <= cash:
                orders.append({'side': 'buy', 'price': round(p1, 3), 'lots': l1, 'note': '回踩0.6ATR小仓试错，不追高'})
                used_amt += amt

        l2 = lots_for(p2)
        if l2 > 0 and len(orders) < 3:
            amt = p2 * 100.0 * l2
            if amt <= max_single and used_amt + amt <= max_total and amt <= cash:
                orders.append({'side': 'buy', 'price': round(p2, 3), 'lots': l2, 'note': '回踩1.2ATR再试错，不接飞刀'})

    return orders[:3]
