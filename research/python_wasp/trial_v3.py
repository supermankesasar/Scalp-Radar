"""All eligible Binance crypto/gold USDT perps; max 15 minutes after bounded setup."""
import argparse
from collections import Counter, deque
from datetime import datetime,timezone
from http.server import ThreadingHTTPServer,BaseHTTPRequestHandler
import threading,time,socket,webbrowser,re,subprocess
from pathlib import Path
import psutil
from .exchange import PublicClient
from .trial import cooldown_seconds,json_bytes
from .trial_v2 import atomic
from .universe_v3 import discover,minute_limit
from .clock_v3 import calibrate
from .integrity_v3 import Store,WS_FINAL,REST_HISTORICAL,REST_PROVISIONAL,VERIFIED,SETTLE_MS,STEP
from .stream_v3 import Feed
from .run import snapshot
from .formulas_v2 import research

GRACE=3500
DEADLINE=15000
REST_MIN_GAP=.25
MAX_RECOVERY=12
MAX_SETUP_SECONDS=12*60
REST_REQUEST_MARGIN_MS=2200

class Rest:
    """One synchronous client, paced; no parallel requests or retry burst."""
    def __init__(self,client,clock,limit):
        self.client=client;self.clock=clock;self.next_at=0;self.blocked=0;self.counts=Counter()
        self.budget=max(1,int(limit*.70));self.minute=None;self.used=0;self.header_used=None
    def reserve(self,weight,deadline):
        minute=int(self.clock.now())//STEP
        if self.minute!=minute:self.minute=minute;self.used=0;self.header_used=None
        if max(self.used,self.header_used or 0)+weight>self.budget:
            wait=((minute+1)*STEP-self.clock.now()+250)/1000
            if deadline is not None and self.clock.now()+wait*1000+REST_REQUEST_MARGIN_MS>deadline:
                raise RuntimeError("REST_WEIGHT_BUDGET")
            time.sleep(max(0,wait))
            self.minute=int(self.clock.now())//STEP;self.used=0;self.header_used=None
        self.used+=weight
    def headers(self):
        headers=self.client.exchange.last_response_headers or {}
        for key,value in headers.items():
            if key.lower()=="x-mbx-used-weight-1m":
                try:self.header_used=int(value);self.counts["last_ip_weight_1m"]=self.header_used
                except (ValueError,TypeError):pass
    def fetch(self,raw_id,cut,limit,deadline=None):
        wait=max(0,self.next_at-time.monotonic())
        if time.monotonic()<self.blocked:raise RuntimeError("REST_COOLDOWN")
        if deadline is not None and self.clock.now()+wait*1000+REST_REQUEST_MARGIN_MS>deadline:raise RuntimeError("REST_DEADLINE_BUDGET")
        time.sleep(wait)
        self.reserve(2 if limit==400 else 1,deadline)
        start=self.clock.now()
        if deadline is not None and start+REST_REQUEST_MARGIN_MS>deadline:raise RuntimeError("REST_DEADLINE_BUDGET")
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
        finally:
            self.headers();self.next_at=time.monotonic()+REST_MIN_GAP

def sync(store,feed,raw_id):
    version,records=feed.changes(raw_id,store.feed_version)
    for rec,conflict in records:
        if conflict:
            # Mark first observation before quarantine so conflict cannot become a gap silently.
            store.put(rec["row"],WS_FINAL,rec["receipt_ms"]);store.conflict(rec["cutoff_ms"])
        elif store.state(rec["cutoff_ms"])!=WS_FINAL:
            store.put(rec["row"],WS_FINAL,rec["receipt_ms"])
    store.feed_version=version

