"""Frozen exploratory study. Local cached inputs must be built by mtf_inputs in a private scratch dir."""
from __future__ import annotations
import json
from types import SimpleNamespace
import numpy as np
import pandas as pd
from research.mtf_inputs import FRAMES, M, C, public_data

CUT=1797901429891
START=1797842934256
LATER=1797901800000
END=1797926400000
# End at the last common stored 1m close before public gap filling.
SPLITS={'OFFICE':(START,1797901320000),'LATER':(LATER,END)}
BANDS=['5-20','20-30','30-40','40-60','60-70','70-80','80-82','82-99','outside']
def lag(v,n=1):
    a=np.full(v.shape,np.nan)
    a[:,n:]=v[:,:-n]
    return a

def roll(v,n,method):
    return getattr(pd.DataFrame(v.T).rolling(n,min_periods=n),method)().to_numpy().T

def ema(v,n,wilder=False):
    w=1/n if wilder else 2/(n+1)
    x=np.full_like(v,np.nan,dtype=float)
    state=np.full(len(v),np.nan)
    count=np.zeros(len(v),int)
    total=np.zeros(len(v))
    for i in range(v.shape[1]):
        good=np.isfinite(v[:,i])
        count=np.where(good,count+1,0)
        total=np.where(good,total+v[:,i],0.)
        state=np.where(count==n,total/n,np.where(count>n,(1-w)*state+w*v[:,i],np.nan))
        x[:,i]=state
    return x

def indicators(c):
    change=c-lag(c)
    g=ema(np.maximum(change,0),14,True)
    loss=ema(np.maximum(-change,0),14,True)
    rsi=np.divide(100*g,g+loss,out=np.full_like(g,np.nan),where=(g+loss)>0)
    line=ema(c,5)-ema(c,13)
    hist=line-ema(line,4)
    return rsi,line,hist

def matrix(df,syms,minutes):
    df=df.sort_values(['s','t'])
    if df.duplicated(['s','t']).any(): raise ValueError('duplicate time key')
    tick=minutes*M
    if not (((df.t+1)%tick==0)&(df.r>df.t)&(df.l>0)&(df.h>=df[['o','c']].max(axis=1))&
            (df.l<=df[['o','c']].min(axis=1))&(df.q>=df.b)&(df.b>=0)).all():raise ValueError('Invalid prices or clocks')
    t=np.arange(df.t.min(),df.t.max()+1,tick)
    target=pd.MultiIndex.from_product([syms,t],names=['s','t'])
    df=df.set_index(['s','t']).reindex(target)
    x=SimpleNamespace(**{k:df[k].to_numpy(float).reshape(len(syms),-1) for k in C[2:]})
    x.t=t
    x.ready=np.maximum.accumulate(np.nan_to_num(x.r,nan=0.),axis=1)
    x.rsi,x.line,x.hist=indicators(x.c)
    x.slope=np.sign(x.line-lag(x.line))
    x.hd=x.hist-lag(x.hist)
    x.prior=lag(roll(x.q,20,'median'))
    x.rv=np.divide(x.q,x.prior,out=np.full_like(x.q,np.nan),where=x.prior>0)
    x.flow=np.divide(2*x.b-x.q,x.q,out=np.full_like(x.q,np.nan),where=x.q>0)
    x.ret=(x.c/x.o-1)*100
    x.warm=roll(np.isfinite(x.c).astype(float),35,'sum')==35
    x.live=(x.ready==x.r)&(x.r-x.t<=M)&x.warm&np.isfinite(x.slope)
    return x

