"""S1/S2 offline research. Requires independently verified OI and beta inputs."""
from statistics import median
from math import isfinite
from swing_backtest import HOUR, split_eligible, funding_cost, bars
from eval_r8 import full_bars, signed, extremes

def ema(seq,n):
    value=sum(x.c for x in seq[:n])/n
    for b in seq[n:]:value+=2*(b.c-value)/(n+1)
    return value

def atr(seq):
    return sum(max(b.h-b.l,abs(b.h-a.c),abs(b.l-a.c)) for a,b in zip(seq[-15:-1],seq[-14:]))/14

def select(seq,daily,side,oi_change,funding8,rs,volumes):
    if side not in ("LONG","SHORT"):raise ValueError("side")
    if len(seq)<200 or len(daily)<15 or len(volumes)!=len(seq):return None
    if any(v is None or not isfinite(v) for v in (oi_change,funding8)):return None
    if any(not (isfinite(q) and isfinite(b) and 0<=b<=q) for q,b in volumes):return None
    s=1 if side=="LONG" else -1
    last=seq[-1]
    a=atr(seq)
    q=sum(x[0] for x in volumes[-6:])
    if not a or q<10_000_000 or s*funding8>.055 or abs(last.c-seq[-7].c)>4*atr(daily):return []
    def flow(n):
        v=sum(x[0] for x in volumes[-n:])
        return s*(2*sum(x[1] for x in volumes[-n:])/v-1) if v else None
    result=[]
    baseline=median(x[0] for x in volumes[-21:-1])
    bound=max(b.h for b in seq[-21:-1]) if s==1 else min(b.l for b in seq[-21:-1])
    if rs is not None and isfinite(rs) and rs>0 and s*(last.c-bound)>0 and oi_change>=3 and baseline>0 and volumes[-1][0]>=1.5*baseline and flow(6)>=.05:
        history=[atr(seq[:i]) for i in range(len(seq)-66,len(seq))]
        if any(history[i]<=.75*median(history[i-60:i]) and median(history[i-60:i])>0 for i in range(60,66)):
            result.append("S1_COIL_BREAK")
    distance=sum(abs(y.c-x.c) for x,y in zip(daily[-15:-1],daily[-14:]))
    e200=ema(seq,200)
    pull=abs(seq[-2].c-ema(seq[:-1],21))<=.5*atr(seq[:-1])
    if (distance and abs(daily[-1].c-daily[-15].c)>=.30*distance and
        s*(last.c-e200)>0 and s*(ema(seq,50)-e200)>0 and pull and
        s*(last.c-ema(seq,21))>0 and s*(last.c-seq[-2].c)>0 and oi_change<=0 and
        flow(1) is not None and flow(1)>=.05):
        result.append("S2_TREND_PULLBACK")
    return result

