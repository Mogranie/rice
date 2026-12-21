def decide(bars, acct):
    TARGET_DAILY = 0.001
    COMMISSION_MIN = 0.20
    SELL_DAY_GAIN = 0.012
    MIN_T_GAP = 0.008
    TAIL_MINUTES = 15
    POS_MAX_NAV = 0.25
    TREND_UP_RATIO = 1.005
    MIN_HISTORY = 20
    CHASE_BACK_RATIO = 0.010

    session = 1
    minutes_left = 0
    clock = acct.get('clock', {})
    if isinstance(clock, dict):
        session = clock.get('session', 1)
        minutes_left = clock.get('minutes_left', 0)

    cur = acct.get('close', 0)
    if cur is None or cur <= 0:
        return []

    open_orders = acct.get('open_orders', [])
    if not isinstance(open_orders, list):
        open_orders = []

    def reconcile(desired):
        acts = []
        kept = False
        for o in open_orders:
            if not isinstance(o, dict) or 'id' not in o:
                continue
            keep = False
            if desired is not None and not kept:
                if o.get('side') == desired.get('side'):
                    try:
                        olots = int(o.get('lots', 0))
                        dlots = int(desired.get('lots', 0))
                    except Exception:
                        olots = -1
                        dlots = -2
                    if olots == dlots:
                        if desired.get('type') == 'market':
                            keep = False
                        else:
                            op = o.get('price', None)
                            dp = desired.get('price', None)
                            if op is not None and dp is not None:
                                if abs(float(op) - float(dp)) <= 0.0006:
                                    keep = True
            if keep:
                kept = True
            else:
                acts.append({'cancel': o['id']})
        if desired is not None and not kept:
            acts.append(desired)
        return acts

    closes = []
    for b in bars:
        c = b.get('close', 0) if isinstance(b, dict) else 0
        if c and c > 0:
            closes.append(c)

    ma5 = cur
    ma20 = cur
    trend_up = False
    if len(closes) >= MIN_HISTORY:
        ma5 = sum(closes[-5:]) / 5.0
        ma20 = sum(closes[-20:]) / 20.0
        trend_up = ma5 > ma20 * TREND_UP_RATIO

    prev_close = cur
    if len(bars) >= 2 and isinstance(bars[-2], dict):
        prev_close = bars[-2].get('close', cur)
    if prev_close is None or prev_close <= 0:
        prev_close = cur

    intraday = acct.get('intraday', [])
    today_high = cur
    today_low = cur
    if isinstance(intraday, list) and len(intraday) > 0:
        hs = []
        ls = []
        for x in intraday:
            if isinstance(x, dict):
                if 'h' in x and x['h'] is not None:
                    hs.append(x['h'])
                if 'l' in x and x['l'] is not None:
                    ls.append(x['l'])
        if hs:
            today_high = max(hs)
        if ls:
            today_low = min(ls)

    lots = acct.get('lots', 0)
    if lots is None:
        lots = 0
    sold_today = acct.get('sold_today', 0)
    if sold_today is None:
        sold_today = 0
    bought_today = acct.get('bought_today', 0)
    if bought_today is None:
        bought_today = 0
    sellable = acct.get('sellable', None)
    if sellable is None or sellable < 0:
        sellable = int(acct.get('lots_yesterday', lots)) - int(sold_today)
        if sellable < 0:
            sellable = 0
    sold_avg = acct.get('sold_avg_today', 0.0)
    if (sold_avg is None or sold_avg <= 0) and sold_today > 0:
        sold_amt = acct.get('sold_amt_today', 0.0)
        if sold_amt and sold_amt > 0:
            sold_avg = sold_amt / (sold_today * 100.0)
    if sold_avg is None:
        sold_avg = 0.0
    cash = acct.get('cash', 0.0)
    if cash is None:
        cash = 0.0
    nav = acct.get('nav', cash + lots * cur * 100.0)
    if nav is None or nav <= 0:
        nav = cash + lots * cur * 100.0
    if nav <= 0:
        nav = 1.0

    if sold_today > bought_today and sold_avg > 0:
        remaining = sold_today - bought_today
        max_by_cash = int(cash / max(0.001, cur * 100.0))
        buy_lots = remaining
        if buy_lots > max_by_cash:
            buy_lots = max_by_cash
        if buy_lots > 0:
            need = nav * TARGET_DAILY + COMMISSION_MIN
            gap = need / max(1.0, buy_lots * 100.0)
            if gap < MIN_T_GAP:
                gap = MIN_T_GAP
            target = sold_avg - gap
            if target < 0.001:
                target = 0.001
            chase = sold_avg * (1.0 + CHASE_BACK_RATIO)
            if minutes_left <= TAIL_MINUTES or cur >= chase:
                return reconcile({'side': 'buy', 'lots': buy_lots, 'type': 'market'})
            return reconcile({'side': 'buy', 'lots': buy_lots, 'price': round(target, 3)})
        return reconcile(None)

    target_lots = 0
    if trend_up:
        target_lots = int((nav * POS_MAX_NAV) / max(0.001, cur * 100.0))
        if target_lots < 0:
            target_lots = 0
        max_by_cash = int(cash / max(0.001, cur * 100.0))
        if target_lots > lots + max_by_cash:
            target_lots = lots + max_by_cash

    if session == 0:
        desired = None
        if not trend_up:
            if lots > 0 and sellable > 0:
                sell_lots = sellable
                if sell_lots > lots:
                    sell_lots = lots
                if sell_lots > 0:
                    desired = {'side': 'sell', 'lots': sell_lots, 'type': 'market'}
        else:
            if target_lots > lots and cur <= ma5 * 1.01:
                buy_lots = target_lots - lots
                max_by_cash = int(cash / max(0.001, cur * 100.0))
                if buy_lots > max_by_cash:
                    buy_lots = max_by_cash
                if buy_lots > 0:
                    desired = {'side': 'buy', 'lots': buy_lots, 'price': round(cur, 3)}
        return reconcile(desired)

    if not trend_up:
        desired = None
        if lots > 0 and sellable > 0:
            sell_lots = sellable
            if sell_lots > lots:
                sell_lots = lots
            if sell_lots > 0:
                desired = {'side': 'sell', 'lots': sell_lots, 'type': 'market'}
        return reconcile(desired)

    if sold_today == 0 and lots < target_lots and cur <= ma5 * 1.01:
        buy_lots = target_lots - lots
        max_by_cash = int(cash / max(0.001, cur * 100.0))
        if buy_lots > max_by_cash:
            buy_lots = max_by_cash
        if buy_lots > 0:
            return reconcile({'side': 'buy', 'lots': buy_lots, 'price': round(cur, 3)})

    if sold_today == 0 and sellable > 0:
        day_gain = cur / prev_close - 1.0 if prev_close > 0 else 0.0
        mid = (today_high + today_low) / 2.0
        if day_gain >= SELL_DAY_GAIN and cur >= mid:
            sell_lots = sellable // 2
            if sell_lots > lots:
                sell_lots = lots
            if sell_lots > 0:
                return reconcile({'side': 'sell', 'lots': sell_lots, 'price': round(cur, 3)})

    return reconcile(None)
