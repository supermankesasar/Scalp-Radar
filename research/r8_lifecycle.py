"""Offline causal phase reconstruction. Missing feature history blocks E3."""
from collections import defaultdict
from research.shadow_replay import M, atr, flow, er, effort, wick, rvol
from eval_r8 import Bar, exit_policy, HORIZONS

def ema(rows,n):
    x=sum(b.c for b in rows[:n])/n
    for b in rows[n:]:x+=(b.c-x)*2/(n+1)
    return x

def inputs(data,symbol,t,sign):
    one,five,fifteen=data
    if any(symbol not in x for x in data):return None
    p=one[symbol].past(t,121)
    f=five[symbol].past(t,42)
    g=fifteen[symbol].past(t,112)
    if not p or not f or not g:return None
    a=atr(g[:-1])
    hist=[atr(g[i-14:i+1]) for i in range(14,110)]
    from statistics import median
    baseline=median(hist)
    if not a or not baseline:return None
    c=p[-1].c
    origin=min(b.l for b in p[:-1]) if sign==1 else max(b.h for b in p[:-1])
    bound=max(b.h for b in f[-13:-1]) if sign==1 else min(b.l for b in f[-13:-1])
    fl=[flow(x) for x in (p[-1:],p[-3:],p[-6:-3],p[-5:],p[-10:-5],p[-15:])]
    v5,v15,pressure=rvol(f[-21:]),rvol(g[-21:]),effort(p[-21:])
    if None in (*fl,v5,v15,pressure):return None
    u,v,w,x,y,z=[sign*r for r in fl]
    ext=sign*(c-origin)/a
    return dict(t=t,c=c,atr=a,bound=bound,prior=p[-2].c,flow5=x,
        pre=atr(g)/baseline<=.8 and 100*atr(g)/g[-1].c>=.35 and abs(ext)<=1 and
            1.15<=v15<=2.5 and (z>=.12 or x-y>=.18),
        ignition=sign*(f[-1].c-bound)>0 and ext<=2 and sign*(c-bound)/a<=.65 and v5>=1.8 and x>=.2,
        expansion=ext>1.5 and er(g[-14:-1])>=.35 and z>=.15,
        exhaustion=ext>=2.2 and pressure>=2.8 and wick(p[-1],sign)>=.45 and (u<=-.1 or v-w<=-.25),
        reclaim=sign*(p[-2].c-ema(f[:-1],21))<=0<sign*(c-ema(f,21)) and z>=.08 and x>z,
        ext=ext)

