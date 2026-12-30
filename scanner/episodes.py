"""Shadow entry research. No orders, live weights, network or automatic promotion."""
from collections import Counter, defaultdict
import hashlib
import json
import math
from statistics import median

from candle_recovery import valid_kline

MINUTE = 60000
POLICY = "gate-v2-dynamic"
CHECKPOINTS = (5, 15, 30)
CONTINUATION = 60
GRACE = 60 * MINUTE


def encode(obj):
    return json.dumps(obj, separators=(",", ":"), allow_nan=False, sort_keys=True)


def inputs(row, atr_pct, quote_at):
    sign = 1 if row["direction"] == "UP" else -1
    return dict(strength=abs(row["final"]-50), aligned=row["status"] == "ALIGNED",
                volume=row["relVolume5m"], atr=atr_pct, momentum=sign*row["pct15m"]/atr_pct,
                regime="UP" if row["pct60m"] > 0 else "DOWN" if row["pct60m"] < 0 else "FLAT",
                side=row["direction"], quoteAt=quote_at, cutoff=row["mtfScore"]["cutoff"])


def fit(samples, known):
    """One locked reference from complete training blocks only, including losers."""
    if not samples or any(r["known"] > known for r in samples):
        raise ValueError("empty sample or future outcome")
    thresholds = {k: median(r[k] for r in samples) for k in ("strength", "volume", "atr", "momentum")}
    cells = defaultdict(list)
    for r in samples:
        cells[cell(r, thresholds)].append(r)
    estimates = {}
    for key, rows in cells.items():
        by_time = defaultdict(list)
        for row in rows:
            by_time[row["cutoff"]].append(row["mfe"]/row["atr"])
        if len(by_time) < 2:
            continue
        blocks = [median(values) for values in by_time.values()]
        estimates[key] = dict(n=len(rows), blocks=len(blocks), multiple=median(blocks),
                              low=min(blocks), high=max(blocks))
        # At least one observation per decile for a descriptive nearest-rank P90.
        if len(rows) >= 10:
            def p90(values):
                return sorted(values)[math.ceil(.9*len(rows))-1]
            estimates[key].update(risk=p90(abs(r["mae"])/r["atr"] for r in rows),
                                  wick=p90(r["wick"]/r["atr"] for r in rows))
    return dict(policy=POLICY, known=known, n=len(samples), thresholds=thresholds, cells=estimates)


def cell(r, thresholds):
    return "-".join([r["regime"], r["side"]] + [
        "H" if r[k] >= thresholds[k] else "L" for k in ("volume", "atr", "momentum")])


def check_time(gate, x, decision, replay=False):
    reasons = gate["reasons"]
    if not 0 < decision-x["cutoff"] <= MINUTE and "STALE_CANDLE" not in reasons:
        reasons.append("STALE_CANDLE")
    if not replay and (not x["quoteAt"] or not 0 <= decision-x["quoteAt"] <= 10000):
        if "STALE_QUOTE" not in reasons:
            reasons.append("STALE_QUOTE")
    if reasons:
        gate.update(target=None, stop=None)


def select(x, profile, decision, *, replay=False):
    reasons = []
    if x["side"] == "NEUTRAL":
        reasons.append("NEUTRAL")
    if not x["aligned"]:
        reasons.append("MIXED_TF")
    if x["momentum"] <= 0:
        reasons.append("COUNTER_MOVE")
    out = dict(reasons=reasons, target=None, stop=None)
    check_time(out,x,decision,replay)
    if not profile or profile["policy"] != POLICY or profile["known"] >= decision:
        reasons.append("NO_PROFILE")
        return out
    limits = profile["thresholds"]
    reasons.extend(k.upper() for k, limit in limits.items() if x[k] < limit)
    ref = profile["cells"].get(cell(x, limits))
    if not ref:
        reasons.append("NO_HISTORY")
        return out
    out.update(estimate=ref["multiple"]*x["atr"], n=ref["n"], blocks=ref["blocks"],
               range=[ref[k]*x["atr"] for k in ("low", "high")])
    if "risk" in ref and "wick" in ref:
        out.update(risk90=ref["risk"]*x["atr"], wick90=ref["wick"]*x["atr"])
    if out["estimate"] < 3:
        reasons.append("BELOW_3")
    if not reasons:
        out.update(target=3., stop=1.5)
    return out


