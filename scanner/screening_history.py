"""Compact Experimental score ledger and native 1m outcome evaluation."""
import csv
import hashlib
import json
import sqlite3
from collections import defaultdict
from contextlib import closing, contextmanager
from pathlib import Path

from candle_recovery import valid_kline

SCORING_REVISION = "score-v1"  # Bump when indicator/scoring semantics change.
MINUTE = 60000
GRACE = 60 * MINUTE
DEFAULT_POLICY = {"targetPct": 3.0, "stopPct": 1.5,
                  "horizons": {"1m": 1, "5m": 5, "15m": 15, "AVG": 15}}


def policy(data):
    p = data.get("evaluation", DEFAULT_POLICY)
    if set(p) != {"targetPct", "stopPct", "horizons"}:
        raise ValueError("Invalid evaluation settings")
    if any(type(p[k]) not in (int, float) or not 0 < p[k] < 100
           for k in ("targetPct", "stopPct")):
        raise ValueError("Invalid evaluation target/stop")
    if p["horizons"].keys() != DEFAULT_POLICY["horizons"].keys() or any(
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


def evaluation_revision(formula):
    encoded = json.dumps(formula["evaluation"], sort_keys=True, separators=(",", ":"))
    return formula["version"] + "-" + SCORING_REVISION + "-" + hashlib.sha256(encoded.encode()).hexdigest()[:10]


def dashboard_rows(market, snapshot, now):
    """Use the original dashboard contract without inventing entry/price/outcome."""
    fresh = 0 <= now-snapshot.get("observedAt", 0) <= 90000
    scored = {r["symbol"]: r for r in snapshot.get("rows", []) if fresh and "mtfScore" in r}
    ranked = sorted((r for r in scored.values() if r["direction"] != "NEUTRAL"),
                    key=lambda r: (-abs(r["final"]-50), r["symbol"]))[:10]
    quotes = {r["symbol"]: r for r in market}
    events = {}
    top = []
    for r in ranked:
        if r["symbol"] not in quotes:
            continue
        e = dict(r, candidate=True, status="PENDING", setupActive=True,
                 startedAt=r["lastSeen"], lastScore=r["final"], filterId=snapshot.get("version"),
                 lastPrice=quotes[r["symbol"]].get("livePrice"))
        top.append(e)
        events.setdefault(r["symbol"], []).append(e)
    for e in snapshot.get("targets", []):
        if 0 <= now-e["lastSeen"] <= 6*3600000:
            events.setdefault(e["symbol"], []).append(e)
    result = []
    for m in market:
        r = scored.get(m["symbol"])
        journeys = events.get(m["symbol"], [])
        categories = list(dict.fromkeys(("POTENSI_" if e["status"] == "PENDING" else "SUDAH_") +
                                        ("NAIK" if e["direction"]=="UP" else "TURUN") for e in journeys))
        result.append(dict(m, **(dict(score=r["final"], final=r["final"], mtfScore=r["mtfScore"],
                                     direction=r["direction"], lastSeen=r["lastSeen"],
                                     pct15m=r.get("pct15m"), pct60m=r.get("pct60m"), relVolume5m=r.get("relVolume5m"),
                                     trend1h=r.get("trend1h"), trend4h=r.get("trend4h"),
                                     lastClosed5m=r["mtfScore"]["frames"]["5m"]["closeTime"]) if r else {}),
                           journeys=journeys, categories=categories,
                           category=categories[0] if categories else "NETRAL"))
    return result, top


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
            """)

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
        for row in snapshot["rows"]:
            if "mtfScore" not in row:
                continue
            mtf = row["mtfScore"]
            frames = dict(mtf["frames"], AVG={"score": mtf["average"],
                                             "closeTime": mtf["cutoff"]})
            for tf, f in frames.items():
                score = round(f["score"], 5)
                side = "UP" if score > 50 else "DOWN" if score < 50 else "NEUTRAL"
                points = json.dumps([round(i["points"], 5) for i in f["factors"]],
                                    separators=(",", ":")) if "factors" in f else None
                records.append((revision, row["symbol"], tf, f["closeTime"], decision,
                                score, side, points, entry_at,
                                entry_at + MINUTE * p["horizons"][tf],
                                "NEUTRAL" if side == "NEUTRAL" else "PENDING"))
        with self.db() as db:
            db.execute("INSERT OR IGNORE INTO screening_formulas VALUES(?,?,?,?)",
                       (revision, formula["version"], json.dumps(formula["slots"],separators=(",", ":")), encoded))
            cur = db.executemany("""INSERT OR IGNORE INTO screening_results
                (revision,symbol,timeframe,candle_time,observed_at,score,direction,
                 points,entry_at,due_at,state) VALUES(?,?,?,?,?,?,?,?,?,?,?)""", records)
            return cur.rowcount

    def resolve(self, archive, now):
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
                return_pct=?,mfe_pct=?,mae_pct=?,evaluated_at=?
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
            updates.append((*out, now, r["revision"], symbol, r["timeframe"], r["candle_time"]))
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
        cursor = db.execute("""SELECT r.*,f.formula,f.config,f.evaluation
            FROM screening_results r JOIN screening_formulas f ON r.revision=f.id""")
        with open(destination, "x", encoding="utf-8", newline="") as f:
            writer = csv.writer(f)
            writer.writerow([col[0] for col in cursor.description])
            writer.writerows(cursor)


def export_zip(path, destination):
    import io
    import zipfile
    with closing(sqlite3.connect(Path(path).resolve().as_uri()+"?mode=ro", uri=True)) as db:
        db.execute("BEGIN")
        with zipfile.ZipFile(destination, "x", compression=zipfile.ZIP_DEFLATED) as archive:
            for name, query in (
                ("screening_results.csv", """SELECT r.*, f.formula, f.config, f.evaluation
                  FROM screening_results r JOIN screening_formulas f ON r.revision=f.id"""),
                ("summary.csv", """SELECT revision,timeframe,direction,state,count(*) AS count,
                  avg(return_pct) AS mean_horizon_return_pct,avg(mfe_pct) AS mean_mfe_pct,
                  avg(mae_pct) AS mean_mae_pct FROM screening_results
                  GROUP BY revision,timeframe,direction,state"""),
                ("matched_summary.csv", """SELECT a.revision AS formula_a,b.revision AS formula_b,
                  a.timeframe,a.direction AS direction_a,b.direction AS direction_b,
                  a.state AS state_a,b.state AS state_b,count(*) AS matched_count,
                  avg(a.return_pct) AS mean_horizon_return_a,avg(b.return_pct) AS mean_horizon_return_b
                  FROM screening_results a JOIN screening_results b
                    ON a.symbol=b.symbol AND a.timeframe=b.timeframe
                    AND a.candle_time=b.candle_time AND a.entry_at=b.entry_at AND a.revision<b.revision
                  GROUP BY a.revision,b.revision,a.timeframe,a.direction,b.direction,a.state,b.state"""),
                ("formulas.csv", "SELECT * FROM screening_formulas")):
                cursor = db.execute(query)
                with archive.open(name, "w", force_zip64=True) as member:
                    with io.TextIOWrapper(member,encoding="utf-8",newline="") as output:
                        writer = csv.writer(output)
                        writer.writerow([col[0] for col in cursor.description])
                        writer.writerows(cursor)
            archive.writestr("README.txt", "Compare identical symbol, timeframe, candle_time and entry_at across revisions. PENDING, NEUTRAL, AMBIGUOUS and UNOBSERVED are not wins or losses. TARGET/STOP are hypothetical first touches; return_pct is the horizon close return, not realized exit return. No live orders.\n")


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description="Export saved scores and outcomes as CSV")
    parser.add_argument("database")
    parser.add_argument("output")
    args = parser.parse_args()
    if args.output.lower().endswith(".zip"):
        export_zip(args.database, args.output)
    else:
        export_csv(args.database, args.output)
