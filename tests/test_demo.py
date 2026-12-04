import json
import tempfile
import unittest
from pathlib import Path

from raven.__main__ import ROOT, scan
from raven.snapshot import read_snapshot, write_json


class MarbleDemo(unittest.TestCase):
    def test_route_reversal_against_all_integer_sizes(self):
        path = ROOT / "data" / "marbles.json"
        snapshot = json.loads(path.read_text())
        report = scan(path, "RED", 20000, 3, False, 5)
        self.assertEqual(report, scan(path, "RED", 20000, 3, True, 5))
        # Independent replay of the two forward triangles in the fixture.
        # No shared solver calls, and no continuous sizing approximation.
        optima = []
        for triangle in (snapshot["pools"][:3], snapshot["pools"][3:]):
            best = 0
            for size in range(1, 20001):
                output = size
                for pool in triangle:
                    fee_adjusted = 997 * output
                    output = (fee_adjusted * pool["reserve1"]) // (1000 * pool["reserve0"] + fee_adjusted)
                best = max(best, output - size)
            optima.append(best)
        self.assertEqual(optima, [42, 651])
        self.assertEqual(report["spot_leader"]["profit_after_pool_fees"], optima[0])
        self.assertEqual(report["highest_verified_profit_route"]["profit_after_pool_fees"], optima[1])
        self.assertEqual(report["global_profit_upper_bound"], optima[1])
        self.assertEqual(report["verified_improvement_over_spot_leader"], 609)

    def test_snapshot_validation(self):
        with tempfile.TemporaryDirectory() as tmp:
            src = json.loads((ROOT / "data" / "marbles.json").read_text())
            path = Path(tmp) / "data" / "invalid.json"
            src["pools"][0]["reserve0"] = 1.2
            write_json(path, src)
            with self.assertRaisesRegex(ValueError, "integer"):
                read_snapshot(path)
            src["pools"][0]["reserve0"] = "10000"
            src["pools"].append(src["pools"][0])
            write_json(path, src)
            with self.assertRaisesRegex(ValueError, "duplicate"):
                read_snapshot(path)

    def test_absent_start_token_is_reported(self):
        with self.assertRaisesRegex(ValueError, "does not occur"):
            scan(ROOT / "data" / "marbles.json", "MISSPELLED", 100, 3, False, 5)