def bootstrap(stores, rest, cut, setup_end, publish):
    pending = deque((symbol, False) for symbol in stores)
    errors = {}
    attempts = 0
    while pending:
        now = time.monotonic()
        ready_at = max(now, rest.blocked, rest.next_at)
        if ready_at + REST_REQUEST_MARGIN_MS / 1000 > setup_end:
            reason = "SETUP_COOLDOWN_EXCEEDS_BUDGET" if rest.blocked > now else "SETUP_BUDGET_EXHAUSTED"
            for symbol, _ in pending:
                errors.setdefault(symbol, reason)
            break
        if ready_at > now:
            time.sleep(ready_at - now)
        symbol, retried = pending.popleft()
        store = stores[symbol]
        try:
            remaining_ms = (setup_end - time.monotonic()) * 1000
            raw, request, receipt = rest.fetch(symbol, cut, 400, rest.clock.now() + remaining_ms)
            for row in raw:
                close = int(row[6]) + 1
                if close <= min(cut, request - SETTLE_MS):
                    store.put(row, REST_HISTORICAL, receipt)
            if store.signature(cut, receipt) is None:
                errors[symbol] = "INSUFFICIENT_BOOTSTRAP"
            else:
                errors.pop(symbol, None)
        except Exception as exc:
            errors[symbol] = f"{type(exc).__name__}: {exc}"[:180]
            if not retried and rest.blocked > time.monotonic():
                pending.append((symbol, True))
        attempts += 1
        if attempts % 25 == 0 or not pending:
            publish({"status": "BOOTSTRAP", "bootstrap_attempted": attempts,
                     "bootstrap_total": len(stores), "bootstrap_errors_count": len(errors),
                     "rest": dict(rest.counts)})
    return errors

def recovery_targets(stores, feed, order, boot_errors, cut, now):
    candidates = []
    for symbol in order:
        store = stores[symbol]
        sync(store, feed, symbol)
        gaps = store.missing(cut)
        if symbol in boot_errors and len(gaps) > MAX_RECOVERY:
            # Single-row recovery cannot replace a missing historical bootstrap.
            continue
        if gaps and gaps[0] + SETTLE_MS <= now:
            candidates.append((len(gaps), symbol, gaps[0]))
    # Prefer windows that can be restored with fewer reads. Preserve rotation for ties.
    candidates.sort(key=lambda candidate: candidate[0])
    return [(symbol, target) for _, symbol, target in candidates]

def collect_ready_until(order, results, checked, stores, feed, cut, until,
                        now, active, pause, decide):
    """Keep processing verified arrivals until the existing deadline, not REST completion."""
    while len(results) < len(order) and now() < until and active():
        for symbol in order:
            if now() >= until or not active():
                break
            if symbol in results:
                continue
            st = stores[symbol]
            sync(st, feed, symbol)
            if st.state(cut) not in VERIFIED:
                continue
            version = (st.feed_version, st.rows.get(cut))
            if checked.get(symbol) == version:
                continue
            checked[symbol] = version
            event = decide(symbol, cut)
            if event["status"] != "WAIT":
                results[symbol] = event
        if len(results) < len(order):
            pause(min(until, now() + 25))


