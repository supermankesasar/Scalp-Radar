"""Compact Experimental score ledger and native 1m outcome evaluation."""
import csv
import hashlib
import json
import sqlite3
from collections import defaultdict
from contextlib import closing, contextmanager
from pathlib import Path

from candle_recovery import valid_kline
from scanner import episodes

SCORING_REVISION = "score-v1"  # Bump when indicator/scoring semantics change.
SR_POLICY = "sr-v1"
MINUTE = 60000
GRACE = 60 * MINUTE
DEFAULT_POLICY = {"targetPct": 3.0, "stopPct": 1.5,
                  "horizons": {"1m": 1, "5m": 5, "15m": 15, "AVG": 15}}


def policy(data):
    p = data.get("evaluation", DEFAULT_POLICY)
    if not isinstance(p, dict) or set(p) != {"targetPct", "stopPct", "horizons"}:
        raise ValueError("Invalid evaluation settings")
    if any(type(p[k]) not in (int, float) or not 0 < p[k] < 100
           for k in ("targetPct", "stopPct")):
        raise ValueError("Invalid evaluation target/stop")
    if not isinstance(p["horizons"], dict) or p["horizons"].keys() != DEFAULT_POLICY["horizons"].keys() or any(
            type(n) is not int or not 1 <= n <= 60 for n in p["horizons"].values()):
        raise ValueError("Invalid evaluation horizons")
    return p


def evaluate(bars, entered, side, horizon, target, stop):
    """Require contiguous native minutes. Both barriers in one candle are ambiguous."""
    if any(entered + i * MINUTE not in bars for i in range(horizon)):
        return None
    rows = [bars[entered + i * MINUTE] for i in range(horizon)]
    entry = float(rows[0][1])
    sign = 1 if side == "UP" else -1
    def ret(price):
        return sign * (float(price) / entry - 1) * 100
    best = max(ret(r[2 if sign == 1 else 3]) for r in rows)
    worst = min(ret(r[3 if sign == 1 else 2]) for r in rows)
    result = "TIMEOUT"
    for r in rows:
        hit = ret(r[2 if sign == 1 else 3]) >= target - 1e-9
        loss = ret(r[3 if sign == 1 else 2]) <= -stop + 1e-9
        if hit or loss:
            result = "AMBIGUOUS" if hit and loss else "TARGET" if hit else "STOP"
            break
    return result, entry, float(rows[-1][4]), ret(rows[-1][4]), best, worst


def sr_levels(sr, side):
    """Freeze nearest confirmed levels at decision. The entry can only veto them."""
    if side == "NEUTRAL" or not sr or not sr["support"] or not sr["resistance"]:
        return None, None
    low, high = sr["support"][0]["price"], sr["resistance"][0]["price"]
    tp, sl = (high, low) if side == "UP" else (low, high)
    if not viable(sr["reference"], side, tp, sl, sr["atr"]):
        return None, None
    return tp, sl


def viable(entry, side, tp, sl, atr):
    sign = 1 if side == "UP" else -1
    reward, risk = sign * (tp-entry), sign * (entry-sl)
    return 0 < 0.5 * atr <= risk <= reward <= 4 * atr


def evaluation_revision(formula):
    encoded = json.dumps(formula["evaluation"], sort_keys=True, separators=(",", ":"))
    return formula["version"] + "-" + SCORING_REVISION + "-" + hashlib.sha256(encoded.encode()).hexdigest()[:10]


# Nullable additions keep old observations intact and distinguish pre-policy rows.
EXTRA_COLUMNS = {"indicator_values": "TEXT", "sr_version": "TEXT", "sr_tp": "REAL",
                 "sr_sl": "REAL", "sr_atr": "REAL", "sr_state": "TEXT", "profile": "TEXT", "gate": "TEXT"}


