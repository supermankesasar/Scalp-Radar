"""Isolated Binance clock/finality trial; 24 planned pairs, max 15 minutes."""
import argparse
from collections import Counter
from datetime import datetime,timezone
from http.server import ThreadingHTTPServer,BaseHTTPRequestHandler
import threading,time,socket,webbrowser
from pathlib import Path
import psutil
from .exchange import PublicClient
from .trial import cooldown_seconds,json_bytes
from .trial_v2 import BASES,symbol,atomic
from .clock_v3 import calibrate
from .integrity_v3 import Store,WS_FINAL,REST_HISTORICAL,REST_PROVISIONAL,SETTLE_MS,STEP
from .stream_v3 import Feed
from .run import snapshot
from .formulas_v2 import research

GRACE=3500
DEADLINE=15000
REST_MIN_GAP=.25
MAX_RECOVERY=12

class Rest:
    """One synchronous client, paced; no parallel requests or retry burst."""
    def __init__(self,client,clock):
        self.client=client;self.clock=clock;self.next_at=0;self.blocked=0;self.counts=Counter()
    def fetch(self,raw_id,cut,limit,deadline=None):
        wait=max(0,self.next_at-time.monotonic())
        if time.monotonic()<self.blocked:raise RuntimeError("REST_COOLDOWN")
        if deadline is not None and self.clock.now()+wait*1000+2200>deadline:raise RuntimeError("REST_DEADLINE_BUDGET")
        time.sleep(wait)
        start=self.clock.now()
        params={"symbol":raw_id,"interval":"1m","endTime":cut-1,"limit":limit}
        if limit==1:params["startTime"]=cut-STEP
        self.counts["requests"]+=1
        self.counts["estimated_kline_weight"]+=2 if limit==400 else 1
        try:
            raw=self.client.exchange.fapiPublicGetKlines(params)
            receipt=self.clock.now()
            return raw,start,receipt
        except Exception as e:
            self.counts["errors"]+=1
            delay=cooldown_seconds(e)
            if delay:self.blocked=time.monotonic()+delay
            raise
        finally:self.next_at=time.monotonic()+REST_MIN_GAP

