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
    closes=[];highs=[];lows=[];opens=[]
    for b in bars[-120:]:
        closes.append(f(b.get('close',0.0)))
        highs.append(f(b.get('high',0.0)))
        lows.append(f(b.get('low',0.0)))
        opens.append(f(b.get('open',0.0)))
    if price<=0 and closes:price=closes[-1]
    if price<=0:price=1.0
    n=len(closes)
    def ma(a,p,offset=0):
        if len(a)<p+offset:return None
        end=len(a)-offset
        return sum(a[end-p:end])/p
    ma5=ma(closes,5)
    ma20=ma(closes,20)
    ma20_prev=ma(closes,20,5)
    atr=None
    if n>=15:
        trs=[]
        for k in range(n-14,n):
            h=highs[k];l=lows[k];pc=closes[k-1] if k>0 else closes[k]
            tr=max(h-l,abs(h-pc),abs(l-pc))
            trs.append(tr)
        atr=sum(trs)/len(trs)
    atr_pct=atr/price if atr and price>0 else 0.03
    if atr_pct<=0:atr_pct=0.03
    strong_up=False
    risk_off=False
    if n>=20 and ma20 is not None:
        slope_up=(ma20_prev is not None and ma20>ma20_prev*1.001)
        slope_down=(ma20_prev is not None and ma20<ma20_prev*0.999)
        if price>ma20 and ma5 is not None and ma5>ma20 and slope_up:
            if atr is None or price<=ma20+1.5*atr:
                strong_up=True
        if price<ma20 and ma5 is not None and ma5<ma20 and slope_down:
            risk_off=True
        if n>=6:
            drop=(closes[-6]-price)/price if price>0 else 0.0
            if drop>2.0*atr_pct and price<ma20:
                risk_off=True
    if session<=0:
        if n<20 or ma20 is None:return []
        orders=[]
        target=int(nav*0.15/(100.0*price))
        if target<0:target=0
        max_order=int(nav*0.05/(100.0*price))
        if max_order<1:max_order=1
        if max_order>5:max_order=5
        if risk_off:
            if lots>0 and sellable>0:
                rem=sellable
                for idx in range(3):
                    if rem<=0:break
                    q=rem
                    if q>max_order:q=max_order
                    if q>5:q=5
                    if q<=0:break
                    px=round(price*(0.999-0.001*idx),3)
                    if px<=0:px=round(price,3)
                    orders.append({'side':'sell','price':px,'lots':q,'note':'风险减仓：价%.3f<MA20%.3f，斜率向下'%(price,ma20)})
                    rem-=q
                if orders:return orders
            return []
        if strong_up and lots<target-2:
            need=target-lots
            cash_left=cash
            for idx in range(3):
                if need<=0:break
                q=need
                if q>max_order:q=max_order
                if q>5:q=5
                if q<=0:break
                px=round(price*(1.0-0.001*idx),3)
                if px<=0:px=round(price,3)
                aff=int(cash_left/(px*100.0*1.003)) if px>0 else 0
                if q>aff:q=aff
                if q<=0:break
                orders.append({'side':'buy','price':px,'lots':q,'note':'趋势建仓：价%.3f>MA20%.3f，目标%d手'%(price,ma20,target)})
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
    if pending>0 and savg>0:
        if pending>=2 and bought==0:
            drop=0.006;q=(pending+1)//2
        else:
            drop=0.012;q=pending
        if price<=savg*(1.0-drop):
            aff=int(cash/(price*100.0*1.003)) if price>0 else 0
            if q>aff:q=aff
            if q>0:
                bpx=price*1.001
                if bpx>=savg*0.999:bpx=savg*0.998
                bpx=round(bpx,3)
                return [{'side':'buy','price':bpx,'lots':q,'note':'回落买回：卖均%.3f，现价%.3f'%(savg,price)}]
    if pending>0 and savg>0 and ml<=15 and price<savg:
        q=pending
        aff=int(cash/(price*100.0*1.003)) if price>0 else 0
        if q>aff:q=aff
        if q>0:
            bpx=price*1.001
            if bpx>=savg:bpx=savg*0.999
            bpx=round(bpx,3)
            return [{'side':'buy','price':bpx,'lots':q,'note':'收盘前低于卖均买回：卖均%.3f，现价%.3f'%(savg,price)}]
    if ml>15 and sellable>0:
        if ma20 is not None and price>ma20:
            frac=0.5
        else:
            frac=0.8
        total=int(ly*frac)
        if total<1 and ly>0:total=1
        if total>ly:total=ly
        rem=total-sold
        if rem>sellable:rem=sellable
        if rem>0:
            if sold==0:
                nm=0.005;q=(rem+1)//2
            else:
                nm=0.012;q=rem
            if q>rem:q=rem
            if q>sellable:q=sellable
            if q<1:q=1
            if price>=topen*(1.0+nm) and price>=thigh*0.997:
                px=round(price*0.999,3)
                return [{'side':'sell','price':px,'lots':q,'note':'盘中冲高T卖：开盘%.3f，现价%.3f'%(topen,price)}]
    return []
