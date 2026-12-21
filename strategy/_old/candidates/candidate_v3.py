def decide(bars, acct):
    def f(x,d=0.0):
        try:return float(x)
        except:return d
    def i(x,d=0):
        try:return int(float(x))
        except:return d
    acct=acct or {}
    bars=bars or []
    cash=f(acct.get('cash',0.0))
    lots=max(0,i(acct.get('lots',0)))
    price=f(acct.get('close',acct.get('last_price',0.0)))
    nav=f(acct.get('nav',0.0))
    if nav<=0:nav=cash+lots*100.0*(price if price>0 else 1.0)
    ly=max(0,i(acct.get('lots_yesterday',lots)))
    sold=max(0,i(acct.get('sold_today',0)))
    bought=max(0,i(acct.get('bought_today',0)))
    savg=f(acct.get('sold_avg_today',0.0))
    sellable=i(acct.get('sellable',max(0,ly-sold)))
    if sellable<0:sellable=0
    if sellable>lots:sellable=lots
    clock=acct.get('clock') or {}
    session=i(clock.get('session',0))
    ml=i(clock.get('minutes_left',0))
    intra=acct.get('intraday') or []
    closes=[];highs=[];lows=[]
    for b in bars[-120:]:
        closes.append(f(b.get('close',0.0)))
        highs.append(f(b.get('high',0.0)))
        lows.append(f(b.get('low',0.0)))
    if price<=0 and closes:price=closes[-1]
    if price<=0:price=1.0
    def ma(a,p):
        if len(a)<p:return None
        return sum(a[-p:])/p
    ma5=ma(closes,5)
    ma20=ma(closes,20)
    atr=None
    if len(closes)>=15:
        trs=[]
        for k in range(len(closes)-14,len(closes)):
            h=highs[k];l=lows[k];pc=closes[k-1] if k>0 else closes[k]
            tr=max(h-l,abs(h-pc),abs(l-pc))
            trs.append(tr)
        atr=sum(trs)/len(trs)
    ap=atr/price if atr and price>0 else 0.03
    if ap<=0:ap=0.03
    trend=-1
    if ma5 is not None and ma20 is not None:
        if price>ma20 and ma5>ma20:trend=2
        elif price>ma20:trend=1
        elif price>ma5:trend=0
        else:trend=-1
    elif ma5 is not None:
        trend=0 if price>ma5 else -1
    else:
        trend=0
    if trend==2:expo=0.15
    elif trend==1:expo=0.08
    else:expo=0.0
    if ap>0.05:expo=expo*0.6
    elif ap>0.04:expo=expo*0.8
    target=int(nav*expo/(100.0*price))
    if target<0:target=0
    if len(closes)<20:target=0
    mpo=int(nav*0.05/(100.0*price))
    if mpo<1:mpo=1
    if session<=0:
        orders=[]
        if lots>target and sellable>0:
            left=lots-target
            if left>sellable:left=sellable
            for idx in range(3):
                if left<=0:break
                q=left
                if q>mpo:q=mpo
                if q<=0:break
                px=round(price*(0.999-0.001*idx),3)
                if px<=0:px=round(price,3)
                orders.append({'side':'sell','price':px,'lots':q,'note':'盘前减仓：目标%d手，现%d手'%(target,lots)})
                left-=q
            if orders:return orders
        if lots<target:
            need=target-lots
            cash_left=cash
            for idx in range(3):
                if need<=0:break
                px=price*(0.998-0.001*idx)
                if ma5 is not None and price>ma5*1.03:
                    px=ma5*1.005
                q=need
                if q>mpo:q=mpo
                aff=int(cash_left/(px*100.0*1.003))
                if aff<0:aff=0
                if q>aff:q=aff
                if q<=0:break
                px=round(px,3)
                orders.append({'side':'buy','price':px,'lots':q,'note':'盘前回踩建仓：趋势%d，目标%d手'%(trend,target)})
                cash_left-=q*100.0*px*1.003
                need-=q
            if orders:return orders
        return []
    topen=price;thigh=price;tlow=price
    if intra:
        topen=f(intra[0].get('o',intra[0].get('c',price)))
        for x in intra:
            hh=f(x.get('h',x.get('c',price)))
            ll=f(x.get('l',x.get('c',price)))
            if hh>thigh:thigh=hh
            if ll<tlow:tlow=ll
        price=f(intra[-1].get('c',price))
    elif bars:
        lb=bars[-1]
        topen=f(lb.get('open',price))
        thigh=f(lb.get('high',price))
        tlow=f(lb.get('low',price))
    price=f(acct.get('close',acct.get('last_price',price)))
    if price<=0:price=closes[-1] if closes else 1.0
    if price>thigh:thigh=price
    if price<tlow:tlow=price
    if topen<=0:topen=price
    pending=sold-bought
    if pending<0:pending=0
    if pending>0 and savg>0 and trend>=1:
        room=target-lots
        if room>0:
            trig=0.006
            if ml<=20:trig=0.001
            if price<=savg*(1.0-trig) or (ml<=20 and price<=savg*1.001):
                q_total=pending
                if q_total>room:q_total=room
                orders=[]
                left=q_total
                cash_left=cash
                for idx in range(3):
                    if left<=0:break
                    q=left
                    if q>mpo:q=mpo
                    aff=int(cash_left/(price*100.0*1.003))
                    if aff<0:aff=0
                    if q>aff:q=aff
                    if q<=0:break
                    px=price*1.002
                    cap=savg*0.999
                    if px>cap:px=cap
                    px=round(px,3)
                    if savg>0 and px>=savg:px=round(savg-0.001,3)
                    if px<=0:break
                    orders.append({'side':'buy','price':px,'lots':q,'note':'低于卖均买回：卖均%.3f，现价%.3f'%(savg,price)})
                    cash_left-=q*100.0*px*1.003
                    left-=q
                if orders:return orders
    if sold==0 and pending==0 and sellable>0 and trend>=1 and ml>20 and lots>=target and target>0:
        trig=0.007
        if ap>0.04:trig=0.009
        if price>=topen*(1.0+trig) and price>=thigh*0.998:
            keep=1
            if lots-keep<1:keep=lots
            q_total=sellable
            if q_total>lots-keep:q_total=lots-keep
            max_total=int(nav*0.15/(100.0*price))
            if max_total<1:max_total=1
            if q_total>max_total:q_total=max_total
            if q_total>0:
                orders=[]
                left=q_total
                for idx in range(3):
                    if left<=0:break
                    q=left
                    if q>mpo:q=mpo
                    if q<=0:break
                    px=round(price*(0.998-0.001*idx),3)
                    orders.append({'side':'sell','price':px,'lots':q,'note':'盘中T卖：开%.3f，现%.3f，趋势%d'%(topen,price,trend)})
                    left-=q
                if orders:return orders
    return []
