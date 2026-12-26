"""Offline HOME scorecard review. Each cell is a scenario, never a trade."""
import argparse
import csv
import hashlib
import json
import math
from collections import defaultdict
from pathlib import Path
from statistics import median
from zipfile import ZipFile

DEFAULT = Path(__file__).with_name("ranking.json")
KEY = ("formula", "source", "version", "orientation", "direction", "horizon")
METRICS = ("gross", "net", "trim", "control")


def settings(path):
    cfg = json.loads(path.read_text(encoding="utf8"))
    weights = cfg["weights"]
    if set(weights) != set(METRICS) or any(type(v) not in (int, float)
            or not math.isfinite(v) or v < 0 for v in weights.values()) or sum(weights.values()) != 100:
        raise ValueError("Weights must be nonnegative and total 100")
    if not math.isfinite(cfg["cost_pct"]) or cfg["cost_pct"] < 0 or cfg["min_n"] < 1:
        raise ValueError("Invalid cost or sample size")
    return cfg


def finite(value):
    x = float(value)
    if not math.isfinite(x):
        raise ValueError("Non-finite scorecard value")
    return x


def summarize(rows, cfg):
    cohort = [r for r in rows if int(r["n"]) >= cfg["min_n"]]
    gross = [finite(r["gross"]) for r in cohort]
    cost = cfg["cost_pct"]
    control = [finite(r["matched_alpha"]) for r in cohort
               if int(r["matched_n"]) >= cfg["min_n"] and int(r["matched_blocks"]) >= 4
               and r["matched_alpha"]]
    metrics = dict(gross=gross, net=[x-cost for x in gross],
                   trim=[finite(r["trim_top5_gross"])-cost for r in cohort], control=control)
    # Missing controls earn no points. Keep them visibly distinct from failed controls.
    rates = {k: sum(x > 0 for x in v)/len(v) if v else None for k, v in metrics.items()}
    score = sum(cfg["weights"][k]*sum(x > 0 for x in values)
                for k, values in metrics.items()) / max(1, len(cohort))
    return dict(cells=len(rows), qualifying=len(cohort), controlled=len(control),
                median_n=median(int(r["n"]) for r in cohort or rows),
                median_gross=median(gross) if gross else None,
                median_net=median(metrics["net"]) if gross else None,
                median_ambiguous=median(finite(r["ambiguous_rate"]) for r in cohort) if cohort else None,
                **{k+"_positive": v for k, v in rates.items()},
                score=round(score, 3) if cohort else None, status="RESEARCH_ONLY" if cohort else "LOW_N")


def scan(folder, cfg):
    manifest = json.loads((folder/"MANIFEST.json").read_text(encoding="utf-8-sig"))
    digest = hashlib.sha256()
    count = 0
    groups = defaultdict(list)
    names = set()
    for part in manifest["scorecard_parts"]:
        with ZipFile(folder/part["zip"]) as z, z.open(part["csv"]) as raw:
            header = raw.readline()
            if not count:
                digest.update(header)
                first = header
            elif header != first:
                raise ValueError("Scorecard headers differ")
            fields = next(csv.reader([header.decode("utf-8-sig")]))
            start = count
            for line in raw:
                digest.update(line)
                count += 1
                row = dict(zip(fields, next(csv.reader([line.decode()])), strict=True))
                names.add(row["formula"])
                if (row["policy"] == cfg["policy"] and row["fold"] == "HOLDOUT"
                        and row["eligible"] == "True" and int(row["delay"]) == cfg["delay"]):
                    groups[tuple(row[k] for k in KEY)].append(row)
            if count-start != part["data_lines"]:
                raise ValueError("Incomplete part")
    if count != manifest["scorecard_data_lines"] or digest.hexdigest() != manifest["scorecard_original_sha256"]:
        raise ValueError(f"Scorecard mismatch {count} {digest.hexdigest()}")
    if not groups:
        raise ValueError("No eligible holdout cells")
    result = [dict(zip(KEY, key), **summarize(rows, cfg)) for key, rows in sorted(groups.items())]
    for name in sorted(names - {r["formula"] for r in result}):
        result.append(dict(formula=name, status="NO_ELIGIBLE_CELL"))
    print(count, "rows,", len(names), "formulas,", digest.hexdigest())
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--config", type=Path, default=DEFAULT)
    args = parser.parse_args()
    results = scan(args.folder, settings(args.config))
    with args.output.open("x", encoding="utf8", newline="") as out:
        writer = csv.DictWriter(out, fieldnames=list(results[0]), lineterminator="\n")
        writer.writeheader()
        writer.writerows(results)