def evaluate(db,symbol,entry,side,split,partition,rs=None):
    step=4*HOUR
    if entry%step or not split_eligible(entry,168,split,partition):return {"status":"PURGED"}
    seq=full_bars(bars(db,symbol,"4h",entry-200*step,entry),entry-200*step,entry,step)
    day=entry//(24*HOUR)*24*HOUR
    daily=full_bars(bars(db,symbol,"1d",day-15*24*HOUR,day),day-15*24*HOUR,day,24*HOUR)
    if not seq or not daily:return {"status":"WARMUP"}
    vols=list(db.execute("SELECT qvol,taker_buy_q FROM swing_bars WHERE symbol=? AND tf='4h' AND open_ts>=? AND open_ts<? AND dq_status='OK' ORDER BY open_ts",(symbol,entry-200*step,entry)))
    oi=list(db.execute("SELECT oi FROM swing_metrics_4h WHERE symbol=? AND close_ts IN (?,?) AND dq_status='OK' AND checksum_ok=1 ORDER BY close_ts",(symbol,entry-24*HOUR-1,entry-1)))
    if len(oi)!=2 or not all(x[0] and x[0]>0 for x in oi):return {"status":"OI_UNAVAILABLE"}
    rate=db.execute("SELECT funding_time,rate,interval_hours,dq_status FROM swing_funding WHERE symbol=? AND rate_type='Regular' AND funding_time<? ORDER BY funding_time DESC LIMIT 1",(symbol,entry)).fetchone()
    if not rate or rate[3]!="OK" or rate[2] not in (1,2,4,8) or entry-rate[0]>rate[2]*HOUR:return {"status":"FUNDING_UNAVAILABLE"}
    rules=select(seq,daily,side,100*(oi[1][0]/oi[0][0]-1),800*rate[1]/rate[2],rs,vols)
    if not rules:return {"status":"NO_TRIGGER" if rules==[] else "INVALID","s1BetaAvailable":rs is not None}
    path=full_bars(bars(db,symbol,"4h",entry,entry+42*step),entry,entry+42*step,step)
    if not path:return {"status":"INCOMPLETE","rules":rules}
    price=path[0].o
    risk=100*atr(seq)/price
    stop=-1.8*risk
    peak=best=realized=0.
    remaining=1.
    for i,b in enumerate(path):
        hi,lo=extremes(b,price,side)
        if lo<=stop:
            realized+=remaining*min(stop,signed(b.o,price,side))
            reason="STOP";break
        if remaining==1 and hi>=2.5*risk:
            realized+=1.25*risk
            remaining=.5
            stop=max(stop,.22)
        best=max(best,signed(b.c,price,side))
        peak=max(peak,hi)
        if remaining<1:stop=max(stop,best-3*risk)
        if i==11 and peak<.75*risk:
            realized+=remaining*signed(path[i+1].o,price,side)
            reason="TIME";break
    else:
        realized+=remaining*signed(path[-1].c,price,side)
        reason="HORIZON"
    end=entry+(i+1)*step
    carry=funding_cost(db,symbol,side,entry,end)
    return dict(status="DIAGNOSTIC",rules=rules,gross=realized,reason=reason,
                barEndFunding=carry,netBarEnd=None if carry is None else realized-.20-carry,
                resolution="4h",fundingTiming="full notional through exit bar end, approximate",
                validation="SAMPLE_ONLY")


def sweep(db,symbols,split,start,end):
    from collections import Counter
    from statistics import median
    from eval_r8 import shrunk_beta
    step=4*HOUR
    counts=Counter()
    reports=[]
    for t in range(start,end,step):
        # Relative strength from 120 previous 4h returns, ending before
        # the 24h move. Require the same explicit universe at all timestamps.
        history={}
        for s in symbols:
            x=full_bars(bars(db,s,"4h",t-127*step,t),t-127*step,t,step)
            if x:history[s]=[b.c/a.c-1 for a,b in zip(x,x[1:])],x[-1].c/x[-7].c-1
        ready=len(history)==len(symbols) and len(history)>=5
        if ready:
            market=[median(row[0][i] for row in history.values()) for i in range(120)]
            change=median(row[1] for row in history.values())
        for s in symbols:
            for side in ("LONG","SHORT"):
                rs=None
                if ready:
                    returns,move=history[s]
                    beta=shrunk_beta(returns[:120],market,15)
                    if beta is not None:rs=(1 if side=="LONG" else -1)*(move-beta*change)
                partition="discovery" if t<split else "holdout"
                r=evaluate(db,s,t,side,split,partition,rs)
                counts[r["status"]]+=1
                if rs is None:counts["S1_RS_UNAVAILABLE"]+=1
                if r.get("rules"):reports.append(dict(r,symbol=s,side=side,entry=t,partition=partition))
    return dict(schema="swing-diagnostic-v1",counts=dict(counts),rows=reports,
                notes=["Explicit universe may have survivorship bias. 120 prior 4h beta is exploratory.",
                       "Native 4h exits and full-notional bar-end carry are approximations. No validation."])

if __name__=="__main__":
    import argparse,json,sqlite3
    from contextlib import closing
    from pathlib import Path
    cli=argparse.ArgumentParser()
    cli.add_argument("--history",type=Path,required=True)
    cli.add_argument("--symbols",nargs="+",required=True)
    for k in ("split","start","end"):cli.add_argument("--"+k,type=int,required=True)
    cli.add_argument("--output",type=Path,required=True)
    a=cli.parse_args()
    if not a.start<a.end or any(x%(4*HOUR) for x in (a.start,a.split,a.end)):
        cli.error("use aligned UTC 4h timestamps in milliseconds")
    with closing(sqlite3.connect(a.history.resolve().as_uri()+"?mode=ro",uri=True)) as db:
        db.execute("BEGIN")
        report=sweep(db,sorted(set(a.symbols)),a.split,a.start,a.end)
    with a.output.open("x",encoding="utf8") as file:json.dump(report,file,allow_nan=False)
