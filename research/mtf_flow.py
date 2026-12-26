"""Public trades vs candle behaviour. Exposure, ownership and order identity are separate."""
import numpy as np
import pandas as pd
from research.mtf_study import M,CUT,START,END,LATER,SPLITS,lag,roll,summarize,zone
from research.mtf_diagnostics import forward

LARGE={'BTCUSDT','ETHUSDT','SOLUSDT'}
def holder_pct(units,supply):
    if not np.isfinite([units,supply]).all() or supply<=0 or units<0 or units>supply: raise ValueError('inconsistent quantities')
    return 100*units/supply

def thresholds(turn,major):
    """Dollar notional only. Turnover must be known before the event."""
    turn=np.asarray(turn,dtype=float)
    if not np.isfinite(turn).all() or np.any(turn<=0): raise ValueError("No turnover")
    fixed=np.where(major,100000.,10000.)
    return {'raw':(.0005*turn,.002*turn),'fixed':(fixed,5*fixed),
            'bounded':(np.clip(.0005*turn,fixed/10,fixed),np.clip(.002*turn,fixed/2,5*fixed))}

def tier(value,major):
    k=10 if major else 1
    return ('RETAIL' if value<1000*k else 'DOLPHIN' if value<10000*k else
            'SHARK' if value<=50000*k else 'WHALE')

def prior_turnover(data,tech):
    right=tech[['symbol','recordedMs','turnover24h']].sort_values('recordedMs')
    return pd.merge_asof(data.sort_values('openMs'),right,by='symbol',left_on='openMs',
        right_on='recordedMs',direction='backward',allow_exact_matches=False,tolerance=10*M)

def source_rows(cache,tech):
    d=pd.read_pickle(cache/'micro.pkl')
    x=pd.read_pickle(cache/'1m.pkl')[['s','t','q','r']].rename(columns={'s':'symbol','t':'closeMs'})
    f=d.merge(x,on=['symbol','closeMs'],validate='one_to_one')
    f['openMs']=f.closeMs+1-M
    f=prior_turnover(f,tech)
    f['major']=f.symbol.isin(LARGE)
    f['group']=np.select([f.major,f.turnover24h<2e6,f.turnover24h<20e6],['BTC_ETH_SOL','ALT_LT2M','ALT_2_20M'],'ALT_GE20M')
    f['timeok']=(f.observedMs>f.closeMs)&(f.observedMs<=f.closeMs+M)&(f.observedMs<=SPLITS['OFFICE'][1])&(f.r<=f.closeMs+M)
    f['sizeok']=(f.q>0)&((f.q-f.tradeQuote).abs()<=.02*f.q)
    f['valid']=f.timeok&f.sizeok&f.buy.notna()&f.sell.notna()&(f.turnover24h>0)&(f.openMs>=START)
    return f

