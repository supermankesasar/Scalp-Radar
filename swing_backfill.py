"""Separate, resumable public Binance Swing history. No scanner/production writes.

A REST sync is deliberately explicit (symbols and dates), sequential and
conservative. Archive metrics must pass SHA256 and a separate parity proof
before use; unresolved archives are recorded in quarantine, not interpolated.
"""
import argparse
import csv
import hashlib
import io
import json
import math
import re
import sqlite3
import time
import zipfile
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import urlopen, Request
from urllib.error import HTTPError

from candle_recovery import valid_kline
from rest_guard import RestGuard
from r8_shadow import separate_path

HOUR=3600000
TF={"1h":HOUR,"4h":4*HOUR,"1d":24*HOUR}


def schema(db):
    db.executescript("""
    CREATE TABLE IF NOT EXISTS swing_bars(
        symbol TEXT NOT NULL, tf TEXT NOT NULL, open_ts INTEGER NOT NULL,
        o REAL NOT NULL,h REAL NOT NULL,l REAL NOT NULL,c REAL NOT NULL,
        vol REAL NOT NULL,qvol REAL NOT NULL,taker_buy_q REAL NOT NULL,
        dq_status TEXT NOT NULL CHECK(dq_status IN ('OK','QUARANTINED')),
        PRIMARY KEY(symbol,tf,open_ts));
    CREATE TABLE IF NOT EXISTS swing_metrics_4h(
        symbol TEXT NOT NULL, close_ts INTEGER NOT NULL, oi REAL, oi_usd REAL,
        top_pos_ls REAL,taker_ls REAL,source TEXT NOT NULL,checksum_ok INTEGER,
        dq_status TEXT NOT NULL CHECK(dq_status IN ('OK','QUARANTINED')),
        PRIMARY KEY(symbol,close_ts));
    CREATE TABLE IF NOT EXISTS swing_funding(
        symbol TEXT NOT NULL,funding_time INTEGER NOT NULL,rate REAL NOT NULL,
        rate_type TEXT NOT NULL,interval_hours REAL,
        dq_status TEXT NOT NULL CHECK(dq_status IN ('OK','QUARANTINED')),
        PRIMARY KEY(symbol,funding_time,rate_type));
    CREATE TABLE IF NOT EXISTS swing_sync_state(
        symbol TEXT NOT NULL,dataset TEXT NOT NULL,last_ts INTEGER NOT NULL,
        updated_at TEXT NOT NULL,last_error TEXT,PRIMARY KEY(symbol,dataset));
    CREATE TABLE IF NOT EXISTS swing_quarantine(
        id INTEGER PRIMARY KEY AUTOINCREMENT,symbol TEXT NOT NULL,
        dataset TEXT NOT NULL,file_or_range TEXT NOT NULL,
        reason_code TEXT NOT NULL,detail TEXT,detected_at TEXT NOT NULL,
        status TEXT NOT NULL DEFAULT 'QUARANTINED');
    """)


def now_iso():
    return datetime.now(timezone.utc).isoformat()


def quarantine(db,symbol,dataset,location,reason,detail=""):
    db.execute("INSERT INTO swing_quarantine(symbol,dataset,file_or_range,reason_code,detail,detected_at) VALUES(?,?,?,?,?,?)",
               (symbol,dataset,str(location),reason,str(detail)[:500],now_iso()))


def monotonic(stamps):
    return all(a<b for a,b in zip(stamps,stamps[1:]))


def checkpoint(db,symbol,dataset,cursor):
    db.execute("INSERT INTO swing_sync_state VALUES(?,?,?,?,NULL) ON CONFLICT(symbol,dataset) DO UPDATE SET last_ts=excluded.last_ts,updated_at=excluded.updated_at,last_error=NULL",(symbol,dataset,cursor,now_iso()))


def cursor_for(db,symbol,dataset,start):
    r=db.execute("SELECT last_ts FROM swing_sync_state WHERE symbol=? AND dataset=?",(symbol,dataset)).fetchone()
    return max(start,r[0]) if r else start


def ingest_klines(db,symbol,tf,rows,start,end):
    """Whole batch fails closed; no fabricated continuation or partial current bar."""
    step=TF[tf]
    loc=f"{tf}:{start}:{end}"
    try:
        stamps=[int(r[0]) for r in rows]
        if not monotonic(stamps):
            quarantine(db,symbol,"klines",loc,"TIMESTAMP_NON_MONOTONIC")
            return False
        if any(not valid_kline(r,step) or float(r[10])>float(r[7])+1e-6 for r in rows):
            quarantine(db,symbol,"klines",loc,"VALUE_INVALID")
            return False
        if any(t<start or t+step>end for t in stamps):
            quarantine(db,symbol,"klines",loc,"TIMESTAMP_SKEW")
            return False
        db.executemany("INSERT OR IGNORE INTO swing_bars VALUES(?,?,?,?,?,?,?,?,?,?, 'OK')",
            [(symbol,tf,int(r[0]),*(float(r[i]) for i in (1,2,3,4,5,7,10))) for r in rows])
        return True
    except (ValueError,TypeError,IndexError,OverflowError):
        quarantine(db,symbol,"klines",loc,"VALUE_INVALID")
        return False