def aggregate(d,m):
    # Only completed buckets, fixed UTC boundaries. Keep the latest receipt.
    d=d.copy()
    d['end']=(d.t//(M*m)+1)*(M*m)-1
    g=d.sort_values('t').groupby(['s','end'])
    a=g.agg(r=('r','max'),o=('o','first'),h=('h','max'),l=('l','min'),c=('c','last'),
            q=('q','sum'),b=('b','sum'),n=('n','sum'),k=('t','size')).reset_index()
    return a[a.k==m].rename(columns={'end':'t'})[C]

def load(cache,public):
    tech=pd.read_pickle(cache/'technical.pkl')
    syms=np.array(sorted(tech.symbol.unique()))
    bars={m:pd.read_pickle(cache/(tf+'.pkl')) for m,tf in FRAMES.items()}
    if json.loads((cache/'meta.json').read_text())['end']!=CUT: raise ValueError('wrong OFFICE cutoff')
    check={}
    if public:
        if bars[1].groupby('s').t.max().min()+1<SPLITS['OFFICE'][1]:raise ValueError('OFFICE/Public boundary mismatch')
        extra=public_data(public,syms)
        common=bars[1].merge(extra,on=['s','t'])
        mism=np.zeros(len(common),bool)
        for k in ['o','h','l','c','q','b','n']:
            mism|=~np.isclose(common[k+'_x'],common[k+'_y'],rtol=1e-7,atol=1e-8)
        check=dict(overlap=len(common),differences=int(mism.sum()),symbols=common.s.nunique(),extraRows=len(extra)-len(common))
        if check['symbols']<.60*len(syms) or mism.any():raise ValueError(check)
        bars[1]=pd.concat([bars[1],extra]).drop_duplicates(['s','t'],keep='first')
        for m in (5,15,60):
            tail=bars[1].loc[bars[1].t>bars[m].t.max()]
            bars[m]=pd.concat([bars[m],aggregate(tail,m)])
    print('Coverage',check,flush=True)
    return syms,tech,{m:matrix(d,syms,m) for m,d in bars.items()},check

def asof(src,decision,m):
    """Never use an as-yet-unreceived HTF close. Refuse old context."""
    i=np.array([np.searchsorted(seq,t,side='right')-1 for seq,t in zip(src.ready,decision)])
    s=np.arange(len(src.c))[:,None]
    valid=(i>=0)&(decision>src.t[i])&(decision-src.t[i]<=(m+2)*M)&(src.ready[s,i]<=decision)&src.warm[s,i]
    return SimpleNamespace(**{v:np.where(valid,getattr(src,v)[s,i],np.nan)
            for v in ('slope','rsi','rv','flow','ret')})

def trigger(x,sign,mode):
    if mode=='CROSS':
        return (sign*x.hist>0)&(sign*lag(x.hist)<=0)
    return (sign*x.hist<0)&(sign*x.hd>0)&(sign*lag(x.hd)<=0)

def zone(v,sign,wide=False):
    if sign==1: return ((v>20)&(v<=30)) if wide else ((v>=5)&(v<=20))
    return ((v>=70)&(v<=80)) if wide else ((v>=82)&(v<=99))

def outcome(x,H=60):
    """For 1m close at column j, fill at open j+2, never at j+1 or close j."""
    N,T=x.c.shape
    result={}
    valid=np.isfinite(x.o)
    complete=roll(valid.astype(float),H,'sum')==H
    complete=np.roll(complete,-(H+1),axis=1)
    complete[:,-H-1:]=False
    latest=roll(x.r,H,'max')
    latest=np.roll(latest,-(H+1),axis=1)
    row,col=np.where(complete)
    for sign in (1,-1):
        val=np.full(x.c.shape,np.nan)
        exit_at=np.zeros_like(x.c,dtype=np.int32)
        tie=np.zeros_like(x.c,bool)
        for lo in range(0,len(row),12000):
            i,j=row[lo:lo+12000],col[lo:lo+12000]
            b=j[:,None]+2+np.arange(H)
            ent=x.o[i,j+2]
            up=sign*((x.h if sign==1 else x.l)[i[:,None],b]/ent[:,None]-1)*100
            dn=sign*((x.l if sign==1 else x.h)[i[:,None],b]/ent[:,None]-1)*100
            tp=up>=3.-1e-10
            sl=dn<=-1.5+1e-10
            a=np.where(tp.any(1),tp.argmax(1),H)
            z=np.where(sl.any(1),sl.argmax(1),H)
            k=np.minimum(np.minimum(a,z),H-1)+j+2
            exit_at[i,j]=k
            stop=np.minimum(-1.5,100*sign*(x.o[i,k]/ent-1))
            val[i,j]=np.where(a<z,3.,np.where(z<H,stop,100*sign*(x.c[i,k]/ent-1)))
            tie[i,j]=(a==z)&(z<H)
        cnt=np.isfinite(val).sum(0)
        market=(np.nansum(val,axis=0)-val)/np.maximum(1,cnt-1)
        market[:,cnt<.8*N]=np.nan
        result[sign]=SimpleNamespace(gross=val,exit=exit_at,tie=tie,market=market,ready=latest,complete=complete)
    return result

def take(idx,T,h):
    selected=[]
    limit=-1
    for k in idx.tolist():
        if k>=limit or k//T!=selected[-1]//T:
            selected.append(k)
            limit=k+h
    return np.array(selected,dtype=int)

def dd(returns,syms,exit_col,N,T):
    """10% of each isolated equal sleeve as 10x margin. Drawdown of closed P/L."""
    if not len(returns):return np.nan,np.nan
    changes=returns/100.
    if changes.min()<=-1:return np.nan,np.nan
    equity=np.ones(N)
    high=np.ones(N)
    worst=0.
    pnl=np.zeros(len(returns))
    for k,(r,i) in enumerate(zip(changes,syms)):
        pnl[k]=equity[i]*r
        equity[i]+=pnl[k]
        high[i]=max(high[i],equity[i])
        worst=min(worst,equity[i]/high[i]-1)
    portfolio=N+np.r_[0,np.cumsum(np.bincount(exit_col,weights=pnl,minlength=T))]
    return -100*np.min(portfolio/np.maximum.accumulate(portfolio)-1),-100*worst

def summarize(mask,path,tf,x,split,h=60):
    lo,hi=SPLITS[split]
    N,T=mask.shape
    observed=mask&(x.t+1>=lo)&(x.t+1<hi)
    allowed=observed&path.complete&(path.ready<=hi)
    indexes=take(np.flatnonzero(allowed),T,h)
    s,j=np.divmod(indexes,T)
    n=len(s)
    z=dict(raw=int(observed.sum()),complete=int(allowed.sum()),n=n,symbols=len(set(s)))
    if not n:return z
    gross=path.gross[s,j]
    net=gross-.2
    mdd,dd_coin=dd(net,s,path.exit[s,j],N,T)
    top=np.bincount(s,weights=gross,minlength=N)
    top3=sorted(set(s),key=lambda i:(-top[i],i))[:3]
    trim=net[~np.isin(s,top3)]
    block=(x.t[j]//M+2)//240
    excess=gross-path.market[s,j]
    valid=np.isfinite(excess)&(block==(x.t[j]//M+1+h)//240)
    u=np.unique(block[valid])
    means=[excess[valid&(block==i)].mean() for i in u]
    pvalue=np.nan
    if len(u)>=4 and valid.sum()>=30:
        signs=2*((np.arange(1<<len(u))[:,None]>>np.arange(len(u)))&1)-1
        pvalue=float(np.mean(signs@np.array(means)>=np.sum(means)-1e-12))
    z.update(signflip_p=pvalue,positive=int((net>0).sum()),win_pct=100*(net>0).mean(),false_pct=100*(net<=0).mean(),
             goal20_pct=100*(net>=2).mean(),gross_price_pct=gross.mean(),net10x_010=10*(gross.mean()-.1),
             net10x_020=10*net.mean(),net10x_030=10*(gross.mean()-.3),after3_020=10*trim.mean() if len(trim) else np.nan,
             n_after3=len(trim),pf=-net[net>0].sum()/net[net<0].sum() if (net<0).any() else np.nan,
             mdd_pct=mdd,worst_sleeve_pct=dd_coin,mean_win10x=10*net[net>0].mean() if (net>0).any() else np.nan,
             mean_loss10x=10*net[net<0].mean() if (net<0).any() else np.nan,ambiguous=int(path.tie[s,j].sum()),
             control_n=int(valid.sum()),blocks=len(u),excess_price_pp=excess[valid].mean() if valid.any() else np.nan,
             positive_blocks=sum(m>0 for m in means))
    return z

def events(frame,x,context,results):
    records=[]
    for tf in (1,5):
        src=frame[tf]
        for sign in (1,-1):
            for method in ('CROSS','TURN'):
                idx=np.where(src.live&trigger(src,sign,method))
                s,j=idx
                ids=np.searchsorted(x.t,src.t[j])
                good=(ids<len(x.t))&(x.t[np.minimum(len(x.t)-1,ids)]==src.t[j])
                s,j,ids=s[good],j[good],ids[good]
                # At 1m the order always follows its receipt. 5m uses its native receipt.
                temp=src.r[s,j]
                actual=np.zeros_like(x.c,dtype=bool)
                actual[s,ids]=True
                h1=context[tf][60]
                q=context[tf][15]
                a=context[tf][5] if tf==1 else src
                valid=np.isfinite(h1.slope[s,j]+q.slope[s,j]+a.slope[s,j])
                good1=sign*h1.slope[s,j]>0
                good15=sign*q.slope[s,j]>0
                same=good1&good15
                opp=(sign*h1.slope[s,j]<0)&(sign*q.slope[s,j]<0)
                regimes={'ALL':valid,'1H':good1,'15M':good15,'BOTH':same,'OPPOSITE':opp,'MIXED':~same&~opp}
                bands={'ANY':np.ones(len(s),bool)}
                if tf==1:
                    for wide in (False,True):
                        tail='LOOSE' if wide else 'EXT'
                        for m,v in ((1,x),(5,a),(15,q),(60,h1)):
                            bands[str(m)+'m_'+tail]=zone(v.rsi[s,j],sign,wide)
                        either=bands['15m_'+tail]|bands['60m_'+tail]
                        bands['HTF_'+tail]=either
                        bands['DUAL_'+tail]=bands['15m_'+tail]&bands['60m_'+tail]
                        bands['recent1m_'+tail]=recent=roll(zone(x.rsi,sign,wide).astype(float),5,'max')[s,j]==1
                        bands['HTF_recent_'+tail]=either&recent
                    bands['HTF_EITHER']=bands['HTF_LOOSE']|bands['HTF_EXT']
                    bands['VOL2']=x.rv[s,j]>=2
                    bands['VOL2_FLOW']=bands['VOL2']&(x.flow[s,j]*sign>0)
                    bands['VOL2_ABSORB']=bands['VOL2']&(x.flow[s,j]*sign<0)&(x.ret[s,j]*sign>=0)
                for reg,condition in regimes.items():
                    for bridge in ([False,True] if tf==1 else [False]):
                        use=valid&condition
                        if bridge:use&=sign*a.slope[s,j]>0
                        for label,b in bands.items():
                            at=use&b
                            if label!='ANY' and tf==1 and reg not in ('ALL','BOTH','OPPOSITE'):continue
                            for period,(begin,end) in SPLITS.items():
                                filter_=at&(temp>=begin)&(temp<=end)
                                sig=np.zeros_like(actual)
                                sig[s[filter_],ids[filter_]]=True
                                row=dict(period=period,trigger_tf=tf,side='LONG' if sign==1 else 'SHORT',trigger=method,
                                         direction=reg,bridge5=bridge,filter=label)
                                row.update(summarize(sig,results[sign],tf,x,period))
                                records.append(row)
    df=pd.DataFrame(records)
    df['by_q']=np.nan
    for _,g in df.groupby('period'):
        ordered=g.signflip_p.fillna(1.).sort_values()
        n=len(g)
        raw=ordered.values*n*sum(1/i for i in range(1,n+1))/np.arange(1,n+1)
        df.loc[ordered.index,'by_q']=np.minimum(1,np.minimum.accumulate(raw[::-1])[::-1])
    df.loc[df.signflip_p.isna(),'by_q']=np.nan
    return df