def micro_stats(cache,tech,syms,x,paths):
    f=source_rows(cache,tech)
    base=dict(cryptoMicro=len(f),storedMax=int(f.buy.notna().sum()),alignedQuote2pct=int(f.sizeok.sum()),
              eligible=int(f.valid.sum()),coverageCoins=int(f.loc[f.valid,'symbol'].nunique()))
    z=f[f.valid].copy()
    z['amt']=np.maximum(z.buy,z.sell)
    z['side']=np.sign(z.buy-z.sell).astype(int)
    z['k']=np.searchsorted(syms,z.symbol)
    z['j']=np.searchsorted(x.t,z.closeMs)
    z['flowSign']=np.sign(z.cvdQuote)
    records=[];performance=[];examples=[]
    for name,(sh,wh) in thresholds(z.turnover24h,z.major).items():
        z['sh']=sh;z['wh']=wh
        z['shark']=z.amt>=z.sh
        z['whale']=z.amt>z.wh if name=='fixed' else z.amt>=z.wh
        for group,r in z.groupby('group'):
            records.append(dict(schema=name,turnover=group,n=len(r),symbols=r.symbol.nunique(),
                shark_min_usdt=r.sh.median(),whale_min_usdt=r.wh.median(),
                shark_only=int((r.shark&~r.whale).sum()),whale=int(r.whale.sum()),
                shark_plus_pct=100*r.shark.mean(),whale_pct=100*r.whale.mean()))
            for sign in (1,-1):
                for tag,flag in [('SHARK_PLUS',r.shark),('WHALE',r.whale),('BASE',r.amt>0)]:
                    if name!='bounded' and tag=='BASE':continue
                    sel=r[flag&(r.side==sign)]
                    mask=np.zeros_like(x.c,bool)
                    mask[sel.k,sel.j]=True
                    performance.append(dict(schema=name,turnover=group,signal=tag,side='BUY' if sign==1 else 'SELL',
                        **summarize(mask,paths[sign],1,x,'OFFICE')))
        if name=='bounded':
            for group,r in z.groupby('group'):
                for side in (1,-1):
                    for row in r[r.side==side].nlargest(3,'amt').itertuples():
                        examples.append(dict(symbol=row.symbol,openMs=row.openMs,group=group,side='BUY' if side==1 else 'SELL',
                            max_agg_usdt=row.amt,quote_24h=row.turnover24h,ratio_pct=100*row.amt/row.turnover24h,
                            nominal=tier(row.amt,row.major),net_aggressive=row.cvdQuote,spread_pct=row.spreadPct,
                            label='WHALE' if row.whale else 'SHARK' if row.shark else 'BELOW'))
    tfstats=[]
    for m in [1,5,15,60]:
        if m==1:
            g=z[['symbol','openMs','buy','sell','shark','whale','cvdQuote']].copy()
            g['valid']=1
        else:
            g=z.assign(bucket=z.openMs//(M*m)*M*m).groupby(['symbol','bucket']).agg(
                valid=('buy','size'),buy=('buy','max'),sell=('sell','max'),shark=('shark','max'),whale=('whale','max'),cvdQuote=('cvdQuote','sum')).reset_index().rename(columns={'bucket':'openMs'})
        for mincov in [1.,.8] if m>1 else [1.]:
            a=g[(g.valid>=m*mincov)&(g.openMs>=START)&(g.openMs+m*M<=SPLITS['OFFICE'][1])]
            top=a[a.whale]
            tfstats.append(dict(tf=m,coverage=mincov,symbols=a.symbol.nunique(),buckets=len(a),shark_plus=int(a.shark.sum()),
                whale=int(a.whale.sum()),max_buy=a.buy.max(),max_sell=a.sell.max(),whale_netbuy=int((top.cvdQuote>0).sum()),
                whale_netsell=int((top.cvdQuote<0).sum())))
    for row in examples:
        i=np.searchsorted(syms,row['symbol'])
        j=np.searchsorted(x.t,row['openMs']+M-1)
        row['bar_pct']=x.ret[i,j]
        row['time_wib']=pd.Timestamp(row['openMs'],unit='ms',tz='UTC').tz_convert('Asia/Jakarta').isoformat()
        for h in (5,15,60):
            if j+h+1<len(x.t) and np.max(x.r[i,j+2:j+h+2])<=SPLITS['OFFICE'][1]:
                row['price_'+str(h)+'m_pct']=100*(x.c[i,j+h+1]/x.o[i,j+2]-1)
    return dict(coverage=pd.DataFrame([base]),thresholds=pd.DataFrame(records),threshold_performance=pd.DataFrame(performance),
                flow_windows=pd.DataFrame(tfstats),large_examples=pd.DataFrame(examples))

def clusters(t,p,qty,sign,sh,wh,window=2000,maxbps=10,mintrades=5):
    """Nonoverlapping bursts. One side, >=2 prices, >=5 aggregate messages, no bridge across long gaps."""
    res=[];start=0
    while start<len(t):
        end=start+1
        lo=hi=p[start]
        while end<len(t) and t[end]-t[start]<=window and sign[end]==sign[start] and t[end]-t[end-1]<=500:
            if 10000*(max(hi,p[end])/min(lo,p[end])-1)>maxbps: break
            lo,hi=min(lo,p[end]),max(hi,p[end])
            end+=1
        if end-start>=mintrades and hi>lo:
            v=qty[start:end]
            total=v.sum()
            if total>=sh[start] and v.max()<.60*total:
                res.append((int(t[start]),int(t[end-1]),int(sign[start]),end-start,total,v.max(),total>=wh[start],v.max()<sh[start],10000*(hi/lo-1)))
        start=end
    return res