def late_previous_census(feed, symbols, cut, prior_missing):
    """Audit delayed finals without rewriting the previous cycle's decision."""
    recovered = {}
    for symbol in symbols:
        if symbol not in prior_missing:
            continue
        item = feed.record(symbol, cut)
        if item and not item[1]:
            rec = item[0]
            recovered[symbol] = {"receipt_ms": rec["receipt_ms"],
                                 "source_ms": rec["source_ms"],
                                 "age_ms": rec["receipt_ms"] - cut}
    return recovered


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--minutes",type=int,choices=range(1,16),default=15)
    p.add_argument("--no-browser",action="store_true")
    p.add_argument("--run-id",help="Optional unique v3 timestamp ID from launcher")
    a=p.parse_args()
    for port in (8765,8766,8799,8801):
        with socket.socket() as s:
            s.settimeout(.3)
            if s.connect_ex(("127.0.0.1",port))==0:raise SystemExit("Stop other scanners, port "+str(port))
    run_id=a.run_id or datetime.now(timezone.utc).strftime("v3-%Y%m%dT%H%M%S_%fZ")
    if not re.fullmatch(r"v3-\d{8}T\d{6}_\d{6}Z",run_id):p.error("Invalid run ID")
    folder=Path("hybrid-trials")/run_id
    folder.mkdir(parents=True)
    path=folder/"hybrid-v3-status.json";state={"schema":"hybrid-v3-status","status":"SETUP","signalAvailable":False,"events":[],"counts":{}}
    try:
        state["source_commit"]=subprocess.check_output(["git","rev-parse","HEAD"],text=True).strip()
    except (OSError,subprocess.CalledProcessError):state["source_commit"]=None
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
        setup_wall=time.time_ns()/1e6
        setup_end=time.monotonic()+MAX_SETUP_SECONDS
        info=client.exchange.fapiPublicGetExchangeInfo()
        metadata,excluded=discover(info)
        ids={s:s for s in metadata};stores={s:Store() for s in ids}
        planned=list(ids)
        clock=calibrate(client.exchange.fapiPublicGetTime)
        rest=Rest(client,clock,minute_limit(info))
        feed=Feed(ids.values(),clock);feed.start()
        publish({"discovery":{"planned":len(planned),"eligible":metadata,"excluded":excluded,
                             "cohorts":dict(Counter(m["cohort"] for m in metadata.values())),
                             "weight_limit_per_minute":minute_limit(info)},"clock":clock.report(),
                 "setup_started_wall_ms":setup_wall})
        # Subscribe before a complete rollover; bootstrap the preceding minute.
        # Setup is outside measurement. Missing WS from this rollover remains a real gap.
        first=(int(clock.now())//STEP+2)*STEP
        publish({"status":"BOOTSTRAP_WAIT","first_capture_cut":first})
        while clock.now()<first+GRACE:
            if not clock.healthy():raise RuntimeError("Clock stale during setup")
            time.sleep(min(.25,max(0,(first+GRACE-clock.now())/1000)))
        boot=first-STEP
        boot_errors=bootstrap(stores,rest,boot,setup_end,publish)
        # Keep all planned symbols even if a bootstrap failed; no silent denominator shrink.
        for b in ids:sync(stores[b],feed,ids[b])
        if not clock.healthy():raise RuntimeError("Clock expired during bootstrap")
        cut=(int(clock.now())//STEP+1)*STEP
        while clock.now()<cut:
            time.sleep(min(.1,max(0,(cut-clock.now())/1000)))
        start=clock.now();end=time.monotonic()+a.minutes*60
        deadline=start+a.minutes*60000
        publish({"status":"RUNNING","started_ms":start,"deadline_ms":deadline,"bootstrap_cut":boot,
                 "bootstrap_errors":boot_errors,"setup_elapsed_ms":time.time_ns()/1e6-setup_wall})
        proc=psutil.Process();proc.cpu_percent(None)
        def pause_until(t):
            time.sleep(max(0,min((t-clock.now())/1000,end-time.monotonic())))
        def event(b,cut):
            return {"exchange":"binanceusdm","symbol":b,"cohort":metadata[b]["cohort"],"cutoff_ms":cut,"status":"WAIT"}
        def decide(b,cut):
            e=event(b,cut);st=stores[b];sync(st,feed,ids[b])
            now=clock.now();kind=st.state(cut)
            if now>=min(cut+DEADLINE,deadline):return dict(e,reason="DEADLINE",source=kind)
            if not clock.healthy():return dict(e,reason="CLOCK_UNCERTAIN")
            cache_start=time.perf_counter()
            raw,stamp=st.window_and_signature(cut,now)
            cache_ms=(time.perf_counter()-cache_start)*1000
            if raw is None:return dict(e,reason="BOOTSTRAP_INCOMPLETE" if b in boot_errors else "UNVERIFIED_WINDOW",source=kind)
            t=time.perf_counter()
            formula_start=clock.now()
            try:
                s=snapshot([r[:6] for r in raw],"1m",cut,{"source":kind,"exchange":"binanceusdm","symbol":b,"volumeUnit":"BASE_NATIVE"})
                f=research(raw,cut)
                formula_ms=(time.perf_counter()-t)*1000
                # Recheck conflicts before recording the decision timestamp.
                verify_start=time.perf_counter()
                sync(st,feed,ids[b])
                if stamp!=st.signature(cut,clock.now()):return dict(e,reason="REVISION_DURING_COMPUTE",source=kind)
                item=feed.record(ids[b],cut)
                if item and item[1]:return dict(e,reason="REVISION_DURING_COMPUTE",source=kind)
                rec=item[0] if item else {}
                if not clock.healthy():return dict(e,reason="CLOCK_UNCERTAIN",source=kind)
                done=clock.now()
                verify_ms=(time.perf_counter()-verify_start)*1000
                return dict(e,status="OK" if done<=min(cut+DEADLINE,deadline) else "LATE",source=kind,
                            decision_ms=done,decision_wall_ms=time.time_ns()/1e6,decision_mono_ns=time.monotonic_ns(),
                            receipt_ms=rec.get("receipt_ms",st.rows[cut][2]),receipt_wall_ms=rec.get("receipt_wall_ms"),
                            receipt_mono_ns=rec.get("receipt_mono_ns"),source_ms=rec.get("source_ms"),
                            age_ms=done-cut,compute_ms=(time.perf_counter()-t)*1000,
                            cache_ms=cache_ms,formula_ms=formula_ms,verify_ms=verify_ms,formula_start_ms=formula_start,
                            snapshot=s,research=f)
            except Exception as exc:return dict(e,status="ERROR",reason=str(exc)[:180])
        previous_missing = set()
        previous_cut = None
        while cut+DEADLINE<=deadline and time.monotonic()<end:
            pause_until(cut)
            if time.monotonic()>=end:break
            cycles+=1
            results={}
            order=planned[(cycles*97)%len(planned):]+planned[:(cycles*97)%len(planned)]
            checked = {}
            def collect_ready(until):
                collect_ready_until(order, results, checked, stores, feed, cut,
                                    min(until, deadline), clock.now,
                                    lambda: time.monotonic() < end, pause_until, decide)
            # Process ready symbols immediately, rotate order to avoid permanent starvation.
            # All universe denominators remain fixed regardless of deadline.
            collect_ready(cut+GRACE)
            publish({"cycle":cycles,"cutoff_ms":cut,"events":list(results.values()),"phase":"GRACE"})
            # Continue consuming WS during the REST settlement wait.
            collect_ready(cut+SETTLE_MS)
            for b in order:
                if clock.now()>=min(cut+DEADLINE,deadline) or time.monotonic()>=end:break
                if b not in results:
                    e=decide(b,cut)
                    if e["status"]!="WAIT":results[b]=e
            recovery=[];n=0
            # Smallest gaps first across pairs, with rotating ties. Two independent
            # settled reads (or a later final WS) are required for a recovered row.
            order=list(ids);rotation=(cycles*MAX_RECOVERY)%len(order)
            order=order[rotation:]+order[:rotation]
            for b,target in recovery_targets(stores,feed,order,boot_errors,cut,clock.now()):
                now_mono=time.monotonic()
                paced_ms=max(0,rest.next_at-now_mono)*1000
                if (n>=MAX_RECOVERY or now_mono>=end or now_mono<rest.blocked
                        or clock.now()+paced_ms+REST_REQUEST_MARGIN_MS>min(cut+DEADLINE,deadline)):break
                st=stores[b];sync(st,feed,ids[b])
                if target not in st.missing(cut):continue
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
                    if time.monotonic()<rest.blocked or str(exc) in ("REST_DEADLINE_BUDGET","REST_WEIGHT_BUDGET"):break

            # REST may be unavailable/cooldown-blocked or finish before the deadline.
            # Do not close the cycle early: native finals can arrive during this interval.
            checked.clear()  # REST may have changed a historical gap without a feed version change.
            collect_ready(cut+DEADLINE)
            for b in order:
                if b not in results:
                    st=stores[b]
                    sync(st,feed,b)
                    kind=st.state(cut)
                    reason=("CLOCK_UNCERTAIN" if not clock.healthy() else
                            "UNVERIFIED_WINDOW" if st.signature(cut,clock.now()) is None else
                            "DEADLINE_UNPROCESSED")
                    if reason=="UNVERIFIED_WINDOW" and b in boot_errors:
                        reason="BOOTSTRAP_INCOMPLETE"
                    results[b]=dict(event(b,cut),reason=reason,source=kind)
            coverage={"eligible":len(ids),"planned":len(planned),"ws_2000":0,"ws_3500":0,"ws_final":0,
                      "cohorts":{k:{"eligible":sum(m["cohort"]==k for m in metadata.values()),"ws_final":0,
                                    "ws_2000":0,"ws_3500":0,"ok":0} for k in ("CRYPTO","GOLD")}}
            finals={}
            for b in ids:
                item=feed.record(ids[b],cut)
                rec=item[0] if item and not item[1] else None
                if item:finals[b]={**item[0],"conflict":item[1]}
                if rec:
                    coverage["ws_final"]+=1
                    coverage["ws_2000"]+=int(rec["receipt_ms"]<=cut+2000)
                    coverage["ws_3500"]+=int(rec["receipt_ms"]<=cut+GRACE)
                    c=coverage["cohorts"][metadata[b]["cohort"]]
                    c["ws_final"]+=1;c["ws_2000"]+=int(rec["receipt_ms"]<=cut+2000)
                    c["ws_3500"]+=int(rec["receipt_ms"]<=cut+GRACE)
                coverage["cohorts"][metadata[b]["cohort"]]["ok"]+=int(results[b]["status"]=="OK")
            late_previous = late_previous_census(feed, planned, previous_cut, previous_missing) if previous_cut is not None else {}
            late_audit = {"cutoff_ms": previous_cut, "missing_at_census": len(previous_missing),
                          "recovered_by_next_census": len(late_previous), "arrivals": late_previous}
            previous_cut = cut
            previous_missing = {b for b in planned if b not in finals or finals[b]["conflict"]}
            shard_coverage = []
            sorted_ids = sorted(ids)
            for i in range(0,len(sorted_ids),400):
                lane = sorted_ids[i:i+400]
                received = [b for b in lane if b in finals and not finals[b]["conflict"]]
                shard_coverage.append({"lane":i//400,"planned":len(lane),"ws_final":len(received),
                                       "ws_by_deadline":sum(finals[b]["receipt_ms"]<=cut+DEADLINE for b in received)})
            coverage["shards"] = shard_coverage
            events=[results[b] for b in planned]
            counts.update(e["status"] for e in events)
            revisions={b:st.revisions[:] for b,st in stores.items() if st.revisions}
            for st in stores.values():st.revisions.clear()
            row={"cycle":cycles,"cutoff_ms":cut,"events":events,"coverage":coverage,"recovery":recovery,
                 "revisions":revisions,"finals":finals,"late_previous":late_audit,"clock":clock.report(),"ws":feed.status(),"rest":dict(rest.counts),
                 "counts":dict(counts),"resources":{"processCpuPct":proc.cpu_percent(None),"rssBytes":proc.memory_info().rss}}
            with (folder/"cycles.jsonl").open("a",encoding="utf-8") as f:f.write(json_bytes(row).decode()+"\n")
            publish({**row,"phase":"COMPLETE"})
            print("Cycle",cycles,coverage,dict(counts),flush=True)
            cut+=STEP
            # Explicit accounting for any complete measurement cut crossed by output overhead.
            while cut+DEADLINE<=deadline and clock.now()>cut+DEADLINE:
                cycles+=1
                missed=[dict(event(b,cut),reason="SCHEDULER_OVERRUN") for b in planned]
                counts["WAIT"]+=len(missed)
                row={"cycle":cycles,"cutoff_ms":cut,"events":missed,"coverage":{"planned":len(planned),
                     "eligible":len(ids),"ws_final":None},"counts":dict(counts),"phase":"OVERRUN"}
                with (folder/"cycles.jsonl").open("a",encoding="utf-8") as f:f.write(json_bytes(row).decode()+"\n")
                publish(row);cut+=STEP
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
