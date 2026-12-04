import json
import tempfile
import unittest
from dataclasses import replace
from fractions import Fraction
from pathlib import Path
from unittest.mock import patch

from benchmarks import research_cycles as bench
from raven.solver import Opportunity, Pool, RankingComparison


class ResearchBenchmarkTests(unittest.TestCase):
    def test_controlled_changes_count_and_identity(self):
        rows = [Pool(str(i), "A", "B", 10_000 + i, 12_000) for i in range(25)]
        self.assertEqual(bench.changed_reserves(rows, 0, 88), rows)
        for count in [1, 5]:
            changed = bench.changed_reserves(rows, count, 88)
            self.assertEqual(bench.changed_reserves(rows[::-1], count, 88)[::-1], changed)
            self.assertEqual(sum(a != b for a, b in zip(rows, changed)), count)
            for old, new in zip(rows, changed):
                self.assertEqual(old, replace(new, reserve1=old.reserve1))
                self.assertIn(new.reserve1 - old.reserve1, (0, 120))

    def test_recall_and_profit_share_distinguish_missing_winner(self):
        primary = Opportunity(("A", "B", "A"), ("1", "2"), 100, 110, Fraction(6, 5), 10)
        other = replace(primary, pool_ids=("3", "2"), amount_out=109)
        reference = RankingComparison(primary, primary, [primary, other], 10)
        partial = RankingComparison(other, other, [other], 10)
        scores = bench.quality(partial, reference)
        self.assertEqual(scores["route_recall"], 0.5)
        self.assertEqual(scores["best_verified_profit_share"], 0.9)
        empty = RankingComparison(None, None, [], 0)
        self.assertIsNone(bench.quality(empty, empty)["route_recall"])
        self.assertIsNone(bench.quality(empty, empty)["best_verified_profit_share"])
        self.assertEqual(bench.quality(empty, reference)["best_verified_profit_share"], 0)
        with self.assertRaisesRegex(AssertionError, "inconsistently sized"):
            bench.quality(replace(partial, opportunities=[replace(other, amount_out=111)]), reference)

    def test_portable_exports_agree_with_binary_summaries(self):
        catalog = bench.ROOT / "data/replay"
        for number in bench.BLOCKS:
            w = bench.real_workload(number, catalog)
            self.assertEqual(len(w.pools), 300)
            self.assertEqual(w.start, bench.WETH)
        with tempfile.TemporaryDirectory() as tmp:
            number = bench.BLOCKS[0]
            saved = json.loads((catalog / f"catalog_{number}.json").read_text())
            saved["block_hash"] = "0x" + "11" * 32
            (Path(tmp) / f"catalog_{number}.json").write_text(json.dumps(saved))
            with self.assertRaisesRegex(ValueError, "metadata"):
                bench.real_workload(number, Path(tmp))

    def test_exact_comparison_checks_more_than_positive_route_ids(self):
        empty = RankingComparison(None, None, [], 0)
        def incorrect_search(*args, method, **kwargs):
            wrong_bound = int(method == "prime")
            return replace(empty, max_profit_upper_bound=wrong_bound), {}
        no_clock = lambda fn, *args, **kwargs: (fn(*args, **kwargs), 0.0)
        w = bench.Workload("tiny", [Pool("p", "A", "B", 5, 5)], "A", 10)
        with patch.object(bench, "search", side_effect=incorrect_search), patch.object(bench, "timed", no_clock):
            with self.assertRaisesRegex(AssertionError, "prime differs"):
                bench.compare_searches(w, 2, 2026, 1, 1, 1)

    def test_top_one_survives_a_winner_change(self):
        rows = [Pool("p", "A", "B", 1000, 2000), Pool("q", "A", "B", 1000, 1000)]
        w = bench.Workload("tiny", rows, "A", 300)
        new = [replace(rows[0], reserve1=500), rows[1]]
        reference, _ = bench.search(rows, "A", 300, 2, method="reference")
        no_clock = lambda fn, *args, **kwargs: (fn(*args, **kwargs), 0.0)
        with patch.object(bench, "timed", no_clock):
            report = bench.top_trials(w, 2, 1, reference, "one", new)
        self.assertEqual(report["reference_winner"]["pool_ids"], ["p", "q"])
        self.assertEqual(report["reference_winner_after_update"]["pool_ids"], ["q", "p"])
        self.assertEqual(report["stats"]["repeat_query"]["bounds_computed"], 0)
        self.assertEqual(report["stats"]["update"]["changed_pools"], 1)
        self.assertEqual(report["timings"]["update_plus_query"]["samples_ms"], [0.0])


if __name__ == "__main__":
    unittest.main()
