def decide(bars, acct):
    # 参数：都能从账上核。目标每天净值0.1%，双边最低佣金0.2元。
    TARGET_DAILY = 0.001
    COMMISSION_MIN = 0.20
    SELL_DAY_GAIN = 0.015
    MIN_SELL_GAP = 0.028
    TAIL_MINUTES = 15
    POS_MAX_NAV = 0.05
    TREND_UP_RATIO = 1.005

    session = 1
    minutes_left = 0
    clock = acct.get('clock', {})
    if isinstance(clock, dict):
        session = clock.get('session', 1)
        minutes_left = clock.get('minutes_left', 0)

    cur = acct.get('close', 0)
    if cur is None or cur <= 0:
        return []

    # 先撤掉还挂着的工作单，本轮按最新价格和状态重挂。
    out = []
    for o in acct.get('open_orders', []):
        if isinstance(o, dict) and 'id' in o:
            out.append({'cancel': o['id']})

    closes = []
    for b in bars:
        c = b.get('close', 0) if isinstance(b, dict) else 0
        if c and c > 0:
            closes.append(c)
    if len(closes) >= 5:
        ma5 = sum(closes[-5:]) / 5.0
    else:
        ma5 = cur
    if len(closes) >= 20:
        ma20 = sum(closes[-20:]) / 20.0
    else:
        ma20 = ma5

    prev_close = cur
    if len(bars) >= 2 and isinstance(bars[-2], dict):
        prev_close = bars[-2].get('close', cur)

    intraday = acct.get('intraday', [])
    today_open = cur
    today_high = cur
    today_low = cur
    if isinstance(intraday, list) and len(intraday) > 0:
        first = intraday[0]
        if isinstance(first, dict):
            today_open = first.get('o', cur)
        hs = []
        ls = []
        for x in intraday:
            if isinstance(x, dict):
                if 'h' in x:
                    hs.append(x['h'])
                if 'l' in x:
                    ls.append(x['l'])
        if hs:
            today_high = max(hs)
        if ls:
            today_low = min(ls)

    lots = acct.get('lots', 0)
    sellable = acct.get('sellable', 0)
    sold_today = acct.get('sold_today', 0)
    bought_today = acct.get('bought_today', 0)
    sold_avg = acct.get('sold_avg_today', 0.0)
    cash = acct.get('cash', 0.0)
    nav = acct.get('nav', cash + lots * cur * 100.0)
    avg_cost = acct.get('avg_cost', cur)
    if nav <= 0:
        nav = cash + lots * cur * 100.0

    # 盘前：不猜日内，只挂一档。空头/震荡时挂高于昨收的卖单，等冲高做T。
    if session == 0:
        if lots > 0 and sellable > 0 and ma5 <= ma20 * TREND_UP_RATIO:
            buy_back_price = prev_close
            max_buy_lots = int((nav * POS_MAX_NAV) / max(0.001, buy_back_price * 100.0))
            lots_to_sell = min(sellable, lots, max_buy_lots)
            if lots_to_sell > 0:
                need = nav * TARGET_DAILY + COMMISSION_MIN
                gap = need / (lots_to_sell * 100.0)
                if gap < MIN_SELL_GAP:
                    gap = MIN_SELL_GAP
                price = round(prev_close + gap, 3)
                out.append({'side': 'sell', 'lots': lots_to_sell, 'price': price})
                return out
        if lots == 0 and ma5 > ma20 * TREND_UP_RATIO:
            price = round(min(cur, ma5 * 0.99), 3)
            max_lots = int((nav * POS_MAX_NAV) / max(0.001, price * 100.0))
            max_lots = min(max_lots, int(cash / max(0.001, price * 100.0)))
            if max_lots > 0:
                out.append({'side': 'buy', 'lots': max_lots, 'price': price})
                return out
        return out

    day_gain = cur / prev_close - 1.0 if prev_close > 0 else 0.0
    trend_up = ma5 > ma20 * TREND_UP_RATIO

    # 1) 还没卖：只在空头/震荡里，日内涨幅达标且不卖在低点，才找能做T的手数。
    if sold_today == 0 and lots > 0 and sellable > 0 and not trend_up:
        mid = (today_high + today_low) / 2.0
        if day_gain >= SELL_DAY_GAIN and cur >= mid:
            max_lots = min(sellable, lots)
            chosen = 0
            for n in range(max_lots, 0, -1):
                need = nav * TARGET_DAILY + COMMISSION_MIN
                gap = need / (n * 100.0)
                if gap < MIN_SELL_GAP:
                    gap = MIN_SELL_GAP
                buy_price = cur - gap
                if buy_price <= 0:
                    continue
                if n * 100.0 * buy_price <= nav * POS_MAX_NAV * 1.001:
                    chosen = n
                    break
            if chosen > 0:
                out.append({'side': 'sell', 'lots': chosen, 'price': round(cur, 3)})
                return out

    # 2) 已卖出：只有买回价低于卖出均价足够多才买回，保证扣佣金后仍是正T。
    if sold_today > 0 and sold_avg > 0 and bought_today < sold_today:
        remaining = sold_today - bought_today
        max_by_cash = int(cash / max(0.001, cur * 100.0))
        lots_to_buy = min(remaining, max_by_cash)
        if lots_to_buy > 0:
            need = nav * TARGET_DAILY + COMMISSION_MIN
            gap = need / (lots_to_buy * 100.0)
            if gap < MIN_SELL_GAP:
                gap = MIN_SELL_GAP
            target = sold_avg - gap
            if lots_to_buy * 100.0 * target > nav * POS_MAX_NAV * 1.001:
                lots_to_buy = int((nav * POS_MAX_NAV) / max(0.001, target * 100.0))
                if lots_to_buy > remaining:
                    lots_to_buy = remaining
            if lots_to_buy > 0:
                if cur <= target:
                    if minutes_left <= TAIL_MINUTES:
                        out.append({'side': 'buy', 'lots': lots_to_buy, 'type': 'market'})
                    else:
                        out.append({'side': 'buy', 'lots': lots_to_buy, 'price': round(cur, 3)})
                    return out
                else:
                    if minutes_left > TAIL_MINUTES:
                        out.append({'side': 'buy', 'lots': lots_to_buy, 'price': round(target, 3)})
                        return out
                    if cur <= sold_avg - 0.005:
                        out.append({'side': 'buy', 'lots': lots_to_buy, 'type': 'market'})
                        return out

    # 3) 空仓时，只在多头趋势回踩时买一档，不追高。
    if lots == 0 and sold_today == 0 and ma5 > ma20 * TREND_UP_RATIO:
        if cur <= ma5 * 1.01:
            price = round(cur, 3)
            max_lots = int((nav * POS_MAX_NAV) / max(0.001, price * 100.0))
            max_lots = min(max_lots, int(cash / max(0.001, price * 100.0)))
            if max_lots > 0:
                out.append({'side': 'buy', 'lots': max_lots, 'price': price})
                return out

    return out
