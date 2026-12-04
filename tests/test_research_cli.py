"""End-to-end tests of the documented research commands and their JSON contracts."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
MARBLES = ROOT / "data" / "marbles.json"
SCAN_ARGS = ("--start", "RED", "--max-input", "20000", "--max-hops", "3")
RESULT_FIELDS = ("verified_profitable_route_count", "highest_verified_profit_route",
                 "spot_leader", "verified_improvement_over_spot_leader",
                 "top_verified_routes", "global_profit_upper_bound")


class ResearchCLI(unittest.TestCase):
    def cli(self, *args):
        completed = subprocess.run([sys.executable, "-B", "-m", "raven", *map(str, args)],
                                   cwd=ROOT, capture_output=True, text=True, timeout=30)
        self.assertEqual(completed.returncode, 0, completed.stderr)
        return json.loads(completed.stdout)

    def changed_snapshot(self, directory):
        # Flatten the final deep-pool price: the shallow triangle becomes the
        # best sized route; both directed paths touching the changed pool expire.
        snapshot = json.loads(MARBLES.read_text(encoding="utf-8"))
        last = next(p for p in snapshot["pools"] if p["pool_id"] == "deep-silver-red")
        last["reserve1"] = last["reserve0"]
        changed = Path(directory) / "changed.json"
        changed.write_text(json.dumps(snapshot), encoding="utf-8")
        return changed

    def assert_full_scan_equal(self, report, expected):
        self.assertEqual({field: report[field] for field in RESULT_FIELDS},
                         {field: expected[field] for field in RESULT_FIELDS})

    def test_exact_default_demo_and_scanner(self):
        demo = self.cli("demo", "--json")
        self.assertEqual(demo, self.cli("scan", MARBLES, *SCAN_ARGS, "--json"))
        self.assertEqual(demo, self.cli("demo", "--reference", "--json"))
        self.assertEqual(demo["pool_count"], 6)
        self.assertEqual([r["profit_after_pool_fees"] for r in demo["top_verified_routes"]], [651, 42])
        self.assertEqual(demo["global_profit_upper_bound"], 651)
        for method in ("pruned", "reference", "prime", "order", "prime-index"):
            with self.subTest(method=method):
                report = self.cli("scan", MARBLES, *SCAN_ARGS, "--method", method, "--json")
                self.assert_full_scan_equal(report, demo)
                self.assertTrue(report["search"]["complete_cycle_search"])
                self.assertEqual(report["search"]["method"], method)

    def test_partial_search_reserves_the_global_bound_for_complete_scans(self):
        for method in ("rich", "pipeline"):
            with self.subTest(method=method):
                report = self.cli("demo", "--json", "--method", method, "--rounds", "1", "--seed", "0")
                # This fixed colouring finds only the 42-unit route and misses 651.
                self.assertEqual(report["candidate_profit_upper_bound"], 42)
                self.assertEqual(report["verified_profitable_route_count"], 1)
                self.assertEqual(report["highest_verified_profit_route"]["profit_after_pool_fees"], 42)
                self.assertIsNone(report["global_profit_upper_bound"])
                self.assertFalse(report["search"]["complete_cycle_search"])
                self.assertEqual(report["search"]["rounds"], 1)
                self.assertEqual(report["search"]["seed"], 0)

    def test_replay_selectively_refreshes_one_pool_and_agrees_with_cold_scans(self):
        with tempfile.TemporaryDirectory() as tmp:
            changed = self.changed_snapshot(tmp)
            inputs = (MARBLES, changed)
            expected = [self.cli("scan", p, *SCAN_ARGS, "--reference", "--json") for p in inputs]
            for method in ("order", "prime-index"):
                with self.subTest(method=method):
                    initial, refreshed = self.cli("replay", *inputs, *SCAN_ARGS, "--method", method)
                    self.assert_full_scan_equal(initial, expected[0])
                    self.assert_full_scan_equal(refreshed, expected[1])
                    self.assertEqual(initial["update"]["mode"], "initial")
                    self.assertEqual(refreshed["update"]["mode"], "selective")
                    self.assertEqual(refreshed["update"]["changed_pools"], 1)
                    self.assertEqual(refreshed["update"]["dirty_routes"], 2)
                    self.assertGreater(refreshed["search"]["cache_hits"], 0)
                    self.assertEqual(refreshed["highest_verified_profit_route"]["profit_after_pool_fees"], 42)

    def test_explicit_cache_policies_keep_the_same_winner(self):
        with tempfile.TemporaryDirectory() as tmp:
            inputs = (MARBLES, self.changed_snapshot(tmp))
            for command in ("replay", "top"):
                with self.subTest(command=command):
                    retained = self.cli(command, *inputs, *SCAN_ARGS, "--cache-policy", "retain")[1]
                    dropped = self.cli(command, *inputs, *SCAN_ARGS, "--cache-policy", "drop")[1]
                    self.assertEqual(retained["update"]["mode"], "selective")
                    self.assertEqual(dropped["update"]["mode"], "full_invalidation")
                    self.assertEqual(retained["top_verified_routes"], dropped["top_verified_routes"])
                    self.assertEqual(retained["top_verified_routes"][0]["profit_after_pool_fees"], 42)

    def test_lazy_top_k_matches_full_ranking_before_and_after_update(self):
        with tempfile.TemporaryDirectory() as tmp:
            inputs = (MARBLES, self.changed_snapshot(tmp))
            rankings = [self.cli("scan", path, *SCAN_ARGS, "--reference", "--json")["top_verified_routes"]
                        for path in inputs]
            for k, options in ((1, ()), (3, ("--core-size", "1"))):
                with self.subTest(k=k):
                    reports = self.cli("top", *inputs, *SCAN_ARGS, "--k", k, *options)
                    self.assertEqual([r["top_verified_routes"] for r in reports], [x[:k] for x in rankings])
                    self.assertEqual(reports[1]["update"]["mode"], "selective")
                    self.assertLess(reports[1]["search"]["bounds_computed"], reports[1]["search"]["indexed_routes"])

    def test_deadline_results_include_zero_budget_and_full_verification(self):
        report = self.cli("deadlines", MARBLES, *SCAN_ARGS, "--budgets-ms", "60000", "0")
        self.assertIsNone(report["block"])
        self.assertEqual(set(report["orders"]), {"traversal", "marginal", "bound"})
        for order, run in report["orders"].items():
            with self.subTest(order=order):
                self.assertEqual(run["order"], order)
                before, after = run["deadlines"]
                self.assertEqual((before["budget_ms"], before["verified_routes"], before["best_profit"]), (0, 0, 0))
                self.assertFalse(before["complete"])
                self.assertEqual((after["budget_ms"], after["verified_routes"], after["best_profit"]), (60000, 2, 651))
                self.assertTrue(after["complete"])
                self.assertTrue(run["complete"])
                self.assertEqual(run["full_winner"]["profit"], run["best_profit"])
                self.assertEqual(run["full_winner"]["pool_ids"], ["deep-red-gold", "deep-gold-silver", "deep-silver-red"])
                self.assertLessEqual(run["time_to_first_positive_ms"], run["total_ms"])
