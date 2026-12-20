"""Swing outcome audit core. Only dq_status=OK data may enter statistics.

S1/S2 selection and independent replication are not enabled until OI parity
and historical cohort construction are available. No production writes.
"""
import sqlite3
from pathlib import Path
from contextlib import closing
from eval_r8 import Bar,full_bars,path_stats
from swing_backfill import HOUR

SWING_HORIZONS_HOURS=(4,8,12,24,48,72,168)
EMBARGO_HOURS=168
EMBARGO_BARS_4H=42


def split_eligible(entry,horizon,split_ts,partition):
    if horizon not in SWING_HORIZONS_HOURS:
        raise ValueError("invalid horizon")
    if partition=="discovery":
        return entry+horizon*HOUR<=split_ts
    if partition=="holdout":
        return entry>=split_ts+EMBARGO_HOURS*HOUR
    raise ValueError("invalid partition")


def bars(db,symbol,tf,start,end):
    return [Bar(*r) for r in db.execute(
        "SELECT open_ts,o,h,l,c FROM swing_bars WHERE symbol=? AND tf=? AND open_ts>=? AND open_ts<? AND dq_status='OK' ORDER BY open_ts",
        (symbol,tf,start,end))]


def metrics(db,symbol,start,end):
    return list(db.execute("SELECT close_ts,oi,oi_usd,source FROM swing_metrics_4h WHERE symbol=? AND close_ts BETWEEN ? AND ? AND dq_status='OK' ORDER BY close_ts",(symbol,start,end)))


def funding_cost(db,symbol,side,entry,exit_ts):
    """Require known regular settlement cadence and coverage; no zero imputation."""
    if side not in ("LONG","SHORT"):
        raise ValueError("invalid direction")
    prior=db.execute("SELECT funding_time,interval_hours FROM swing_funding WHERE symbol=? AND rate_type='Regular' AND dq_status='OK' AND funding_time<=? ORDER BY funding_time DESC LIMIT 1",(symbol,entry)).fetchone()
    after=db.execute("SELECT funding_time,rate,interval_hours FROM swing_funding WHERE symbol=? AND rate_type='Regular' AND dq_status='OK' AND funding_time>? ORDER BY funding_time",(symbol,entry)).fetchall()
    if prior is None or not after:
        return None
    if db.execute("SELECT 1 FROM swing_funding WHERE symbol=? AND dq_status!='OK' AND funding_time BETWEEN ? AND ? LIMIT 1",(symbol,prior[0],exit_ts)).fetchone():
        return None
    cost=0.
    prev=prior[0]
    for ts,rate,interval in after:
        if interval is None or interval not in (1,2,4,8) or ts-prev!=interval*HOUR:
            return None
        if ts>exit_ts:
            return (1 if side=="LONG" else -1)*100*cost
        cost+=rate
        prev=ts
    return None


def evaluate_entry(db,symbol,side,entry,atr,horizon):
    if horizon not in SWING_HORIZONS_HOURS:
        raise ValueError("invalid horizon")
    end=entry+horizon*HOUR
    # Native 4h path; ambiguity is explicitly same-4h bar, never 1m.
    path=full_bars(bars(db,symbol,"4h",entry,end),entry,end,4*HOUR)
    if path is None:
        return {"status":"INCOMPLETE","horizon_hours":horizon}
    result=path_stats(path,path[0].o,side,atr)
    funding=funding_cost(db,symbol,side,entry,end)
    result.update(status="OBSERVED",path_resolution="4h",horizon_hours=horizon,
                  funding_cost_pct=funding,net_with_funding_pct=None if funding is None else result["gross"]-.20-funding)
    return result


def main():
    import argparse,json
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--history",required=True)
    a=p.parse_args()
    with closing(sqlite3.connect(Path(a.history).resolve().as_uri()+"?mode=ro",uri=True)) as db:
        out={t:dict(db.execute(f"SELECT dq_status,COUNT(*) FROM {t} GROUP BY dq_status")) for t in ("swing_bars","swing_metrics_4h","swing_funding")}
        print(json.dumps({"status":"INTEGRITY_ONLY","horizons_hours":SWING_HORIZONS_HOURS,"counts":out,"quarantines":dict(db.execute("SELECT reason_code,COUNT(*) FROM swing_quarantine GROUP BY reason_code"))},indent=2))

if __name__=="__main__":
    main()
