"""Secondary diagnostics. Never convert ex-post lead or volume labels into entries."""
import numpy as np
import pandas as pd
from research.mtf_study import (M,CUT,LATER,START,END,SPLITS,FRAMES,lag,roll,trigger,zone,
                               take,summarize,dd,ema,asof)

def forward(x,h,hi):
    v=np.full(x.c.shape,np.nan)
    valid=roll(x.r,h,'max')[:,h+1:]<=hi
    v[:,:-h-1]=np.where(valid,100*(x.c[:,h+1:]/x.o[:,2:-h+1]-1),np.nan)
    return v

def native_returns(x,y,hi):
    last=(y.ready//M)*M-1
    j=np.searchsorted(x.t,last)
    inside=(j<len(x.t))&(x.t[j.clip(max=len(x.t)-1)]==last)&(y.ready-y.t<=3*M)
    s,k=np.where(inside)
    out={}
    for h in (60,120,240):
        v=np.full(y.c.shape,np.nan)
        v[s,k]=forward(x,h,hi)[s,j[s,k]]
        out[h]=v
    return out

def describe(mask,y,ret,side):
    info=dict(cases=int(mask.sum()),coins=int(np.any(mask,axis=1).sum()))
    if not mask.any():return info
    info.update(median_rvol=np.median(y.rv[mask]),high_vol_pct=100*np.mean(y.rv[mask]>=2),
        delta_median_pct=100*np.median(y.flow[mask]),body_median_pct=np.median(y.ret[mask]))
    for h,r in ret.items():
        v=r[mask&np.isfinite(r)]*side
        info['n'+str(h)]=len(v)
        if len(v):info.update({f'mean{h}':v.mean(),f'median{h}':np.median(v),f'positive{h}':100*np.mean(v>0),
                               f'gt3_{h}':100*np.mean(v>=3),f'lt3_{h}':100*np.mean(v<=-3)})
    return info

def volume_tables(fr):
    bands=[]; phases=[]; cor=[]; movers=[]; joint=[]
    for m,y in fr.items():
        r=y.rsi; prv=lag(r)
        rng=ema(np.maximum(y.h-y.l,np.maximum(abs(y.h-lag(y.c)),abs(y.l-lag(y.c)))),14,True)
        normalized=(y.c-y.o)/lag(rng)
        for period,(lo,hi) in SPLITS.items():
            known=(y.t+1>=lo)&(y.ready<=hi)&np.isfinite(y.rv+y.flow+r+prv+normalized)
            fwd=native_returns(fr[1],y,hi)
            base={'period':period,'tf':m}
            p=pd.DataFrame(dict(rsi=r[known],rsi_change=(r-prv)[known],abs_change=np.abs(r-prv)[known],
                relvol=y.rv[known],imb=y.flow[known],candle=y.ret[known]))
            corr=p.corr(method='spearman')
            cor.append(dict(**base,n=len(p),rsi_vol=corr.loc['rsi','relvol'],rsi_delta_vol=corr.loc['rsi_change','relvol'],
                abs_delta_vol=corr.loc['abs_change','relvol'],rsi_delta_flow=corr.loc['rsi_change','imb'],
                body_flow=corr.loc['candle','imb']))
            for sign in (1,-1):
                side='LONG' if sign==1 else 'SHORT'
                for wide in (False,True):
                    band=('20-30' if wide else '5-20') if sign==1 else ('70-80' if wide else '82-99')
                    inband=zone(r,sign,wide)
                    subsets={'IN':inband,'DEEPER':inband&((r-prv)*sign<0),
                        'TURN_BACK':zone(prv,sign,wide)&((r-prv)*sign>0)&((prv-lag(r,2))*sign<=0)}
                    for code,mask in subsets.items():
                        bands.append(dict(**base,band=band,state=code,expected=side,**describe(known&mask,y,fwd,sign)))
                        # Descriptive overlap allowed, no additional trade hypotheses.
                        for z,v in [('HIGH',y.rv>=2),('NORMAL',(y.rv>=.5)&(y.rv<1.5))]:
                            joint.append(dict(**base,band=band,state=code,expected=side,volume=z,
                                **describe(known&mask&v,y,fwd,sign)))
                flow=y.flow*sign
                move=normalized*sign
                for kind,mask in {
                    'FLAT_TAKER_WITH':(abs(move)<=.2)&(flow>=.2),
                    'FLAT_TAKER_AGAINST':(abs(move)<=.2)&(flow<=-.2),
                    'PRICE_WITH_FLOW':(move>=.5)&(flow>=.2),
                    'PRICE_AGAINST_FLOW':(move>=.5)&(flow<=-.2),
                    'PRICE_UP_OR_DOWN':move>=.5,
                    'FAILED_PRESSURE':(move>=0)&(flow<=-.2)&(move<.5)}.items():
                    for bucket,vol in [('HIGH',y.rv>=2),('NORMAL',(y.rv>=.5)&(y.rv<1.5))]:
                        phases.append(dict(**base,expected=side,phase=kind,volume=bucket,**describe(known&mask&vol,y,fwd,sign)))
                # Conditional outcomes for trend persistence vs adverse rotation. Descriptive, overlapping bars.
                future=fwd[60]*sign
                for label,keep in [('ALL',np.isfinite(future)),('MOVE3',future>=3),('MOVE1',future>=1),('OPPOSITE1',future<=-1)]:
                    use=known&keep
                    if use.any():
                        movers.append(dict(**base,expected=side,move=label,n=int(use.sum()),rvol=np.median(y.rv[use]),
                            high_vol_pct=100*np.mean(y.rv[use]>=2),median_rsi=np.median(r[use]),
                            aligned_flow_pct=100*np.mean(flow[use]>=.2),aligned_macd_pct=100*np.mean(y.slope[use]*sign>0)))
    return {'rsi_volume':pd.DataFrame(joint),'rsi':pd.DataFrame(bands),'volume':pd.DataFrame(phases),'correlations':pd.DataFrame(cor),'moves':pd.DataFrame(movers)}

def lead(fr,ctx,paths):
    x=fr[1]; reports=[]
    for m in [1,5]:
        y=fr[m]
        for sign in (1,-1):
            turn=y.live&trigger(y,sign,'TURN')
            cross=y.live&trigger(y,sign,'CROSS')
            s,j=np.where(turn)
            first=np.full(len(j),-1)
            for k in range(1,6):
                idx=j+k
                b=(first<0)&(idx<len(y.t))&cross[s,idx.clip(max=len(y.t)-1)]
                first[b]=idx[b]
            u=np.searchsorted(x.t,y.t[j]);v=np.searchsorted(x.t,y.t[first])
            for period,(lo,hi) in SPLITS.items():
                for trend in (False,True):
                    ok=(y.t[j]+1>=lo)&(y.r[s,j]<=hi)&(y.t[j]+1+5*m*M<=hi)
                    if trend:
                        ok&=(ctx[m][60].slope[s,j]*sign>0)&(ctx[m][15].slope[s,j]*sign>0)
                    paired=ok&(first>=0)&(y.r[s,first]<=hi)
                    valid=paired&(u<len(x.t))&(v<len(x.t))
                    p=paths[sign]
                    b,t,a=s[valid],u[valid],v[valid]
                    good=(p.ready[b,t]<=hi)&(p.ready[b,a]<=hi)&p.complete[b,t]&p.complete[b,a]
                    b,t,a=b[good],t[good],a[good]
                    pair=sign*(x.o[b,a+2]/x.o[b,t+2]-1)*100
                    reports.append(dict(period=period,tf=m,side='LONG' if sign==1 else 'SHORT',aligned=trend,
                        turns=int(ok.sum()),cross_in5=int(paired.sum()),follow_pct=100*paired.sum()/max(1,ok.sum()),
                        first_lead_min=np.median((first[paired]-j[paired])*m) if paired.any() else np.nan,paired_n=len(pair),
                        median_move_before_cross_pct=np.median(pair) if len(pair) else np.nan,
                        early_net10x=10*(np.mean(p.gross[b,t])-.2) if len(b) else np.nan,
                        cross_net10x=10*(np.mean(p.gross[b,a])-.2) if len(b) else np.nan))
    return pd.DataFrame(reports)

def gates(fr,ctx,paths):
    """Fix parent schedule before filtering. No alternative trades replace skips."""
    x=fr[1];c=ctx[1];data=[]
    for sign in (1,-1):
        p=paths[sign]
        aligned=(c[60].slope*sign>0)&(c[15].slope*sign>0)
        same5=c[5].slope*sign>0
        opp=(c[60].slope*sign<0)&(c[15].slope*sign<0)
        extreme=zone(c[15].rsi,sign)|zone(c[60].rsi,sign)
        wide=zone(c[15].rsi,sign,True)|zone(c[60].rsi,sign,True)
        filters={'BOTH':aligned,'BOTH+5':aligned&same5,'5m':same5,'1h':c[60].slope*sign>0,'15m':c[15].slope*sign>0,
            'OPPOSITE+RSI':opp&(extreme|wide),'RSI_1m_EXT5':roll(zone(x.rsi,sign).astype(float),5,'max')==1,
            'RSI_1m_LOOSE5':roll(zone(x.rsi,sign,True).astype(float),5,'max')==1,'VOL2':x.rv>=2,
            'VOL2_FLOW':(x.rv>=2)&(x.flow*sign>0),'VOL2_ABSORB':(x.rv>=2)&(x.flow*sign<0)&(x.ret*sign>=0)}
        for period,(lo,hi) in SPLITS.items():
            for method in ('CROSS','TURN'):
                use=x.live&trigger(x,sign,method)&np.isfinite(c[60].slope+c[15].slope+c[5].slope)
                use&=(x.t+1>=lo)&p.complete&(p.ready<=hi)
                idx=take(np.flatnonzero(use),len(x.t),60)
                v=p.gross.ravel()[idx]-.2
                for k,m in filters.items():
                    pick=m.ravel()[idx]
                    a=v[pick];r=v[~pick]
                    if len(a) and len(r):
                        data.append(dict(period=period,side='LONG' if sign==1 else 'SHORT',trigger=method,gate=k,
                            parent_n=len(v),kept=len(a),dropped=len(r),win_base=100*np.mean(v>0),win_kept=100*np.mean(a>0),
                            win_lift_pp=100*(np.mean(a>0)-np.mean(v>0)),winners_retained_pct=100*np.sum(a>0)/max(1,np.sum(v>0)),
                            losers_removed_pct=100*np.sum(r<=0)/max(1,np.sum(v<=0)),net_base=10*v.mean(),net_kept=10*a.mean(),net_dropped=10*r.mean()))
    return pd.DataFrame(data)

def c5_test(tech,syms,fr,ctx,results):
    x=fr[1];p=results[-1]
    z=tech[tech.c5long]
    i=np.searchsorted(syms,z.symbol.to_numpy())
    j=np.searchsorted(x.t,(z.recordedMs.to_numpy()//M)*M-1)
    ok=(j<len(x.t))
    i,j,t=i[ok],j[ok],z.recordedMs.to_numpy()[ok]
    good=p.complete[i,j]&(p.ready[i,j]<=CUT)
    a=take(np.unique(i[good]*len(x.t)+j[good]),len(x.t),60)
    dic={(b,c):u for b,c,u in zip(i,j,t)}
    s,col=np.divmod(a,len(x.t))
    d=np.zeros_like(x.r);d[s,col]=[dic[b,c] for b,c in zip(s,col)]
    h,q=[asof(fr[m],d,m) for m in (60,15)]
    valid=np.isfinite(h.slope[s,col]+q.slope[s,col])
    ab=(h.slope[s,col]<0)&(q.slope[s,col]<0)
    op=(h.slope[s,col]>0)&(q.slope[s,col]>0)
    hot=zone(h.rsi[s,col],-1)|zone(q.rsi[s,col],-1)|zone(q.rsi[s,col],-1,True)|zone(h.rsi[s,col],-1,True)
    output=[]
    for k,b in {'ALL':np.ones(len(s),bool),'DOWN_BOTH':ab,'UP_BOTH':op,'MIXED':~op&~ab&valid,
                'OVERBOUGHT_EITHER':hot,'NEITHER_HOT':~hot&valid,'UNKNOWN':~valid}.items():
        m=np.zeros_like(x.c,bool);m[s[b],col[b]]=True
        output.append(dict(stage=k,**summarize(m,p,1,x,'OFFICE')))
    return pd.DataFrame(output)


def concentration(symbols,fr):
    """Which symbols dominate each tail? Post-hoc illustrations only, never a trade filter."""
    rows=[]; examples=[]
    for m in (1,5,15,60):
        y=fr[m]
        for cut,(lo,hi) in SPLITS.items():
            known=(y.t+1>=lo)&(y.ready<=hi)&np.isfinite(y.rv+y.flow+y.rsi)
            fwd=native_returns(fr[1],y,hi)[60]
            for sign,band in [(1,'5-20'),(-1,'82-99')]:
                mask=known&zone(y.rsi,sign)
                ids=np.flatnonzero(mask.any(axis=1))
                ids=sorted(ids,key=lambda i:(-mask[i].sum(),symbols[i]))
                if not ids: continue
                for drop in [0,1,3]:
                    b=mask.copy()
                    b[ids[:drop]]=False
                    v=fwd[b&np.isfinite(fwd)]
                    rows.append(dict(period=cut,tf=m,band=band,drop_n=drop,
                        leaders='|'.join(symbols[ids[:3]]),bars=int(b.sum()),symbols=int(b.any(axis=1).sum()),
                        n60=len(v),rvol=np.median(y.rv[b]) if b.any() else np.nan,
                        price60=v.mean() if len(v) else np.nan,median60=np.median(v) if len(v) else np.nan))
                if m in (15,60) and cut=='OFFICE':
                    i=ids[0]
                    for j in np.flatnonzero(known[i]):
                        examples.append(dict(symbol=symbols[i],tf=m,selected_band=band,inside=mask[i,j],
                            close_wib=pd.Timestamp(y.t[j]+1,unit='ms',tz='UTC').tz_convert('Asia/Jakarta').isoformat(),
                            open=y.o[i,j],high=y.h[i,j],low=y.l[i,j],close=y.c[i,j],rsi=y.rsi[i,j],
                            slope=y.slope[i,j],rvol=y.rv[i,j],flow_pct=100*y.flow[i,j],price60=fwd[i,j]))
    return dict(concentration=pd.DataFrame(rows),examples=pd.DataFrame(examples))


def paired(grid):
    """Pair identical keys across periods. The coverage screen is descriptive."""
    keys=['trigger_tf','side','trigger','direction','bridge5','filter']
    d={name:grid[grid.period==name].drop(columns='period') for name in SPLITS}
    both=d['OFFICE'].merge(d['LATER'],on=keys,suffixes=('_office','_later'),validate='one_to_one',how='outer')
    both['eligible_100']=(both.n_office>=100)&(both.n_later>=100)
    for c in ['gross_price_pct','net10x_010','net10x_020','net10x_030','after3_020']:
        both['positive_both_'+c]=(both[c+'_office']>0)&(both[c+'_later']>0)
    return both
