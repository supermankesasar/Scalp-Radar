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
        revision = formula["version"] + "-" + SCORING_REVISION + "-" + hashlib.sha256(encoded.encode()).hexdigest()[:10]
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


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description="Export saved scores and outcomes as CSV")
    parser.add_argument("database")
    parser.add_argument("output")
    args = parser.parse_args()
    export_csv(args.database, args.output)
