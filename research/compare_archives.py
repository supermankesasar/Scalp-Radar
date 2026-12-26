"""Repeat the technical replay in disjoint decision windows. No Spot reconstruction."""
import argparse
import json
from pathlib import Path
from zipfile import ZipFile

from research.indicator_replay import DEFAULT, M, decisions, load_series, replay, write_results


def snapshot(path):
    with ZipFile(path) as archive:
        return int(json.loads(archive.read("detail/manifest.json"))["snapshotMs"])


def compare(paths, config, previous=-1):
    for end, path in sorted((snapshot(p), p) for p in paths):
        if end <= previous:
            raise ValueError("Repeated snapshot")
        with ZipFile(path) as z:
            events = (e for e in decisions(z, None, config) if previous < e[1] < end)
            data = load_series(z, "1m", M)
            for row in replay(data, events, end):
                yield dict(archive=path.name, after_ms=previous, snapshot_ms=end, **row)
            del data
        previous = end


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("inputs", nargs="+", type=Path)
    parser.add_argument("--config", type=Path, default=DEFAULT)
    args = parser.parse_args()
    config = json.loads(args.config.read_text(encoding="utf-8-sig"))
    write_results(args.output, list(compare(args.inputs, config)))