def share_readings(pair):
    """Union by ID and periods, never by display position or rounded value."""
    a, b = (pair[k] for k in ("futures","experimental"))
    if not all("formula" in s for s in (a,b)):
        return
    if a["formula"].get("windows") != b["formula"].get("windows"):
        return
    layouts = {}
    for tf in ("1m","5m","15m"):
        slots, layout = {}, {}
        for snap in (a,b):
            order = []
            for slot in snap["formula"]["slots"]:
                periods = slot.get("periods15m",slot["periods"]) if tf=="15m" else slot["periods"]
                key = (slot["id"],*periods)
                order.append(slots.setdefault(key,len(slots)))
            layout[evaluation_revision(snap["formula"])] = order
        if len(slots) < sum(map(len,layout.values())):
            layouts[tf] = (len(slots),layout,episodes.encode(layout))
    for left,right in zip(a["rows"], b["rows"]):
        if left["symbol"] != right["symbol"] or "mtfScore" not in left or "mtfScore" not in right:
            continue
        shared = {}
        for tf, frame in left["mtfScore"]["frames"].items():
            if frame["closeTime"] != left["mtfScore"]["cutoff"]:
                continue  # Already recorded earlier, or first observation after a gap.
            if tf not in layouts:
                continue
            n, layout, schema = layouts[tf]
            values = [None]*n
            for r, indices in zip((left,right), layout.values()):
                for i,factor in zip(indices,r["mtfScore"]["frames"][tf]["factors"]):
                    values[i] = factor["value"]
            shared[tf] = (schema,episodes.encode(values))
        left["_shared"] = right["_shared"] = shared