def dynamic(gate, x, sr):
    """Hypothesis only. A distant zone never stretches the estimated move."""
    if gate["reasons"]:
        return gate
    out = dict(gate, reasons=[])
    upside = x["side"] == "UP"
    barrier = sr["resistance" if upside else "support"]
    invalidation = sr["support" if upside else "resistance"]
    target = gate["estimate"]
    if target < 3 or (not upside and target >= 100):
        out["reasons"].append("TARGET_RANGE")
    if barrier:
        out["obstacle"] = abs(barrier[0]["distancePct"]) < target
    if gate.get("risk90") is None:
        out["reasons"].append("NO_RISK_SAMPLE")
    else:
        structure = abs(invalidation[0]["distancePct"]) if invalidation else 0.
        stop = max(x["atr"], structure+gate["wick90"], gate["risk90"] if not structure else 0.)
        if stop > target or (upside and stop >= 100):
            out["reasons"].append("WIDE_STOP")
        if not out["reasons"]:
            out.update(target=target, stop=stop)
    if out["reasons"]:
        out.update(target=None, stop=None)
    return out


def path_result(bars, start, side, target, stop, minutes):
    """Measured in signed price percent. Never infer intrabar order from OHLC."""
    if not 0 < minutes <= CONTINUATION or side not in ("UP", "DOWN"):
        raise ValueError("invalid episode")
    sign = 1 if side == "UP" else -1
    state, first, recovered, tp_min = "PENDING", None, None, None
    mfe = adverse = wick = 0.
    exit_bounds = None
    checkpoints = {}
    at_exit = None
    for i in range(1, minutes+1):
        bar = bars.get(start+(i-1)*MINUTE)
        if bar is None:
            return None
        if i == 1:
            entry = float(bar[1])
        op, hi, lo, close = (sign*(float(v)/entry-1)*100 for v in bar[1:5])
        best, worst = max(hi, lo), min(hi, lo)
        prior = adverse
        mfe, adverse = max(mfe, best), min(adverse, worst)
        wick = max(wick, min(op, close)-worst)
        hit, loss = best >= target-1e-9, worst <= -stop+1e-9
        if hit and tp_min is None:
            tp_min = i
        if first is None and (hit or loss):
            state = "AMBIGUOUS" if hit and loss else "TARGET" if hit else "STOP"
            first = i
            # Stop is the known threshold, adverse excursion within TP candle is censored.
            exit_bounds = [max(adverse, -stop), prior] if hit else [-stop, -stop]
            at_exit = None if hit else -stop
        elif state == "STOP" and hit and recovered is None:
            recovered = i
        if i in CHECKPOINTS or i == CONTINUATION:
            if i == 30 and state == "PENDING":
                state, at_exit = "TIMEOUT", adverse
            checkpoints[str(i)] = dict(state=state, closePct=close, mfe=mfe, mae=adverse,
                                       hitMinute=first, tpMinute=tp_min, recoveryMinute=recovered,
                                       maeExit=at_exit, maeExitBounds=exit_bounds, wick=wick)
    return dict(state=state, entry=entry, tp=entry*(1+sign*target/100), sl=entry*(1-sign*stop/100),
                hitMinute=first, tpMinute=tp_min, recoveryMinute=recovered, checkpoints=checkpoints)


SCHEMA = """
CREATE TABLE IF NOT EXISTS entry_profiles(id TEXT PRIMARY KEY, policy TEXT, parameters TEXT);
CREATE TABLE IF NOT EXISTS entry_latch(
 revision TEXT, symbol TEXT, profile TEXT, side TEXT, started INTEGER,
 PRIMARY KEY(revision,symbol)) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS entry_episodes(
 revision TEXT, symbol TEXT, decision INTEGER, profile TEXT, side TEXT,
 entry_at INTEGER, plan TEXT, state TEXT, result TEXT, continuation TEXT, next_check INTEGER,
 PRIMARY KEY(revision,symbol,decision)) WITHOUT ROWID;
CREATE INDEX IF NOT EXISTS episode_due ON entry_episodes(next_check) WHERE next_check IS NOT NULL;
CREATE INDEX IF NOT EXISTS episode_recent ON entry_episodes(revision,decision);
CREATE TABLE IF NOT EXISTS entry_windows(
 symbol TEXT, entry_at INTEGER, state TEXT, data TEXT,
 PRIMARY KEY(entry_at,symbol)) WITHOUT ROWID;
CREATE INDEX IF NOT EXISTS window_due ON entry_windows(entry_at) WHERE state='PENDING';
"""


def profile_id(profile):
    return POLICY + "-" + hashlib.sha256(encode(profile).encode()).hexdigest()[:12]


