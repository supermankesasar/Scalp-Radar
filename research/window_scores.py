"""Equal-window comparison, kept separate from HOME regime-cell scoring."""
import argparse
import csv
from collections import defaultdict
from pathlib import Path
from statistics import median

from research.indicator_replay import write_results
from research.rank_formulas import finite

KEY = ("indicator", "orientation", "direction", "horizon")


def aggregate(rows):
    groups = defaultdict(list)
    seen = set()
    for row in rows:
        key = tuple(row[k] for k in KEY)
        stamp = (key, row["snapshot_ms"])
        if stamp in seen:
            raise ValueError("Duplicate window")
        seen.add(stamp)
        groups[key].append(row)
    for key, group in sorted(groups.items()):
        eligible = [r for r in group if int(r["n"]) >= 100 and int(r["control_n"]) >= .8*int(r["n"])]
        n = len(eligible)
        gross = [finite(r["gross"]) for r in eligible]
        net = [finite(r["net020"]) for r in eligible]
        excess = [finite(r["excess_vs_market"]) for r in eligible]
        passed = sum(x > 0 and y > 0 for x, y in zip(net, excess))
        yield dict(zip(KEY, key), windows=n, positive_net=sum(x > 0 for x in net),
                   positive_excess=sum(y > 0 for y in excess), both_positive=passed,
                   median_gross=median(gross) if n else None, median_net=median(net) if n else None,
                   median_excess=median(excess) if n else None,
                   consistency_score=round(100*passed/n, 2) if n >= 3 else None)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("windows", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    with args.windows.open(encoding="utf8", newline="") as source:
        write_results(args.output, list(aggregate(csv.DictReader(source))))