def scheduled(t,values,sign):
    """Descriptive screen only, no identification of a parent order."""
    candidates=0
    for s in (1,-1):
        bins=np.floor(np.log(values)/np.log(1.05))
        for k in np.unique(bins[sign==s]):
            series=t[(bins==k)&(sign==s)]
            if len(series)<16 or np.ptp(series)<900000:continue
            gaps=np.diff(series)
            med=np.median(gaps)
            candidates+=int(2000<=med<=60000 and np.mean(np.abs(gaps-med)<=.2*med)>=.8)
    return candidates

def tape_stats(tape,cache,tech):
    allk=pd.read_pickle(cache/'1m.pkl')
    report=[];bursts=[]
    for path in sorted(tape.glob('*.csv')):
        s=path.stem
        d=pd.read_csv(path,names=['id','openMs','p','q','sell'])
        if not d.openMs.between(1797854400000,1797855599999).all() or not d.sell.isin([0,1]).all():raise ValueError('invalid tape')
        if d.id.duplicated().any() or not d.id.diff().dropna().eq(1).all() or not d.openMs.is_monotonic_increasing:
            raise ValueError("Tape sequence gap "+s)
        d['symbol']=s
        d=prior_turnover(d,tech)
        amount=d.p.to_numpy()*d.q.to_numpy()
        side=np.where(d.sell.to_numpy()==1,-1,1)
        times=d.openMs.to_numpy()
        expected=allk.loc[(allk.s==s)&allk.t.between(1797854400000,1797855599999),'q'].sum()
        if expected<=0 or abs(amount.sum()/expected-1)>.001:raise ValueError("Incomplete tape "+s)
        if d.turnover24h.isna().any():raise ValueError('missing prior volume '+s)
        row=dict(symbol=s,messages=len(d),turnover=amount.sum(),kline_quote=expected,twap_screen=scheduled(times,amount,side))
        for tag in ['RETAIL','DOLPHIN','SHARK','WHALE']:
            row[tag]=sum(tier(v,s in LARGE)==tag for v in amount)
        for name,(sh,wh) in thresholds(d.turnover24h,np.repeat(s in LARGE,len(d))).items():
            row[name+'_shark_plus']=int((amount>=sh).sum())
            row[name+'_whale']=int(((amount>wh) if name=='fixed' else (amount>=wh)).sum())
            if name=='bounded':
                b=clusters(times,d.p.to_numpy(),amount,side,sh,wh)
                row['bursts']=len(b);row['new_under_threshold']=sum(r[7] for r in b)
                bursts.extend([[s,*r] for r in b])
        report.append(row)
    return {'tape':pd.DataFrame(report),'bursts':pd.DataFrame(bursts,columns='symbol start end sign messages amount max_single whale all_under_shark range_bp'.split())}