def ingest_funding(db,symbol,rows,start,end):
    loc=f"{start}:{end}"
    try:
        stamps=[int(r["fundingTime"]) for r in rows]
        # Regular and Special may share a timestamp; order per rate type.
        keys=[(int(r["fundingTime"]),r.get("rateType","UNKNOWN")) for r in rows]
        if len(set(keys))!=len(keys) or any(a>b for a,b in zip(stamps,stamps[1:])):
            quarantine(db,symbol,"funding",loc,"TIMESTAMP_NON_MONOTONIC")
            return False
        if any(not start<=t<end for t in stamps):
            quarantine(db,symbol,"funding",loc,"TIMESTAMP_SKEW")
            return False
        values=[]
        prior=db.execute("SELECT MAX(funding_time) FROM swing_funding WHERE symbol=? AND rate_type='Regular' AND dq_status='OK' AND funding_time<?",(symbol,start)).fetchone()[0]
        for r,t in zip(rows,stamps):
            rate=float(r["fundingRate"])
            kind=r.get("rateType","UNKNOWN")
            if not math.isfinite(rate) or r.get("symbol",symbol)!=symbol:
                raise ValueError("invalid funding value")
            if kind not in ("Regular","Special"):
                quarantine(db,symbol,"funding",f"{t}","ALIGNMENT_UNVERIFIED","rateType absent or unrecognized")
                status="QUARANTINED"
            else:
                status="OK"
            interval=(t-prior)/HOUR if kind=="Regular" and prior is not None else None
            if kind=="Regular":
                prior=t
            values.append((symbol,t,rate,kind,interval,status))
        db.executemany("INSERT OR IGNORE INTO swing_funding VALUES(?,?,?,?,?,?)",values)
        return True
    except (KeyError,ValueError,TypeError,OverflowError) as exc:
        quarantine(db,symbol,"funding",loc,"VALUE_INVALID",exc)
        return False


def verify_metrics_archive(db,symbol,archive,checksum,parity=None):
    """Verify ZIP bytes and exact timestamp parity against REST OI snapshots.

    parity maps aligned UTC millisecond timestamps to (OI, OI USD). The
    archive is not assumed aligned unless actual overlapping observations
    verify the same timestamp convention. Only verified matching timestamps
    are admitted by this initial importer; historical extension awaits a
    validated source-wide parity contract.
    """
    archive=Path(archive)
    raw=archive.read_bytes()
    try:
        expected=Path(checksum).read_text(encoding="utf-8").split()[0].lower()
    except (OSError,IndexError):
        expected=""
    if not re.fullmatch(r"[0-9a-f]{64}",expected) or hashlib.sha256(raw).hexdigest()!=expected:
        quarantine(db,symbol,"metrics",archive.name,"CHECKSUM_FAIL")
        return False
    try:
        with zipfile.ZipFile(io.BytesIO(raw)) as z:
            members=[n for n in z.namelist() if n.endswith(".csv")]
            if len(members)!=1 or z.getinfo(members[0]).file_size>20*1024*1024:
                raise ValueError("invalid metrics archive")
            with z.open(members[0]) as f:
                rows=list(csv.DictReader(io.TextIOWrapper(f,encoding="utf-8-sig")))
        parsed=[]
        for r in rows:
            dt=datetime.fromisoformat(r["create_time"])
            if dt.tzinfo is None:
                dt=dt.replace(tzinfo=timezone.utc)
            t=int(dt.timestamp()*1000)
            oi,usd=float(r["sum_open_interest"]),float(r["sum_open_interest_value"])
            if r["symbol"]!=symbol or not all(math.isfinite(v) and v>0 for v in (oi,usd)):
                raise ValueError("invalid OI value")
            parsed.append((t,oi,usd))
        if not monotonic([r[0] for r in parsed]):
            quarantine(db,symbol,"metrics",archive.name,"TIMESTAMP_NON_MONOTONIC")
            return False
        if not parsed or any(t%(5*60000) for t,_,_ in parsed):
            quarantine(db,symbol,"metrics",archive.name,"TIMESTAMP_SKEW")
            return False
        aligned=[r for r in parsed if r[0]%(4*HOUR)==0]
        if not aligned or parity is None or any(t not in parity or
                not math.isclose(oi,parity[t][0],rel_tol=1e-5) or
                not math.isclose(usd,parity[t][1],rel_tol=1e-5) for t,oi,usd in aligned):
            quarantine(db,symbol,"metrics",archive.name,"ALIGNMENT_UNVERIFIED")
            return False
        db.executemany("INSERT OR IGNORE INTO swing_metrics_4h VALUES(?,?,?,?,NULL,NULL,'ARCHIVE_PARITY',1,'OK')",
                       [(symbol,t,oi,usd) for t,oi,usd in aligned])
        return True
    except (OSError,ValueError,KeyError,TypeError,zipfile.BadZipFile,UnicodeError) as exc:
        quarantine(db,symbol,"metrics",archive.name,"VALUE_INVALID",exc)
        return False