def sync(store,feed,raw_id):
    for rec,conflict in feed.records(raw_id):
        if conflict:
            # Mark first observation before quarantine so conflict cannot become a gap silently.
            store.put(rec["row"],WS_FINAL,rec["receipt_ms"]);store.conflict(rec["cutoff_ms"])
        elif store.state(rec["cutoff_ms"])!=WS_FINAL:
            store.put(rec["row"],WS_FINAL,rec["receipt_ms"])

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--minutes",type=int,choices=range(1,16),default=15)
    p.add_argument("--no-browser",action="store_true")
    a=p.parse_args()
    for port in (8765,8766,8799,8801):
        with socket.socket() as s:
            s.settimeout(.3)
            if s.connect_ex(("127.0.0.1",port))==0:raise SystemExit("Stop other scanners, port "+str(port))
    folder=Path("hybrid-trials")/datetime.now(timezone.utc).strftime("v3-%Y%m%dT%H%M%S_%fZ")
    folder.mkdir(parents=True)
    path=folder/"hybrid-v3-status.json";state={"schema":"hybrid-v3-status","status":"SETUP","signalAvailable":False,"events":[],"counts":{}}
    lock=threading.Lock()
    def publish(data):
        with lock:state.update(data);atomic(path,state)
    page=Path(__file__).with_name("trial_v3.html").read_bytes()
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path=="/":body,typ=page,"text/html; charset=utf-8"
            elif self.path=="/api/status":
                with lock:body=json_bytes(state)
                typ="application/json"
            else:self.send_error(404);return
            self.send_response(200);self.send_header("Content-Type",typ)
            self.send_header("Cache-Control","no-store");self.send_header("Content-Length",str(len(body)));self.end_headers();self.wfile.write(body)
        def log_message(self,*args):pass
    server=ThreadingHTTPServer(("127.0.0.1",8801),Handler)
    threading.Thread(target=server.serve_forever,daemon=True).start()
    if not a.no_browser:threading.Thread(target=webbrowser.open,args=("http://127.0.0.1:8801",),daemon=True).start()
    feed=None;rest=None;clock=None;cycles=0;counts=Counter();failure=None
    try:
        client=PublicClient("binanceusdm")
        client.exchange.timeout=2000
        ids={};missing={};stores={}
        for b in BASES:
            try:
                m=client.market(symbol(b));info=m.get("info",{})
                if info.get("status")!="TRADING" or info.get("contractType")!="PERPETUAL":
                    raise ValueError("Not TRADING PERPETUAL")
                ids[b]=m["id"];stores[b]=Store()
            except Exception as e:
                if cooldown_seconds(e):raise
                missing[b]=str(e)[:180]
        if not ids:raise RuntimeError("No eligible Binance pairs")
        clock=calibrate(client.exchange.fapiPublicGetTime)
        rest=Rest(client,clock)
        feed=Feed(ids.values(),clock);feed.start()
        publish({"discovery":{"planned":BASES,"eligible":ids,"missing":missing},"clock":clock.report()})
        # Subscribe before a complete rollover; bootstrap the preceding minute.
        # Setup is outside measurement. Missing WS from this rollover remains a real gap.
        first=(int(clock.now())//STEP+2)*STEP
        publish({"status":"BOOTSTRAP_WAIT","first_capture_cut":first})
        while clock.now()<first+GRACE:
            if not clock.healthy():raise RuntimeError("Clock stale during setup")
            time.sleep(min(.25,max(0,(first+GRACE-clock.now())/1000)))
        boot=first-STEP
        boot_errors={}
        for b,raw_id in ids.items():
            try:
                raw,start,receipt=rest.fetch(raw_id,boot,400)
                for row in raw:
                    if int(row[6])+1<=boot and int(row[6])+1<=start-SETTLE_MS:
                        stores[b].put(row,REST_HISTORICAL,receipt)
            except Exception as e:boot_errors[b]=str(e)[:180]
        start=clock.now();end=time.monotonic()+a.minutes*60
        deadline=start+a.minutes*60000
        cut=(int(start)//STEP+1)*STEP
        publish({"status":"RUNNING","started_ms":start,"deadline_ms":deadline,"bootstrap_cut":boot,"bootstrap_errors":boot_errors})
        proc=psutil.Process();proc.cpu_percent(None)
        def pause_until(t):
            time.sleep(max(0,min((t-clock.now())/1000,end-time.monotonic())))
        def event(b,cut):
            return {"exchange":"binanceusdm","symbol":symbol(b),"cutoff_ms":cut,"status":"WAIT"}
        def decide(b,cut):
            e=event(b,cut);st=stores[b];sync(st,feed,ids[b])
            now=clock.now();kind=st.state(cut)
            if now>min(cut+DEADLINE,deadline):return dict(e,reason="DEADLINE",source=kind)
            if not clock.healthy():return dict(e,reason="CLOCK_UNCERTAIN")
            raw=st.window(cut,now)
            if raw is None:return dict(e,reason="UNVERIFIED_WINDOW",source=kind)
            stamp=st.signature(cut,now)
            t=time.perf_counter()
            try:
                s=snapshot([r[:6] for r in raw],"1m",cut,{"source":kind,"exchange":"binanceusdm","symbol":symbol(b),"volumeUnit":"BASE_NATIVE"})
                f=research(raw,cut);done=clock.now()
                # Recheck any conflict that arrived during compute before publishing.
                sync(st,feed,ids[b])
                if stamp!=st.signature(cut,done):return dict(e,reason="REVISION_DURING_COMPUTE",source=kind)
                rec=next((r for r,conflict in feed.records(ids[b]) if r["cutoff_ms"]==cut and not conflict),{})
                return dict(e,status="OK" if done<=min(cut+DEADLINE,deadline) else "LATE",source=kind,
                            decision_ms=done,decision_wall_ms=time.time_ns()/1e6,decision_mono_ns=time.monotonic_ns(),
                            receipt_ms=rec.get("receipt_ms",st.rows[cut][2]),receipt_wall_ms=rec.get("receipt_wall_ms"),
                            receipt_mono_ns=rec.get("receipt_mono_ns"),source_ms=rec.get("source_ms"),
                            age_ms=done-cut,compute_ms=(time.perf_counter()-t)*1000,snapshot=s,research=f)
            except Exception as exc:return dict(e,status="ERROR",reason=str(exc)[:180])
        while cut+DEADLINE<=deadline and time.monotonic()<end:
            pause_until(cut)
            if time.monotonic()>=end:break
            cycles+=1
            results={b:dict(event(b,cut),reason=missing[b]) for b in missing}
            # Rolling calculation of ready pairs; partial dashboard snapshot at grace.
            while clock.now()<cut+GRACE and time.monotonic()<end:
                for b in ids:
                    if b in results:continue
                    sync(stores[b],feed,ids[b])
                    if stores[b].state(cut)==WS_FINAL:
                        e=decide(b,cut)
                        if e["status"]!="WAIT":results[b]=e
                time.sleep(.025)
            for b in ids:
                if b not in results:
                    e=decide(b,cut)
                    if e["status"]!="WAIT":results[b]=e
            publish({"cycle":cycles,"cutoff_ms":cut,"events":list(results.values()),"phase":"GRACE"})
            # Wait for the experimental settlement lower bound; never use early REST as final.
            pause_until(cut+SETTLE_MS)
            recovery=[];n=0
            # Round robin across pairs, oldest unresolved gap first. Two independent settled
            # reads (or a later final WS) are required for a recovered row.
            order=list(ids);rotation=(cycles*MAX_RECOVERY)%len(order)
            order=order[rotation:]+order[:rotation]
            for b in order:
                if n>=MAX_RECOVERY or clock.now()+2200>min(cut+DEADLINE,deadline) or time.monotonic()>=end:break
                st=stores[b];sync(st,feed,ids[b]);gaps=st.missing(cut)
                if not gaps:continue
                target=gaps[0]
                if target+SETTLE_MS>clock.now():continue
                n+=1
                try:
                    raw,req,receipt=rest.fetch(ids[b],target,1,min(cut+DEADLINE,deadline))
                    if len(raw)!=1 or int(raw[0][6])+1!=target:raise ValueError("Wrong REST cutoff")
                    before=st.state(target)
                    status=st.put(raw[0],"REST",receipt,req)
                    recovery.append({"symbol":b,"cutoff_ms":target,"request_ms":req,"receipt_ms":receipt,
                                     "previous_state":before,"state":status,"raw":raw[0]})
                except Exception as exc:
                    recovery.append({"symbol":b,"cutoff_ms":target,"error":str(exc)[:180]})
                    if time.monotonic()<rest.blocked:break
            for b in ids:
                if b not in results:results[b]=decide(b,cut)
            coverage={"eligible":len(ids),"planned":len(BASES),"ws_2000":0,"ws_3500":0,"ws_final":0}
            finals={}
            for b in ids:
                item=next(((r,c) for r,c in feed.records(ids[b]) if r["cutoff_ms"]==cut),None)
                rec=item[0] if item and not item[1] else None
                if item:finals[b]={**item[0],"conflict":item[1]}
                if rec:
                    coverage["ws_final"]+=1
                    coverage["ws_2000"]+=int(rec["receipt_ms"]<=cut+2000)
                    coverage["ws_3500"]+=int(rec["receipt_ms"]<=cut+GRACE)
            events=[results[b] for b in BASES]
            counts.update(e["status"] for e in events)
            revisions={b:st.revisions[:] for b,st in stores.items() if st.revisions}
            for st in stores.values():st.revisions.clear()
            row={"cycle":cycles,"cutoff_ms":cut,"events":events,"coverage":coverage,"recovery":recovery,
                 "revisions":revisions,"finals":finals,"clock":clock.report(),"ws":feed.status(),"rest":dict(rest.counts),
                 "counts":dict(counts),"resources":{"processCpuPct":proc.cpu_percent(None),"rssBytes":proc.memory_info().rss}}
            with (folder/"cycles.jsonl").open("a",encoding="utf-8") as f:f.write(json_bytes(row).decode()+"\n")
            publish({**row,"phase":"COMPLETE"})
            print("Cycle",cycles,coverage,dict(counts),flush=True)
            cut+=STEP
        time.sleep(max(0,end-time.monotonic()))
    except KeyboardInterrupt:failure="USER_STOP"
    except Exception as exc:failure=str(exc)[:300];raise
    finally:
        if feed:feed.stop()
        publish({"status":"FAILED" if failure and failure!="USER_STOP" else "STOPPED" if failure else "FINISHED",
                 "error":failure,"finished_wall_ms":time.time_ns()/1e6,"cycles":cycles,
                 "counts":dict(counts),"ws":feed.status() if feed else {},"rest":dict(rest.counts) if rest else {}})
        atomic(folder/"summary.json",state);server.shutdown();server.server_close()
        print("Saved:",folder.resolve(),flush=True)

if __name__=="__main__":main()