def record(db, revision, snapshot, decision, entry):
    profile = snapshot.get("profile")
    body = encode(profile)
    key = profile_id(profile)
    db.execute("INSERT OR IGNORE INTO entry_profiles VALUES(?,?,?)", (key, POLICY, body))
    latch = {r["symbol"]: r for r in db.execute("SELECT * FROM entry_latch WHERE revision=?", (revision,))}
    rows = []
    for r in snapshot["rows"]:
        if "gate" not in r:
            continue
        s, g, x = r["symbol"], r["gate"], r["features"]
        old = latch.get(s)
        if old and old["started"] >= decision:
            continue
        if (x["cutoff"]+1) % (30*MINUTE) == 0 and entry == x["cutoff"]+MINUTE+1:
            db.execute("INSERT OR IGNORE INTO entry_windows VALUES(?,?,'PENDING',NULL)", (s,entry))
        if g["reasons"]:
            # Lost connectivity is not evidence the underlying setup has reset.
            if old and not set(g["reasons"]).intersection(("STALE_QUOTE","STALE_CANDLE","NO_PROFILE")):
                db.execute("DELETE FROM entry_latch WHERE revision=? AND symbol=?", (revision,s))
        elif not old or (old["side"], old["profile"]) != (x["side"], key):
            plan = encode(dict(g, features=x, mtfScore=r["mtfScore"], sr=r.get("sr")))
            db.execute("INSERT INTO entry_episodes VALUES(?,?,?,?,?,?,?,'PENDING',NULL,NULL,?)",
                       (revision,s,decision,key,x["side"],entry,plan,entry+MINUTE))
            db.execute("INSERT OR REPLACE INTO entry_latch VALUES(?,?,?,?,?)",
                       (revision,s,key,x["side"],decision))
        rows.append((key, ",".join(g["reasons"]) or "ELIGIBLE", revision,s,x["cutoff"],decision))
    db.executemany("""UPDATE screening_results SET profile=?, gate=? WHERE revision=? AND symbol=?
                      AND timeframe='AVG' AND candle_time=? AND observed_at=? AND gate IS NULL""", rows)


def read_bars(archive, symbol, start, n, now):
    return {int(b[0]): b for b, _ in archive.cached_range(symbol,"1m",start+MINUTE-1,start+n*MINUTE-1,now)
            if valid_kline(b, MINUTE)}


