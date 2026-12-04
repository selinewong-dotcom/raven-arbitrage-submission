import json
import tempfile
import unittest
from pathlib import Path

from raven.__main__ import ROOT, scan
from raven.snapshot import read_snapshot


PATH = ROOT / "data" / "mainnet-23275492.json"


class HistoricalReplay(unittest.TestCase):
    def test_six_reserves_and_six_exact_swaps(self):
        snapshot, pools = read_snapshot(PATH)
        by_id = {p.pool_id: p for p in pools}
        evidence = snapshot["provenance"]
        receipts = evidence["receipts"]
        self.assertEqual(len(pools), 6)
        self.assertCountEqual(by_id, [r["pool_id"] for r in receipts])
        for row in receipts:
            pool = by_id[row["pool_id"]]
            r0, r1 = map(int, row["sync_reserves"])
            in0, in1, out0, out1 = map(int, row["swap_amounts"])
            self.assertEqual((r0 - in0 + out0, r1 - in1 + out1), (pool.reserve0, pool.reserve1))
            self.assertEqual(pool.quote(pool.token0 if in0 else pool.token1, in0 or in1), out0 or out1)
        start = evidence["token_addresses"]["WETH"]
        for reference in (False, True):
            report = scan(PATH, start, 10**18, 3, reference, 5)
            self.assertEqual(report["global_profit_upper_bound"], 0)

    def test_receipt_anchor_cannot_stand_in_for_live_block_hash(self):
        sample = json.loads(PATH.read_text())
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "invalid.json"
            sample["kind"] = "ethereum_mainnet"
            path.write_text(json.dumps(sample))
            with self.assertRaisesRegex(ValueError, "block hash"):
                read_snapshot(path)
            sample["kind"] = "receipt_reconstruction"
            sample["provenance"]["transaction_index"] = 1
            path.write_text(json.dumps(sample))
            with self.assertRaisesRegex(ValueError, "first transaction"):
                read_snapshot(path)