def sweep_and_oi(cache,syms,fr,ctx,paths):
    x=fr[1]
    sweep=[];out=[]
    oi=pd.read_pickle(cache/'oi.pkl')
    oi['ratio']=oi.groupby('symbol').oi.pct_change(periods=3,fill_method=None)
    known=oi.groupby('symbol').received_at.shift(3)<=oi.received_at
    stamp=oi.groupby('symbol').source_ts.diff(periods=3)
    oi=oi[known&(stamp==15*M)&(oi.received_at>=oi.source_ts)].copy()
    # Only OI already available strictly before the observation. Reject stale reads.
    for m,y in fr.items():
        id1=np.searchsorted(x.t,y.t)
        for sign in (1,-1):
            side='LONG' if sign==1 else 'SHORT'
            if m in (1,5):
                lvl=lag(roll(y.l if sign==1 else y.h,20,'min' if sign==1 else 'max'))
                hit=((y.l<lvl) if sign==1 else (y.h>lvl))&(y.rv>=2)&(sign*y.flow<0)&y.live
                ii,jj=np.where(hit)
                cols=id1[jj]
                pending=(cols+3<len(x.t))&(y.t[jj]>=x.t[0])
                for k in (1,2,3):
                    c=(cols+k).clip(max=len(x.t)-1)
                    v=pending&x.live[ii,c]&(sign*(x.c[ii,c]-lvl[ii,jj])>0)&(x.rv[ii,c]>=2)&(x.flow[ii,c]*sign>0)
                    for period,(lo,hi) in SPLITS.items():
                        for gate in ('ALL','1H15M_RSI'):
                            a=v&(y.t[jj]+1>=lo)&(x.r[ii,c]<=hi)
                            if gate!='ALL':
                                a&=np.logical_or.reduce([zone(ctx[1][tf].rsi[ii,c],sign,w) for tf in (15,60) for w in (False,True)])
                            mask=np.zeros_like(x.c,bool);mask[ii[a],c[a]]=True
                            sweep.append((m,side,period,gate,sign,mask))
                    pending&=~v
                for period in SPLITS:
                    for gate in ('ALL','1H15M_RSI'):
                        allhits=np.logical_or.reduce([item[-1] for item in sweep if item[2:4]==(period,gate)])
                        out.append(dict(trigger_tf=m,side=side,period=period,filter=gate,**summarize(allhits,paths[sign],m,x,period)))
                sweep.clear()
    rows=[]
    for m,y in fr.items():
        ii,jj=np.where((y.t>=START)&(y.r<=CUT)&y.live&(y.rv>=2)&(np.abs(y.flow)>=.2)&(np.abs(y.ret)>=.05))
        d=pd.DataFrame(dict(symbol=syms[ii],decision=y.r[ii,jj].astype('int64'),i=ii,j=jj)).sort_values('decision')
        z=pd.merge_asof(d,oi.sort_values(['received_at','source_ts']),by='symbol',left_on='decision',right_on='received_at',direction='backward',allow_exact_matches=False)
        z=z[(z.decision-z.source_ts<=10*M)&np.isfinite(z.ratio)]
        a=z.i.to_numpy();b=z.j.to_numpy()
        j=np.searchsorted(x.t,y.t[b])
        r=forward(x,60,SPLITS['OFFICE'][1])[a,j]
        for sign in (1,-1):
            for mode in ['DRIVE','REJECT']:
                for delta in ('UP','DOWN'):
                    pick=(sign*y.flow[a,b]>=.2)&np.isfinite(r)&((sign*y.ret[a,b]>0)==(mode=='DRIVE'))&((z.ratio.to_numpy()>0) if delta=='UP' else (z.ratio.to_numpy()<0))
                    t=r[pick]*sign
                    rows.append(dict(tf=m,taker='BUY' if sign==1 else 'SELL',action=mode,oi=delta,n=len(t),mean60_along_pct=t.mean() if len(t) else np.nan,
                                     continuation_pct=100*(t>0).mean() if len(t) else np.nan,median60_along_pct=np.median(t) if len(t) else np.nan))
    return {'sweep':pd.DataFrame(out),'oi':pd.DataFrame(rows)}


def pressure(cache,syms,fr,ctx,paths,tech):
    """Distinguish price response to large prints from net aggressive side. Never infer intent."""
    f=source_rows(cache,tech)
    z=f[f.valid].copy()
    sh,_=thresholds(z.turnover24h,z.major)['bounded']
    x=fr[1]
    s=np.searchsorted(syms,z.symbol)
    j=np.searchsorted(x.t,z.closeMs)
    results=[]
    for sign in (1,-1):
        flag=((z.buy>z.sell) if sign==1 else (z.sell>z.buy)).to_numpy()
        flag&=np.maximum(z.buy,z.sell).to_numpy()>=sh
        flag&=sign*z.cvdQuote.to_numpy()>0
        # At the later of the micro and 1m receipts. Both are in the same minute.
        flag&=x.live[s,j]
        strict=np.logical_or.reduce([zone(ctx[1][m].rsi[s,j],-sign,v) for m in (15,60) for v in (False,True)])
        for name,cond in [('WITH',x.ret[s,j]*sign>=.05),('FLAT',np.abs(x.ret[s,j])<.05),('AGAINST',x.ret[s,j]*sign<=-.05)]:
            for extreme in (False,True):
                mask=flag&cond
                if extreme:mask&=strict
                a=np.zeros_like(x.c,bool)
                a[s[mask],j[mask]]=True
                for strategy in (1,-1):
                    results.append(dict(taker='BUY' if sign==1 else 'SELL',response=name,
                        overheated_only=extreme,trade='FOLLOW' if strategy==1 else 'FADE',
                        **summarize(a,paths[strategy*sign],1,x,'OFFICE')))
    return pd.DataFrame(results)
