"""Descriptive, offline TP3/SL1.5 replay from paired HOME archives."""
import argparse
import csv
import hashlib
import json
import math
from collections import defaultdict
from pathlib import Path
from statistics import mean
from zipfile import ZipFile

from research.shadow_replay import M, load_series, records

HORIZONS = (5, 15, 30, 60, 120)
DEFAULT = Path(__file__).with_name("indicators.json")


def number(value):
    if value in ("", None):
        return None
    x = float(value)
    return x if math.isfinite(x) else None


def combine(flags, config):
    weights = config["weights"]
    if not weights or not all(type(w) in (int, float) and 0 < w <= 100 for w in weights.values()):
        raise ValueError("Expected positive weights")
    if sum(weights.values()) != 100 or not 0 < config["threshold"] <= 100:
        raise ValueError("Weights must total 100 and threshold must be in (0,100]")
    if any(flags[k] is None for k in weights):
        return None
    return sum(w for k, w in weights.items() if flags[k])


def flags(row, side, cfg):
    trend = "BULLISH" if side == 1 else "BEARISH"
    low, high = cfg["rsi_long" if side == 1 else "rsi_short"]
    result = {}
    for key in ("trend1h", "trend4h"):
        result[key] = row[key] == trend if row.get(key) in ("BULLISH", "BEARISH", "MIXED") else None
    for key in ("ema15mDistancePct", "macd5", "flow5", "flow15", "flow60", "oi15mPct"):
        x = number(row.get(key))
        cutoff = cfg["flow_min"] if key.startswith("flow") else 0
        result[key] = None if x is None else side*x > cutoff
    result["ema15"] = result.pop("ema15mDistancePct")
    for key in ("ema21_5", "ema9_5", "vwap"):
        x, price = number(row.get(key)), number(row.get("price"))
        result[key] = None if None in (x, price) else side*(price-x) > 0
    for key in ("rsi15m", "rsi5"):
        x = number(row.get(key))
        result[key] = None if x is None else low <= x <= high
    result["rsi15"] = result.pop("rsi15m")
    for key in ("relVolume5m", "volumeZ", "tradeZ", "avgTradeSizeZ", "atrRatio", "rangeATR"):
        x = number(row.get(key))
        limit = cfg["volume_min"] if key == "relVolume5m" else 2 if key.endswith("Z") else 1
        result[key] = None if x is None else x >= limit
    score = combine(result, cfg)
    result["weighted"] = None if score is None else score >= cfg["threshold"]
    return result


def decisions(z, core, cfg):
    for row in records(z, "technical"):
        when = int(row["recordedMs"])
        if row["contractType"] != "PERPETUAL" or not 0 < when-int(row["closeMs"]) <= M:
            continue
        for side in (1, -1):
            yield row["symbol"], when, side, flags(row, side, cfg)
    if core is None:
        return
    name, = [p for p in core.namelist() if p.endswith("-r12_feature_samples-spot.jsonl")]
    with core.open(name) as stream:
        for line in stream:
            row = json.loads(line)
            if row["reason"] != "OK" or not 0 < row["decision"]-row["cutoff"] <= M:
                continue
            spot = row.get("spot") or {}
            values = {k: number(spot.get(k)) for k in ("spotCvdZ", "spotPerpCvdZ")}
            for tf in ("1", "5", "15"):
                flow = (spot.get("spotMoneyFlow") or {}).get(tf) or {}
                values["spotTFI"+tf] = number(flow.get("tfi"))
            for side in (1, -1):
                yield row["symbol"], row["decision"], side, {
                    k: None if v is None else side*v > (cfg["flow_min"] if "TFI" in k else 0)
                    for k, v in values.items()}


def exit_pct(path, side):
    entry = path[0].o
    for bar in path:
        best, worst = (bar.h, bar.l) if side == 1 else (bar.l, bar.h)
        tp = side*(best/entry-1) >= .03-1e-12
        sl = side*(worst/entry-1) <= -.015+1e-12
        if sl or tp:
            return (-1.5 if sl else 3.), tp and sl
    return side*100*(path[-1].c/entry-1), False


def replay(data, events, snapshot):
    samples = defaultdict(list)
    last = {}
    unsigned = {"relVolume5m", "volumeZ", "tradeZ", "avgTradeSizeZ", "atrRatio", "rangeATR"}
    peers = {}
    def benchmark(anchor, horizon, side, symbol):
        key = anchor, horizon, side
        if key not in peers:
            outcomes = {}
            for coin, series in data.items():
                path = series.path(anchor, horizon)
                if path and all(b.receipt <= snapshot for b in path):
                    outcomes[coin] = exit_pct(path, side)[0]
            peers[key] = sum(outcomes.values()), outcomes
        total, outcomes = peers[key]
        n = len(outcomes) - 1
        if n and n >= .8*(len(data)-1):
            return (total-outcomes[symbol])/n

    for symbol, when, sign, checks in sorted(events, key=lambda e: e[1]):
        anchor = (when//M+1)*M
        for horizon in HORIZONS:
            for orientation, side in (("ORIGINAL", sign), ("INVERSE", -sign)):
                keys = [(name, orientation, "LONG" if side == 1 else "SHORT", horizon)
                        for name in checks if orientation == "ORIGINAL" or name not in unsigned]
                for key in keys:
                    samples.setdefault(key, [])
                series = data.get(symbol)
                if not series or anchor+horizon*M > snapshot:
                    continue
                path = series.path(anchor, horizon)
                if not path or any(b.receipt > snapshot for b in path):
                    continue
                outcome = exit_pct(path, side)
                for key in keys:
                    if checks[key[0]] and anchor >= last.get((symbol, key), 0):
                        last[symbol, key] = anchor+horizon*M
                        control = benchmark(anchor, horizon, side, symbol)
                        samples[key].append((*outcome, control))
    for key, rows in sorted(samples.items()):
        gross = [x for x, _, _ in rows]
        excess = [x-c for x, _, c in rows if c is not None]
        n = len(rows)
        yield dict(zip(("indicator", "orientation", "direction", "horizon"), key),
                   n=n, gross=mean(gross) if n else None, net020=mean(gross)-.2 if n else None,
                   ambiguous=sum(tie for _, tie, _ in rows), control_n=len(excess),
                   excess_vs_market=mean(excess) if excess else None,
                   score_net_positive_pct=100*sum(x > .2 for x in gross)/n if n >= 100 else None)


def write_results(output, results):
    if not results:
        raise ValueError("No usable decisions")
    with output.open("x", newline="", encoding="utf8") as out:
        writer = csv.DictWriter(out, fieldnames=list(results[0]), lineterminator="\n")
        writer.writeheader()
        writer.writerows(results)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("detail", type=Path)
    parser.add_argument("core", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--config", type=Path, default=DEFAULT)
    args = parser.parse_args()
    config = json.loads(args.config.read_text(encoding="utf-8-sig"))
    with ZipFile(args.detail) as z, ZipFile(args.core) as core:
        name, = [p for p in core.namelist() if p.endswith("-home-summary.json")]
        summary = json.loads(core.read(name))
        if hashlib.sha256(args.detail.read_bytes()).hexdigest() != summary["sha256"]:
            raise ValueError("DETAIL and CORE mismatch")
        results = list(replay(load_series(z, "1m", M), decisions(z, core, config), summary["snapshotMs"]))
    write_results(args.output, results)
