"""Archive benchmark transport and replay inputs without a live provider."""
import unittest
from unittest.mock import patch

from benchmarks import history_sample as history


class HistoricalSampleTests(unittest.TestCase):
    def test_out_of_order_batch_and_bad_provider_payload(self):
        calls = [("first", []), ("second", [])]
        with patch.object(history, "_request", return_value=[
                {"id": 1, "result": "b"}, {"id": 0, "result": "a"}]):
            self.assertEqual(history._rpc("endpoint", calls), ["a", "b"])
        with patch.object(history, "_request", return_value=[
                {"id": 0, "result": "a"}, {"id": 0, "result": "b"}]):
            with self.assertRaisesRegex(ValueError, "invalid response ID"):
                history._rpc("endpoint", calls)
        with patch.object(history, "_request", return_value={"id": 0, "error": "provider secret"}):
            with self.assertRaises(ValueError) as exc:
                history._rpc("endpoint", calls[:1])
            self.assertNotIn("provider secret", str(exc.exception))

    def test_collector_pins_reserves_and_preserves_replay_inputs(self):
        pool = "0x" + "a" * 40
        parent_hash = "0x" + "1" * 64
        last_hash = "0x" + "2" * 64

        def encoded(*words):
            return "0x" + "".join(f"{word:064x}" for word in words)

        def response(url, payload):
            if isinstance(payload, list):
                return list(reversed([response(url, row) for row in payload]))
            method, params = payload["method"], payload["params"]
            if method == "eth_getBlockByNumber":
                result = {"number": params[0], "hash": parent_hash if params[0] == "0x9" else last_hash}
            elif method == "eth_chainId":
                result = "0x1"
            elif method == "eth_call":
                self.assertEqual(params[1], {"blockHash": parent_hash, "requireCanonical": True})
                if params[0]["data"] == "0x0902f1ac":
                    self.assertEqual(params[0]["to"], pool)
                    result = encoded(1234, 5678, 9)
                else:
                    result = encoded(int(pool, 16) if payload["id"] == 0 else 0)
            elif method == "eth_getLogs":
                self.assertEqual(params[0]["address"], [pool])
                result = [{"address": pool, "blockNumber": "0xa", "logIndex": "0x0",
                           "data": encoded(1235, 5677), "topics": [history.SYNC]}]
            elif method == "eth_feeHistory":
                result = {"oldestBlock": "0xa", "baseFeePerGas": ["0x9", "0xc", "0x11"]}
            else:
                self.fail(method)
            return {"id": payload["id"], "result": result}

        with patch.dict("os.environ", {"RPC_URL": "fixture"}, clear=True), \
                patch.object(history, "FIRST", 10), patch.object(history, "COUNT", 1), \
                patch.object(history, "_request", side_effect=response), patch.object(history, "write_json") as save:
            history.fetch()
        sample = save.call_args.args[1]
        self.assertEqual((sample["parent_hash"], sample["last_hash"]), (parent_hash, last_hash))
        self.assertEqual(sample["initial"][0]["reserve0"], 1234)
        self.assertEqual(sample["updates"], [[10, 0, pool, 1235, 5677]])
        self.assertEqual(sample["base_fees"], [9, 12])