class Episode:
    def __init__(self,session,symbol,side):
        self.session,self.symbol,self.side=session,symbol,side
        self.sign=1 if side=="LONG" else -1
        self.state=None
        self.transitions=[]
        self.links=[]
        self.previous=None
    def move(self,t,phase):
        a=self.state
        if phase!=a["phase"]:
            self.transitions.append(dict(episode=a["id"],ts=t,old=a["phase"],phase=phase))
            a.update(phase=phase,last=t)
    def close(self,t,reason):
        self.move(t,"IDLE")
        self.transitions[-1]["reason"]=reason
        self.state=None
    def step(self,t,x,triggers):
        s=self.sign
        a=self.state
        if a and (x is None or self.previous is None or t//M-self.previous//M>1):
            self.close(t,"DATA_GAP");a=None
        self.previous=t
        if x is None:return
        c=x["c"]
        if a:
            if s*(c-a["peak"])>0:a.update(peak=c,peak_ts=t)
            leg=s*(a["peak"]-a["price"])
            retrace=s*(a["peak"]-c)/leg if leg>0 else 0
            if (t-a["last"]>(240 if a["runner"] else 60)*M or
                s*(c-a["price"])<-.5*x["atr"] or (a["expanded"] and retrace>.65)
                or (a["phase"]=="EXHAUSTION" and t-max(a["last"],a["peak_ts"])>=10*M)):
                self.close(t,"STRUCTURE_OR_TIMEOUT");a=None
        if not a:
            if not (x["pre"] or x["ignition"] or triggers):return
            a=self.state=dict(id=f"{self.session}:{self.symbol}:{s}:{t}",phase="NEW",
                price=c,peak=c,peak_ts=t,last=t,first=None,rank=0,expanded=False,
                runner=False,pullback=False,pre_last=t)
            self.move(t,"PRE_MOVE" if x["pre"] else "TRIGGER_ONLY")
        phase=a["phase"]
        if phase in ("IGNITION","EXPANSION","CONTINUATION") and x["exhaustion"]:
            self.move(t,"EXHAUSTION")
        elif phase=="IGNITION" and t-a["ignition"]<=15*M and x["flow5"]<0 and all(
                s*(v-a["bound"])<0 for v in (x["prior"],c)):
            self.move(t,"FAILED_BREAK")
        elif phase=="EXPANSION":
            if leg>=1.5*x["atr"] and t-a["peak_ts"]<=240*M and .15<=retrace<=.50:a["pullback"]=True
            if a["pullback"] and x["reclaim"] and t-a["peak_ts"]<=240*M:self.move(t,"CONTINUATION")
        elif phase=="IGNITION" and x["expansion"]:
            a["expanded"]=True
            self.move(t,"EXPANSION")
        elif phase in ("TRIGGER_ONLY","PRE_MOVE") and x["ignition"]:
            a.update(ignition=t,bound=x["bound"])
            self.move(t,"IGNITION")
        elif phase=="PRE_MOVE":
            if x["pre"]:a["pre_last"]=t
            if abs(x["ext"])>1.2 or t-a["pre_last"]>=15*M:
                if not triggers:self.close(t,"WATCH_EXPIRED");return
                self.move(t,"TRIGGER_ONLY")
        for r in sorted(triggers,key=lambda v:(v["ts_ms"],v["family"])):
            a["rank"]+=1
            if not a["first"]:a["first"]=r
            first=a["first"]
            a["last"]=max(a["last"],r["ts_ms"])
            a["runner"]|=r["family"]=="RUNNER_RECLAIM"
            self.links.append(dict(trigger=r["trigger_id"],episode=a["id"],rank=a["rank"],
                first=a["rank"]==1,firstFamily=first["family"],lagSec=(r["ts_ms"]-first["ts_ms"])/1000,
                lagATR=s*(r["price_ref"]-first["price_ref"])/x["atr"],phase=a["phase"]))
        if a["phase"]=="FAILED_BREAK":self.close(t,"FAILED_BREAK")

def reconstruct(data,db,asof):
    by=defaultdict(lambda:defaultdict(list))
    for r in db.execute("SELECT * FROM r8_raw_triggers WHERE lane='PATH' ORDER BY ts_ms"):
        by[r["session_id"],r["symbol"],r["direction"]][r["cutoff"]+1].append(dict(r))
    out=[]
    for (session,symbol,side),events in by.items():
        engine=Episode(session,symbol,side)
        missing=set()
        start=min(events)-240*M
        end=min(asof-15000,max(events)+481*M)
        for t in range(start,end+1,M):
            clock=min([t+15000]+[r["ts_ms"] for r in events.get(t,[])])
            x=inputs(data,symbol,clock,engine.sign)
            if not x:missing.add(t)
            engine.step(clock,x,events.get(t,[]))
        exits=[]
        # Phase information is known at +15s. E3 can only exit on a later open.
        for link in engine.links:
            if not link["first"]:continue
            r=next(r for rows in events.values() for r in rows if r["trigger_id"]==link["trigger"])
            anchor=(r["ts_ms"]//M+1)*M
            times=[v["ts"] for v in engine.transitions if v["episode"]==link["episode"] and v["phase"]=="EXHAUSTION"]
            for h in HORIZONS:
                if anchor+h*M>asof or any(t in missing for t in range(anchor,anchor+h*M,M)):continue
                bars=data[0][symbol].path(anchor,h)
                if not bars or not r["atr15m"] or any(b.receipt>asof for b in bars):continue
                path=[Bar(b.close-M+1,b.o,b.h,b.l,b.c) for b in bars]
                e2,e3=[exit_policy(path,path[0].o,side,r["atr15m"],policy,h,times)
                       for policy in ("E2_PARTIAL_TRAIL","E3_EXH_PROTECT")]
                exits.append(dict(trigger=link["trigger"],horizon=h,e2=e2,e3=e3,givebackSaved=e3-e2))
        out.append(dict(session=session,symbol=symbol,side=side,missingMinutes=len(missing),
                        unassigned=sum(map(len,events.values()))-len(engine.links),
                        links=engine.links,transitions=engine.transitions,exits=exits))
    return out
