import random
import tempfile
import unittest
from pathlib import Path
from threading import Barrier, Lock
from unittest.mock import patch

from raven import capture as reader
from raven.__main__ import scan
from raven.snapshot import write_json


def address(number):
    return "0x" + format(number, "040x")


def words(*values):
    return "0x" + "".join(format(n, "064x") for n in values)


def entry(pair, left, right, liquidity):
    return {
        "attributes": {"address": address(pair), "reserve_in_usd": str(liquidity)},
        "relationships": {
            "base_token": {"data": {"id": "eth_" + address(left)}},
            "quote_token": {"data": {"id": "eth_" + address(right)}},
        },
    }


class Transport:
    block_hash = "0x" + "aa" * 32

    def __init__(self):
        self.blocks = []
        self.calls = []
        self.chain = "0x1"
        self.reorg = False

    def __call__(self, url, payload=None):
        if payload is None:
            rows = ([entry(110, 3, 1, 900), entry(111, 1, 2, 300),
                     entry(111, 1, 2, 300), entry(112, 4, 5, 500)]
                    if "/uniswap_v2/" in url else [entry(210, 1, 2, 600)])
            return {"data": rows}
        if isinstance(payload, list):
            return [self.respond(item) for item in reversed(payload)]
        return self.respond(payload)

    def respond(self, item):
        method, params = item["method"], item["params"]
        if method == "eth_chainId":
            result = self.chain
        elif method == "eth_getBlockByNumber":
            self.blocks.append(params[0])
            changed = self.reorg and len(self.blocks) > 1
            result = {"number": "0x100", "hash": "0x" + "bb" * 32 if changed else self.block_hash}
        else:
            assert method == "eth_call"
            call, pin = params
            self.calls.append((call, pin))
            if call["data"].startswith("0xe6a43905"):
                left = int(call["data"][10:74], 16)
                right = int(call["data"][74:], 16)
                assert left < right
                if call["to"] == reader.FACTORIES["uniswap_v2"]:
                    pair = {(1, 3): 0, (1, 2): 111, (4, 5): 112}[left, right]
                else:
                    assert call["to"] == reader.FACTORIES["sushiswap"]
                    pair = 210
                result = words(pair)
            else:
                assert call["data"] == "0x0902f1ac"
                pair = int(call["to"], 16)
                result = words({111: 1110, 112: 0, 210: 2100}[pair], 1000, 333)
        return {"jsonrpc": "2.0", "id": item["id"], "result": result}