class PublicClient:
    def __init__(self):
        self.guard=RestGuard()
        self.last=0.
    def get(self,endpoint,params):
        # At most one request/second, including funding. The scanner is a
        # separate process, so header headroom is only best effort.
        wait=max(self.guard.remaining(),self.guard.history_delay(endpoint),1-(time.monotonic()-self.last))
        if wait>0:
            time.sleep(wait)
        self.last=time.monotonic()
        try:
            with urlopen(Request("https://fapi.binance.com"+endpoint+"?"+urlencode(params),
                                 headers={"User-Agent":"ScalpRadar-SwingResearch/1.0"}),timeout=30) as response:
                self.guard.observe(response.headers)
                data=json.load(response)
                if endpoint=="/fapi/v1/exchangeInfo":
                    self.guard.observe(response.headers,data)
                return data
        except HTTPError as e:
            if e.code in (418,429):
                self.guard.pause(e.headers)
            raise


def synchronize(db,client,symbol,start,end):
    for tf,step in TF.items():
        dataset="klines:"+tf
        # Cursor tracks completed pages. Reject extending a sync backwards
        # through a cursor; use explicit fresh DB for different research cohort.
        t=cursor_for(db,symbol,dataset,(start+step-1)//step*step)
        limit_end=end//step*step
        while t+step<=limit_end:
            raw=client.get("/fapi/v1/klines",dict(symbol=symbol,interval=tf,startTime=t,endTime=limit_end-1,limit=1000))
            if not isinstance(raw,list):
                raise RuntimeError("invalid kline response")
            if not raw:
                break
            with db:
                ok=ingest_klines(db,symbol,tf,raw,t,limit_end)
                if ok:
                    next_t=int(raw[-1][0])+step
                    checkpoint(db,symbol,dataset,next_t)
            if not ok:
                raise RuntimeError("kline batch quarantined")
            t=next_t
    t=cursor_for(db,symbol,"funding",start)
    while t<end:
        raw=client.get("/fapi/v1/fundingRate",dict(symbol=symbol,startTime=t,endTime=end-1,limit=1000))
        if not isinstance(raw,list):
            raise RuntimeError("invalid funding response")
        if not raw:
            break
        with db:
            ok=ingest_funding(db,symbol,raw,t,end)
            if ok:
                next_t=int(raw[-1]["fundingTime"])+1
                checkpoint(db,symbol,"funding",next_t)
        if not ok:
            raise RuntimeError("funding batch quarantined")
        t=next_t


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--production",required=True)
    p.add_argument("--symbols",nargs="+",required=True)
    p.add_argument("--start",required=True,help="UTC YYYY-MM-DD")
    p.add_argument("--end",required=True,help="exclusive UTC YYYY-MM-DD")
    a=p.parse_args()
    if not Path(a.production).is_file():
        p.error("existing production DB required to select separate location")
    start,end=[int(datetime.strptime(x,"%Y-%m-%d").replace(tzinfo=timezone.utc).timestamp()*1000) for x in (a.start,a.end)]
    if not start<end<=int(time.time()*1000):
        p.error("require past, ordered UTC range")
    path=separate_path(a.production,Path(a.production).resolve().parent/"swing_history.sqlite","swing_history.sqlite")
    client=PublicClient()
    info=client.get("/fapi/v1/exchangeInfo",{})
    eligible={v["symbol"] for v in info["symbols"] if v.get("contractType")=="PERPETUAL" and v.get("underlyingType") in ("COIN","CRYPTO") and v.get("quoteAsset")=="USDT"}
    if any(s not in eligible for s in a.symbols):
        p.error("only explicit Binance regular crypto USDT perpetual symbols")
    with closing(sqlite3.connect(path)) as db:
        schema(db)
        for s in dict.fromkeys(a.symbols):
            synchronize(db,client,s,start,end)
            print("Synced",s,flush=True)
        print("History:",path,"(OHLCV and funding only; OI parity still required for S1/S2)")

if __name__=="__main__":
    main()