class ScreeningHistory:
    def __init__(self, path, lock):
        self.path = Path(path)
        self.lock = lock
        with self.db() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS screening_formulas(
                    id TEXT PRIMARY KEY, formula TEXT NOT NULL, config TEXT NOT NULL,
                    evaluation TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS screening_results(
                    revision TEXT NOT NULL, symbol TEXT NOT NULL, timeframe TEXT NOT NULL,
                    candle_time INTEGER NOT NULL, observed_at INTEGER NOT NULL,
                    score REAL NOT NULL, direction TEXT NOT NULL, points TEXT,
                    entry_at INTEGER NOT NULL, due_at INTEGER NOT NULL,
                    state TEXT NOT NULL, entry_price REAL, horizon_price REAL,
                    return_pct REAL, mfe_pct REAL, mae_pct REAL, evaluated_at INTEGER,
                    PRIMARY KEY(revision,symbol,timeframe,candle_time)
                ) WITHOUT ROWID;
                CREATE INDEX IF NOT EXISTS screening_pending ON screening_results(due_at)
                    WHERE state='PENDING';
                CREATE INDEX IF NOT EXISTS screening_report ON screening_results(revision,timeframe,state);
                CREATE INDEX IF NOT EXISTS screening_recent ON screening_results(revision,timeframe,observed_at);
                CREATE TABLE IF NOT EXISTS reading_layouts(id INTEGER PRIMARY KEY, layout TEXT UNIQUE);
                CREATE TABLE IF NOT EXISTS shared_readings(
                    symbol TEXT, timeframe TEXT, candle_time INTEGER, observed_at INTEGER,
                    layout INTEGER, readings TEXT,
                    PRIMARY KEY(symbol,timeframe,candle_time,observed_at)
                ) WITHOUT ROWID;
                CREATE TABLE IF NOT EXISTS entry_inputs(
                    symbol TEXT, observed_at INTEGER, quote_at INTEGER, reference REAL,
                    atr_pct REAL, volume REAL, change15 REAL, change60 REAL, zones TEXT,
                    PRIMARY KEY(observed_at,symbol)
                ) WITHOUT ROWID;
                CREATE TABLE IF NOT EXISTS screening_coverage(
                    revision TEXT NOT NULL, observed_at INTEGER NOT NULL,
                    total INTEGER NOT NULL, scored INTEGER NOT NULL,
                    PRIMARY KEY(revision,observed_at)
                ) WITHOUT ROWID;
            """)
            db.executescript(episodes.SCHEMA)
            existing = {r["name"] for r in db.execute("PRAGMA table_info(screening_results)")}
            for column, kind in EXTRA_COLUMNS.items():
                if column not in existing:
                    db.execute(f"ALTER TABLE screening_results ADD COLUMN {column} {kind}")

    @contextmanager
    def db(self):
        with self.lock:
            db = sqlite3.connect(self.path.resolve().as_uri()+'?mode=rw', uri=True, timeout=15)
            db.row_factory = sqlite3.Row
            try:
                yield db
                db.commit()
            except Exception:
                db.rollback()
                raise
            finally:
                db.close()

    def record(self, snapshot, decision):
        formula = snapshot["formula"]
        p = formula["evaluation"]
        encoded = json.dumps(p, sort_keys=True, separators=(",", ":"))
        revision = evaluation_revision(formula)
        # Entry is the first full minute beginning strictly after the real score decision.
        entry_at = (decision // MINUTE + 1) * MINUTE
        records = []
        shared_rows, features = defaultdict(list), []
        scored = 0
        for row in snapshot["rows"]:
            if "mtfScore" not in row:
                continue
            scored += 1
            mtf = row["mtfScore"]
            sr = row.get("sr")
            shared = row.pop("_shared",{})
            if "features" in row:
                x = row["features"]
                features.append((row["symbol"], decision, x["quoteAt"], x.get("reference"), x["atr"],
                                 x["volume"],row.get("pct15m"),row.get("pct60m"),episodes.encode(sr) if sr else None))
            frames = dict(mtf["frames"], AVG={"score": mtf["average"],
                                             "closeTime": mtf["cutoff"]})
            for tf, f in frames.items():
                score = round(f["score"], 5)
                side = "UP" if score > 50 else "DOWN" if score < 50 else "NEUTRAL"
                points = json.dumps([round(i["points"], 5) for i in f["factors"]],
                                    separators=(",", ":")) if "factors" in f else None
                values = (json.dumps([i["value"] for i in f["factors"]], separators=(",", ":"))
                          if f.get("factors") and "value" in f["factors"][0] else None)
                if tf in shared:
                    layout, readings = shared[tf]
                    shared_rows[layout].append((row["symbol"],tf,f["closeTime"],decision,readings))
                    values = None
                tp, sl = sr_levels(sr, side)
                state = "NEUTRAL" if side == "NEUTRAL" else "PENDING"
                sr_state = state if tp is not None or side == "NEUTRAL" else "NO_SETUP"
                records.append((revision, row["symbol"], tf, f["closeTime"], decision,
                                score, side, points, entry_at,
                                entry_at + MINUTE * p["horizons"][tf],
                                state, values, SR_POLICY if sr else None, tp, sl,
                                sr["atr"] if sr else None, sr_state if sr else None))
        with self.db() as db:
            db.execute("INSERT OR IGNORE INTO screening_formulas VALUES(?,?,?,?)",
                       (revision, formula["version"], json.dumps(formula["slots"],separators=(",", ":")), encoded))
            db.execute("INSERT OR IGNORE INTO screening_coverage VALUES(?,?,?,?)",
                       (revision, decision, len(snapshot["rows"]), scored))
            for layout, readings in shared_rows.items():
                db.execute("INSERT OR IGNORE INTO reading_layouts(layout) VALUES(?)",(layout,))
                lid = db.execute("SELECT id FROM reading_layouts WHERE layout=?",(layout,)).fetchone()[0]
                db.executemany("""INSERT OR IGNORE INTO shared_readings
                    (symbol,timeframe,candle_time,observed_at,readings,layout) VALUES(?,?,?,?,?,?)""",
                    [(*v,lid) for v in readings])
            db.executemany("""INSERT INTO entry_inputs VALUES(?,?,?,?,?,?,?,?,?)
                ON CONFLICT(observed_at,symbol) DO UPDATE SET zones=excluded.zones
                WHERE entry_inputs.zones IS NULL AND excluded.zones IS NOT NULL""",features)
            cur = db.executemany("""INSERT OR IGNORE INTO screening_results
                (revision,symbol,timeframe,candle_time,observed_at,score,direction,
                 points,entry_at,due_at,state,indicator_values,sr_version,sr_tp,sr_sl,sr_atr,sr_state)
                 VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""", records)
            if any("gate" in r for r in snapshot["rows"]):
                episodes.record(db, revision, snapshot, decision, entry_at)
                snapshot["episodes"] = episodes.recent(db, revision, decision)
            return cur.rowcount

    def resolve(self, archive, now):
        episodes.resolve(self, archive, now)
        with self.db() as db:
            pending = db.execute("""SELECT r.*,f.evaluation FROM screening_results r
                JOIN screening_formulas f ON r.revision=f.id
                WHERE r.state='PENDING' AND r.due_at<=? ORDER BY r.due_at""", (now,)).fetchall()
        groups = defaultdict(list)
        for row in pending:
            groups[row["symbol"]].append(row)
        updates = []
        for symbol, group in groups.items():
            active = [r for r in group if now < r["due_at"] + GRACE]
            old = [r for r in group if now >= r["due_at"] + GRACE]
            # A late restart can still evaluate retained native bars. Keep bounded ranges.
            for i in range(0, len(old), 128):
                active_batch = old[i:i+128]
                updates.extend(self._resolve_batch(archive, symbol, active_batch, now))
            if active:
                updates.extend(self._resolve_batch(archive, symbol, active, now))
        with self.db() as db:
            db.executemany("""UPDATE screening_results SET state=?,entry_price=?,horizon_price=?,
                return_pct=?,mfe_pct=?,mae_pct=?,sr_state=?,evaluated_at=?
                WHERE revision=? AND symbol=? AND timeframe=? AND candle_time=? AND state='PENDING'""", updates)
        return len(updates)

    @staticmethod
    def _resolve_batch(archive, symbol, rows, now):
        # The market cache retains at most six hours of 1m history.
        start, end = max(min(r["entry_at"] for r in rows), (now-6*3600000)//MINUTE*MINUTE), max(r["due_at"] for r in rows)
        bars = {}
        for first in range(start, end, 1440*MINUTE):
            for bar, _ in archive.cached_range(symbol, "1m", first+MINUTE-1,
                    min(end, first+1440*MINUTE)-1, now):
                if valid_kline(bar, MINUTE):
                    bars[int(bar[0])] = bar
        updates = []
        for r in rows:
            p = json.loads(r["evaluation"])
            out = evaluate(bars, r["entry_at"], r["direction"], p["horizons"][r["timeframe"]],
                           p["targetPct"], p["stopPct"])
            if out is None:
                if now < r["due_at"] + GRACE:
                    continue
                out = ("UNOBSERVED", None, None, None, None, None)
            sr_state = r["sr_state"]
            if sr_state == "PENDING" and r["sr_version"] == SR_POLICY:
                entry, tp, sl = out[1], r["sr_tp"], r["sr_sl"]
                if entry is None:
                    sr_state = "UNOBSERVED"
                elif not viable(entry, r["direction"], tp, sl, r["sr_atr"]):
                    sr_state = "ENTRY_GAP"
                else:
                    sr_state = evaluate(bars, r["entry_at"], r["direction"], p["horizons"][r["timeframe"]],
                                        abs(tp/entry-1)*100, abs(sl/entry-1)*100)[0]
            updates.append((*out, sr_state, now, r["revision"], symbol, r["timeframe"], r["candle_time"]))
        return updates

    def recent_events(self, formula, now, *, targets_only):
        with self.db() as db:
            args = (evaluation_revision(formula), now-6*3600000)
            rows = db.execute("""SELECT * FROM screening_results WHERE revision=? AND timeframe='AVG'
                                AND observed_at>=? """ + ("AND state='TARGET' " if targets_only else "") +
                              "ORDER BY observed_at DESC" + ("" if targets_only else " LIMIT 200"), args).fetchall()
        result, seen = [], set()
        p = formula["evaluation"]
        for r in rows:
            key = (r["symbol"], r["direction"])
            if r["direction"] == "NEUTRAL" or (targets_only and key in seen):
                continue
            seen.add(key)
            state = r["state"]
            result.append(dict(id=f'{r["revision"]}:{r["symbol"]}:{r["candle_time"]}',
                               symbol=r["symbol"], direction=r["direction"], evaluation=True,
                               status="REACHED" if state=="TARGET" else state,
                               setupActive=False, startedAt=r["observed_at"],
                               lastSeen=r["evaluated_at"] or r["observed_at"],
                               lastScore=r["score"], initialScore=r["score"],
                               baselinePrice=r["entry_price"], lastPrice=r["horizon_price"],
                               currentPct=r["return_pct"], peakWickPct=r["mfe_pct"],
                               triggerPct=p["targetPct"], stopPct=p["stopPct"],
                               filterId=formula["version"], endReason=state))
        return result

    def avg_counts(self, formula):
        # Once per snapshot, served from memory for every browser.
        with self.db() as db:
            return dict(db.execute("""SELECT state, count(*) FROM screening_results
                WHERE revision=? AND timeframe='AVG' GROUP BY state""", (evaluation_revision(formula),)))

    def summary(self):
        with self.db() as db:
            return {"enabled": True, "groups": [dict(r) for r in db.execute("""
                SELECT revision,timeframe,state,count(*) AS count,
                sum(CASE WHEN return_pct>0 THEN 1 ELSE 0 END) AS direction_correct,
                avg(return_pct) AS mean_return_pct
                FROM screening_results GROUP BY revision,timeframe,state
                ORDER BY revision,timeframe,state""")]}


def export_csv(path, destination):
    # Read-only, streaming CSV, including the historical indicator definitions.
    with closing(sqlite3.connect(Path(path).resolve().as_uri()+'?mode=ro', uri=True)) as db:
        queries = export_queries(db)
        next(queries)  # Same captured revisions and restored readings as ZIP.
        names = [r[1] for r in db.execute("PRAGMA table_info(screening_results)")]
        fields = ",".join('r."'+name+'"' for name in names)
        cursor = db.execute(f"""SELECT {fields},f.formula,f.config,f.evaluation
            FROM obs r JOIN presets f ON r.revision=f.id""")
        with open(destination, "x", encoding="utf-8", newline="") as f:
            writer = csv.writer(f)
            writer.writerow([col[0] for col in cursor.description])
            writer.writerows(cursor)


def export_queries(db, before=None):
    # Materialize once in SQLite temporary storage. Release the WAL reader before sorting/compressing.
    limit = before if before is not None else 2**63-1
    db.execute("PRAGMA temp_store=FILE")
    db.execute("BEGIN")
    db.execute("CREATE TEMP TABLE presets AS SELECT * FROM screening_formulas")
    coverage = db.execute("SELECT 1 FROM sqlite_master WHERE name='screening_coverage'").fetchone()
    if coverage:
        db.execute("CREATE TEMP TABLE coverage AS SELECT * FROM screening_coverage WHERE observed_at<?",(limit,))
    columns = {r[1] for r in db.execute("PRAGMA table_info(screening_results)")}
    missing = "".join(f", NULL AS {name}" for name in EXTRA_COLUMNS if name not in columns)
    db.execute(f"""CREATE TEMP TABLE obs AS
        SELECT r.*{missing}, (due_at-entry_at)/60000 AS horizon_min,
          min(90, CAST(score/10 AS INTEGER)*10) AS score_band_start,
          state IN ('TARGET','STOP','TIMEOUT') AS valid,
          CASE direction WHEN 'UP' THEN 1 WHEN 'DOWN' THEN -1 END AS sign
        FROM screening_results r WHERE r.observed_at<?""",(limit,))
    additions = []
    for name in ("entry_inputs","entry_profiles","entry_episodes","entry_windows"):
        if db.execute("SELECT 1 FROM sqlite_master WHERE name=?", (name,)).fetchone():
            field = {"entry_inputs":"observed_at","entry_episodes":"decision","entry_windows":"entry_at"}.get(name)
            clause = f" WHERE {field}<?" if field else ""
            db.execute(f"CREATE TEMP TABLE export_{name} AS SELECT * FROM {name}"+clause,(limit,) if field else ())
            additions.append(name)
    if db.execute("SELECT 1 FROM sqlite_master WHERE name='shared_readings'").fetchone() and "indicator_values" in columns:
        layouts = {i:json.loads(raw) for i,raw in db.execute("SELECT * FROM reading_layouts")}
        def restore(lid, values, revision):
            v = json.loads(values)
            return episodes.encode([v[i] for i in layouts[lid][revision]])
        db.create_function("restore_values",3,restore)
        db.execute("""UPDATE obs AS o SET indicator_values=restore_values(s.layout,s.readings,o.revision)
            FROM shared_readings AS s WHERE o.timeframe!='AVG' AND o.indicator_values IS NULL
            AND (s.symbol,s.timeframe,s.candle_time,s.observed_at) =
                (o.symbol,o.timeframe,o.candle_time,o.observed_at)""")
    db.commit()
    db.execute("CREATE UNIQUE INDEX temp.preset_id ON presets(id)")
    db.execute("""CREATE INDEX temp.matched ON obs
        (symbol,timeframe,candle_time,observed_at,entry_at,due_at,revision)""")
    yield "formulas.csv", "SELECT * FROM presets"
    for name in additions:
        yield name+".csv", "SELECT * FROM export_"+name
    if coverage:
        yield "coverage.csv", """SELECT *,total-scored AS unavailable FROM coverage
                                  ORDER BY observed_at,revision"""
    yield "summary.csv", """SELECT revision,timeframe,horizon_min,direction,score_band_start,
        state,sr_version,sr_state,count(*) AS count,sum(valid) AS valid_count,
        avg(return_pct) AS mean_horizon_return_pct,avg(mfe_pct) AS mean_mfe_pct,
        avg(mae_pct) AS mean_mae_pct FROM obs
        GROUP BY revision,timeframe,horizon_min,direction,score_band_start,state,sr_version,sr_state"""
    yield "matched_summary.csv", """SELECT a.revision AS formula_a,b.revision AS formula_b,
        a.timeframe,a.horizon_min,a.direction AS direction_a,b.direction AS direction_b,
        a.score_band_start AS band_a,b.score_band_start AS band_b,
        a.state AS state_a,b.state AS state_b,a.sr_version AS sr_version_a,b.sr_version AS sr_version_b,
        a.sr_state AS sr_state_a,b.sr_state AS sr_state_b,count(*) AS matched_count,
        sum(a.valid AND b.valid) AS valid_pairs,
        sum(a.valid AND b.valid AND (a.candle_time+1) % (60000*a.horizon_min)=0
            AND a.entry_at=a.candle_time+60001) AS aligned_nonoverlap_pairs,
        avg(CASE WHEN a.valid AND b.valid THEN a.return_pct END) AS mean_horizon_return_a,
        avg(CASE WHEN a.valid AND b.valid THEN b.return_pct END) AS mean_horizon_return_b
        FROM obs a JOIN obs b USING(symbol,timeframe,candle_time,observed_at,entry_at,due_at)
        WHERE a.revision<b.revision
        GROUP BY 1,2,3,4,5,6,7,8,9,10,11,12,13,14"""
    yield "screening_results.csv", """SELECT r.*,f.formula,
        entry_price*(1+sign*json_extract(f.evaluation,'$.targetPct')/100.0) AS tp_price,
        entry_price*(1-sign*json_extract(f.evaluation,'$.stopPct')/100.0) AS sl_price,
        entry_price*(1+sign*(CASE sign WHEN 1 THEN mfe_pct ELSE mae_pct END)/100) AS high_price,
        entry_price*(1+sign*(CASE sign WHEN 1 THEN mae_pct ELSE mfe_pct END)/100) AS low_price
        FROM obs r JOIN presets f ON r.revision=f.id"""


EXPORT_NOTE = """Join formulas.csv on revision=id for parameters, horizons and indicator order.
points and indicator_values are JSON arrays in slot order. AVG uses the latest closed
1m/5m/15m scores. Older rows have no raw readings or sr-v1. Times are Unix ms.
Compare only same symbol, timeframe, candle_time, observed_at, entry_at and due_at.
Score bands start at the lower decile, 90 includes 100. UP=LONG, DOWN=SHORT.
state = fixed barriers, sr_state = frozen nearest zones (NO_SETUP or ENTRY_GAP skips).
TARGET/STOP are first touches. AMBIGUOUS, NEUTRAL, PENDING, UNOBSERVED are not losses.
valid_pairs requires both fixed outcomes TARGET, STOP or TIMEOUT. Filter both sr_state
columns to those same three states before comparing S/R on the same eligible sample.
Aligned nonoverlap counts use horizon-grid closes and on-time next-minute entries
within each symbol/timeframe. Do not sum across timeframes or assume independence.
return_pct, mfe_pct, mae_pct are directional over the full horizon, not realized P&L.
AVG gate uses profile=entry_profiles.id. Join entry_inputs by symbol,observed_at.
Join entry_episodes by revision,symbol,decision=observed_at. Separate continuation from scalp.
entry_windows contains shared 30-minute OHLC arrays from entry_at, on the UTC grid only.
No fees or slippage. CSV headers repeat in each ZIP part. Combine all parts.
"""


def export_zip(path, destination, *, max_bytes=100_000_000, before=None):
    import io
    import zipfile
    from contextlib import ExitStack

    destination = Path(destination)
    parts = []
    with closing(sqlite3.connect(Path(path).resolve().as_uri()+"?mode=ro", uri=True)) as db, ExitStack() as files:
        archive = None
        for name, query in export_queries(db, before):
            cursor = db.execute(query)
            header = [col[0] for col in cursor.description]
            row = next(cursor, None)
            while True:
                if archive is None:
                    part = destination if not parts else destination.with_suffix(f".part{len(parts)+1:03}.zip")
                    archive = files.enter_context(zipfile.ZipFile(part, "x", compression=zipfile.ZIP_DEFLATED))
                    parts.append(part)
                    archive.writestr("README.txt", EXPORT_NOTE)
                # Leave room for the deflate buffer, one row and ZIP directory.
                with archive.open(name, "w", force_zip64=True) as member:
                    with io.TextIOWrapper(member, encoding="utf-8", newline="") as output:
                        writer = csv.writer(output)
                        writer.writerow(header)
                        while row is not None:
                            writer.writerow(row)
                            row = next(cursor, None)
                            if archive.fp.tell() >= max_bytes - 131072:
                                break
                if archive.fp.tell() >= max_bytes - 131072:
                    files.close()
                    archive = None
                if row is None:
                    break
    if any(p.stat().st_size > max_bytes for p in parts):
        raise ValueError("ZIP part exceeds upload limit")
    for part in parts:
        with zipfile.ZipFile(part) as archive:
            if archive.testzip() is not None:
                raise ValueError("CRC mismatch: "+part.name)
    return parts


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description="Export saved scores and outcomes as CSV")
    parser.add_argument("database")
    parser.add_argument("output")
    parser.add_argument("--archive-30d",action="store_true",help="Verified ZIP of older detail only. No deletion.")
    args = parser.parse_args()
    if args.archive_30d and not args.output.lower().endswith(".zip"):
        parser.error("archive requires ZIP")
    if args.output.lower().endswith(".zip"):
        import time
        cutoff = (int(time.time()*1000)-30*86400000)//1800000*1800000 if args.archive_30d else None
        for part in export_zip(args.database, args.output, before=cutoff):
            print(part, part.stat().st_size, "bytes")
    else:
        export_csv(args.database, args.output)
