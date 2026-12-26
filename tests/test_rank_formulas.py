import json
import unittest
from research import rank_formulas as rank, indicator_replay as ir
from research.shadow_replay import M, Bar, Series
from rsi_alerts import warning_values


class RankingTests(unittest.TestCase):
    def test_missing_control_is_not_a_loss_or_a_pass(self):
        cfg = rank.settings(rank.DEFAULT)
        row = dict(n=100, gross=.3, trim_top5_gross=.21, matched_n=100,
                   matched_blocks=3, matched_alpha=.4, ambiguous_rate=0)
        result = rank.summarize([row], cfg)
        self.assertIsNone(result["control_positive"])
        self.assertEqual(result["score"], 85)
        self.assertEqual(rank.summarize([dict(row, matched_blocks=4)], cfg)["score"], 100)
        self.assertIsNone(rank.summarize([dict(row, n=99)], cfg)["score"])
        with self.assertRaises(ValueError):
            rank.summarize([dict(row, gross="NaN")], cfg)

        mixed = rank.summarize([row, dict(row, matched_blocks=4)], cfg)
        self.assertEqual(mixed["control_positive"], 1)
        self.assertEqual(mixed["score"], 92.5)

    def test_empty_results_before_open(self):
        with self.assertRaisesRegex(ValueError, "No usable decisions"):
            ir.write_results(None, [])

    def test_weights_and_missing(self):
        config = json.loads(ir.DEFAULT.read_text())
        checks = dict.fromkeys(config["weights"], True)
        self.assertEqual(ir.combine(checks, config), 100)
        self.assertIsNone(ir.combine(dict(checks, flow15=None), config))
        with self.assertRaises(ValueError):
            ir.combine(checks, dict(config, weights={"x": 0}))
        self.assertFalse(warning_values(None, dict(rsi_warning_long=70, rsi_warning_short=30),
                                        "15m")["rsiRiskShort"])

    def test_tie_stop_first_nonoverlap_peer_and_gap(self):
        bars = [Bar(i*M-1, i*M, 100, 103, 97, 100, 1, 1) for i in range(2, 8)]
        self.assertEqual(ir.exit_pct(bars, -1), (-1.5, True))
        events = [("A", t, 1, {"volumeZ": True}) for t in (1, M+1)]
        other = [b._replace(h=100, l=100) for b in bars]
        out = list(ir.replay({"A": Series(bars, M), "B": Series(other, M)}, events, 7*M))
        self.assertEqual(len(out), 5)
        self.assertEqual((out[0]["n"], out[0]["ambiguous"], out[0]["excess_vs_market"]), (1, 1, -1.5))
        self.assertTrue(all(r["n"] == 0 for r in out[1:]))
        gap = Series(bars[:2]+bars[3:], M)
        self.assertFalse(any(r["n"] for r in ir.replay({"A": gap}, events, 7*M)))

    def test_compact_technical(self):
        flags = ir.flags({"volumeZ": "2.1"}, 1, json.loads(ir.DEFAULT.read_text()))
        self.assertTrue(flags["volumeZ"])
        self.assertIsNone(flags["weighted"])
        self.assertIsNone(flags["rsi15"])

    def test_disjoint_windows(self):
        from unittest.mock import patch
        from research import compare_archives as ca
        paths = [ca.Path("late"), ca.Path("early")]
        stamps = dict(zip(paths, (20, 10)))
        events = [("A", t, 1, {}) for t in (2, 10, 12, 20)]
        seen = []

        def capture(data, stream, end):
            seen.extend((end, event[1]) for event in stream)
            return []

        with patch.object(ca, "snapshot", stamps.get), patch.object(ca, "ZipFile"), \
                patch.object(ca, "load_series"), patch.object(ca, "decisions", return_value=events), \
                patch.object(ca, "replay", capture):
            list(ca.compare(paths, {}))
            self.assertEqual(seen, [(10, 2), (20, 12)])
            with self.assertRaises(ValueError):
                list(ca.compare(paths*2, {}))

    def test_window_coverage_and_duplicate(self):
        from research.window_scores import aggregate
        row = dict(indicator="flow15", orientation="ORIGINAL", direction="LONG",
                   horizon=60, n=100, control_n=80, gross=.3, net020=.1,
                   excess_vs_market=.02, snapshot_ms=1)
        rows = [row, dict(row, snapshot_ms=2), dict(row, snapshot_ms=3, control_n=79)]
        self.assertIsNone(next(aggregate(rows))["consistency_score"])
        rows.append(dict(row, snapshot_ms=4, excess_vs_market=-.01))
        self.assertEqual(next(aggregate(rows))["consistency_score"], 66.67)
        with self.assertRaises(ValueError):
            list(aggregate([row, row]))