class CaptureTests(unittest.TestCase):
    def test_focus_matches_all_simple_cycles(self):
        rng = random.Random(43)
        for _ in range(40):
            candidates = []
            edges = {}
            for i in range(16):
                a, b = rng.sample(range(9), 2)
                c = reader.Candidate("uniswap_v2", address(i + 100), address(a + 1), address(b + 1), 0)
                candidates.append(c)
                for src, dst in ((c.token0, c.token1), (c.token1, c.token0)):
                    edges.setdefault(src, []).append((dst, c.address))
            start = address(1)
            for limit in (2, 3, 4):
                expected = set()
                def visit(token, seen, used):
                    for other, pool in edges.get(token, []):
                        if pool in used:
                            continue
                        path = used | {pool}
                        if other == start:
                            expected.update(path)
                        elif other not in seen and len(path) < limit:
                            visit(other, seen | {other}, path)
                visit(start, {start}, set())
                self.assertEqual(reader._route_candidates(candidates, start, limit),
                                 [c for c in candidates if c.address in expected])

    def test_focused_capture_and_empty_block_replay(self):
        with patch.object(reader, "_request", side_effect=Transport()):
            snapshot = reader.capture("https://node.test", start=address(1), max_hops=2)
        self.assertEqual(snapshot["discovery"]["topology_excluded"], 2)
        self.assertEqual(snapshot["discovery"]["examined"], 2)
        fake = Transport()
        with patch.object(reader, "_request", side_effect=fake):
            empty = reader.capture("https://node.test", start=address(4), max_hops=2)
        self.assertEqual(fake.calls, [])
        self.assertEqual(fake.blocks, ["finalized", "0x100"])
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "empty.json"
            write_json(path, empty)
            self.assertEqual(scan(path, address(4), 100, 2, False, 5)["global_profit_upper_bound"], 0)

    def test_thousand_pool_catalog_concurrent_batches_match_serial(self):
        rows = [{"pool_id": address(i + 10000), "token0": address(1), "token1": address(i + 2),
                 "reserve0": "1", "reserve1": "1", "fee_bps": 30, "dex": "uniswap_v2"}
                for i in range(1000)]
        barrier = Barrier(4, timeout=5)
        lock = Lock()
        first_wave = 0

        def rpc(url, calls):
            nonlocal first_wave
            method, params = calls[0]
            if method == "eth_chainId":
                return ["0x1"]
            if method == "eth_getBlockByNumber":
                return [{"number": "0x100", "hash": Transport.block_hash}]
            if params[0]["data"].startswith("0xe6a43905"):
                with lock:
                    wait = first_wave < 4
                    first_wave += 1
                if wait:
                    barrier.wait()
                return [words(int(args[0]["data"][-64:], 16) + 9998) for _, args in calls]
            return [words(700, 900, 15) for _ in calls]

        with tempfile.TemporaryDirectory() as tmp, patch.object(reader, "_rpc", side_effect=rpc):
            path = Path(tmp) / "catalog.json"
            write_json(path, {"schema_version": 1, "chain_id": 1, "block_number": 1,
                              "block_hash": "0x" + "11" * 32, "source": "test", "pools": rows})
            parallel = reader.capture("https://node.test", 1000, workers=4, catalogs=[path, path])
            serial = reader.capture("https://node.test", 1000, workers=1, catalogs=[path])
        self.assertEqual(parallel["pools"], serial["pools"])
        self.assertEqual([p["pool_id"] for p in parallel["pools"]], [r["pool_id"] for r in rows])
        self.assertTrue(all(p["reserve0"] == "700" for p in parallel["pools"]))

    def test_pool_identity_liquidity_order_reserves_and_pin(self):
        fake = Transport()
        with patch.object(reader, "_request", side_effect=fake):
            snapshot = reader.capture("https://example.test/secret")
        self.assertNotIn("secret", str(snapshot))
        self.assertEqual(snapshot["block_number"], 256)
        self.assertEqual(snapshot["block_hash"], fake.block_hash)
        self.assertEqual(fake.blocks, ["finalized", "0x100"])
        self.assertTrue(fake.calls)
        for _, pin in fake.calls:
            self.assertEqual(pin, {"blockHash": fake.block_hash, "requireCanonical": True})
        self.assertEqual([(p["pool_id"], p["reserve0"], p["fee_bps"]) for p in snapshot["pools"]],
                         [(address(210), "2100", 30), (address(111), "1110", 30)])
        self.assertEqual(snapshot["discovery"]["unique_candidates"], 4)
        self.assertEqual(snapshot["discovery"]["factory_mismatch_or_absent"], 1)
        self.assertEqual(snapshot["discovery"]["empty_reserves"], 1)

    def test_requested_block_and_limit(self):
        fake = Transport()
        with patch.object(reader, "_request", side_effect=fake):
            result = reader.capture("https://node.test", 1, 256)
        self.assertEqual(fake.blocks, ["0x100", "0x100"])
        self.assertEqual([p["pool_id"] for p in result["pools"]], [address(210)])

    def test_reorg_aborts(self):
        fake = Transport()
        fake.reorg = True
        with patch.object(reader, "_request", side_effect=fake), self.assertRaisesRegex(reader.CaptureError, "changed"):
            reader.capture("https://node.test")

    def test_wrong_network_fails_before_discovery(self):
        fake = Transport()
        fake.chain = "0x38"
        with patch.object(reader, "_request", side_effect=fake), self.assertRaisesRegex(reader.CaptureError, "mainnet"):
            reader.capture("https://node.test")
        self.assertEqual(fake.blocks, [])

    def test_malformed_batch_fails_without_endpoint_disclosure(self):
        with patch.object(reader, "_request", return_value={"id": 0, "error": {"message": "key-123"}}):
            with self.assertRaises(reader.CaptureError) as error:
                reader.capture("https://node.test/key-123")
        self.assertNotIn("key-123", str(error.exception))
        duplicate = [{"id": 0, "result": 12}, {"id": 0, "result": 34}]
        with patch.object(reader, "_request", return_value=duplicate), self.assertRaisesRegex(reader.CaptureError, "ID"):
            reader._rpc("https://node.test", [("eth_call", []), ("eth_call", [])])