def resolve(history, archive, now):
    with history.db() as db:
        episodes = db.execute("SELECT * FROM entry_episodes WHERE next_check<=?", (now,)).fetchall()
        windows = db.execute("""SELECT * FROM entry_windows WHERE state='PENDING'
                                AND entry_at<=? ORDER BY entry_at LIMIT 1024""", (now-30*MINUTE,)).fetchall()
    outcomes, continuation, labels = [], [], []
    for r in episodes:
        start, plan = r["entry_at"], json.loads(r["plan"])
        follow = r["next_check"] == start+CONTINUATION*MINUTE
        n = CONTINUATION if follow else min(30,(now-start)//MINUTE)
        bars = read_bars(archive, r["symbol"], start, n, now)
        out = path_result(bars,start,r["side"],plan["target"],plan["stop"],n)
        if not out and now < start+(CONTINUATION if follow else 30)*MINUTE+GRACE:
            continue
        key = r["revision"],r["symbol"],r["decision"],r["next_check"]
        if follow:
            detail = out["checkpoints"]["60"] if out else {"state":"UNOBSERVED"}
            continuation.append((encode(detail),*key))
        else:
            due = start+(CONTINUATION if n == 30 else n+1)*MINUTE
            outcomes.append((out["state"] if out else "UNOBSERVED", encode(out) if out else r["result"],
                             due if out else None, *key))
    for r in windows:
        start = r["entry_at"]
        bars = read_bars(archive,r["symbol"],start,30,now)
        if len(bars) < 30 and now < start+30*MINUTE+GRACE:
            continue
        # Shared native path preserves first-touch order and wick data beyond market retention.
        data = encode([b[1:5] for _,b in sorted(bars.items())]) if len(bars)==30 else None
        labels.append(("OBSERVED" if data else "UNOBSERVED",data,start,r["symbol"]))
    with history.db() as db:
        where = " WHERE revision=? AND symbol=? AND decision=? AND next_check=?"
        db.executemany("UPDATE entry_episodes SET state=?, result=?, next_check=?"+where, outcomes)
        db.executemany("UPDATE entry_episodes SET continuation=?, next_check=NULL"+where, continuation)
        db.executemany("""UPDATE entry_windows SET state=?, data=? WHERE entry_at=? AND symbol=?
                          AND state='PENDING'""", labels)

def validate_profile(profile):
    if not profile or profile.get("policy") != POLICY or not isinstance(profile.get("known"), int):
        return False
    limits = profile.get("thresholds", {})
    if set(limits) != {"volume","atr","strength","momentum"} or not all(map(math.isfinite, limits.values())):
        return False
    return all(r["blocks"] >= 2 and r["n"] >= r["blocks"] and
               all(math.isfinite(r.get(k,0)) and r.get(k,0) >= 0 for k in ("risk","wick")) and
               0 <= r["low"] <= r["multiple"] <= r["high"] < math.inf
               for r in profile["cells"].values())


def recent(db, revision, now):
    events = []
    for row in db.execute("""SELECT e.*, l.started FROM entry_episodes e
                             LEFT JOIN entry_latch l USING(revision,symbol)
                             WHERE e.revision=? AND e.decision>=?
                             ORDER BY e.decision DESC""",(revision,now-6*3600000)):
        p, out = json.loads(row["plan"]), json.loads(row["result"] or "{}")
        events.append(dict(symbol=row["symbol"], decision=row["decision"], entryAt=row["entry_at"],
                           expiresAt=row["decision"]+15*MINUTE, active=row["started"]==row["decision"],
                           profile=row["profile"], state=row["state"], plan=p, result=out,
                           continuation=json.loads(row["continuation"] or "null")))
    return events


def freshness(e, now, quote):
    if now >= e["expiresAt"]:
        return "EXPIRED"
    if e["state"] != "PENDING" or not e["active"]:
        return "CLOSED"
    if not quote or not 0 <= now-quote <= 10000:
        return "STALE"
    if now < e["entryAt"] or not e["result"]:
        return "PENDING"
    return "FRESH"

def panel(history, revision, now, profile):
    """Bound the expensive OHLC read to the requested six hours, away from the scan loop."""
    since = now-6*3600000
    key = profile_id(profile)
    with history.db() as db:
        records = db.execute("""SELECT symbol,decision,entry_at,side,state,plan,result,continuation
                FROM entry_episodes WHERE revision=? AND profile=? AND decision BETWEEN ? AND ?
                ORDER BY decision DESC""",(revision,key,since,now)).fetchall()
        grid = db.execute("""SELECT w.state,w.data,r.direction,r.gate,i.change60
            FROM entry_windows w CROSS JOIN screening_results r CROSS JOIN entry_inputs i
            WHERE w.entry_at BETWEEN ? AND ? AND r.revision=? AND r.symbol=w.symbol
            AND r.timeframe='AVG' AND r.candle_time=w.entry_at-60001 AND r.entry_at=w.entry_at
            AND r.profile=? AND i.symbol=r.symbol AND i.observed_at=r.observed_at""",
            (since,now,revision,key)).fetchall()
    lifecycle, states, regimes, reasons = [], Counter(), {}, Counter()
    for r in records:
        states[r["state"]] += 1
        if len(lifecycle) >= 100:
            continue
        out = json.loads(r["result"] or "{}")
        plan = json.loads(r["plan"])
        lifecycle.append(dict(symbol=r["symbol"], decision=r["decision"], side=r["side"],
                              expiresAt=r["decision"]+15*MINUTE, entryAt=r["entry_at"], state=r["state"],
                              score=plan["mtfScore"]["average"], target=plan["target"], stop=plan["stop"],
                              result=out, continuation=json.loads(r["continuation"] or "null")))
    counts = Counter()
    for r in grid:
        counts[r["state"]] += 1
        eligible = r["gate"] == "ELIGIBLE"
        if not eligible:
            reasons.update(r["gate"].split(","))
        if r["state"] != "OBSERVED":
            continue
        bars = json.loads(r["data"])
        entry = float(bars[0][0])
        up = max(float(b[1]) for b in bars) >= entry*1.03-1e-12*entry
        down = min(float(b[2]) for b in bars) <= entry*.97+1e-12*entry
        regime = "UP" if r["change60"] > 0 else "DOWN" if r["change60"] < 0 else "FLAT"
        bucket = regimes.setdefault(regime,Counter())
        detected = eligible and ((up and r["direction"]=="UP") or (down and r["direction"]=="DOWN"))
        for group in (counts,bucket):
            group["total"] += 1
            group["eligible"] += int(eligible)
            group["large"] += int(up or down)
            group["detected"] += int(detected)
    return dict(enabled=True, revision=revision, policy=key, calibrated=bool(profile), since=since,
                asOf=now, episodes=lifecycle, states=states, grid=counts, regimes=regimes, reasons=reasons)
