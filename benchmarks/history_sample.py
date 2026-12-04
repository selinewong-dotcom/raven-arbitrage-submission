"""Fetch historical inputs: python3 -m benchmarks.history_sample (read-only)."""
import os
from itertools import combinations
from pathlib import Path

from raven.capture import FACTORIES, _block, _call, _rpc, _words
from raven.snapshot import write_json

FIRST = 23_300_000
COUNT = 1000
SAMPLE = Path(__file__).resolve().parents[1] / "results" / "comparison-blocks.json"
WETH = "0xc02aaa39b223fe8d0a0e5c4f27ead9083c756cc2"
TOKENS = [WETH, "0xa0b86991c6218b36c1d19d4a2e9eb0ce3606eb48",
          "0xdac17f958d2ee523a2206206994597c13d831ec7", "0x6b175474e89094c44da98b954eedeac495271d0f"]
SYNC = "0x1c411e9a96e071241c2f21f7726b17ae89e3cab4c78be50e062b03a9fffbbad1"


def fetch():
    rpc = os.getenv("RAVEN_BENCH_RPC") or os.getenv("ETH_RPC_URL")
    if not rpc:
        raise SystemExit("Set ETH_RPC_URL to an Ethereum archive RPC to fetch this sample.")
    last = FIRST + COUNT
    _, parent_hash = _block(rpc, hex(FIRST - 1))
    _, last_hash = _block(rpc, hex(last))
    pin = {"blockHash": parent_hash, "requireCanonical": True}
    assert _rpc(rpc, [("eth_chainId", [])]) == ["0x1"]
    universe = [(dex, a, b) for dex in FACTORIES for a, b in combinations(sorted(TOKENS), 2)]
    calls = [_call(FACTORIES[dex], "0xe6a43905" + a[2:].zfill(64) + b[2:].zfill(64), pin)
             for dex, a, b in universe]
    pairs = {}
    for (dex, a, b), result in zip(universe, _rpc(rpc, calls)):
        addr, = _words(result, 1)
        if addr:
            pid = f"0x{addr:040x}"
            pairs[pid] = {"dex": dex, "pool_id": pid, "token0": a, "token1": b}
    reserves = _rpc(rpc, [_call(pid, "0x0902f1ac", pin) for pid in pairs])
    for pool, result in zip(pairs.values(), reserves):
        r0, r1, _ = _words(result, 3)
        pool.update(reserve0=r0, reserve1=r1)
    updates = []
    for start in range(FIRST, last + 1, 200):
        end = min(last, start + 199)
        logs, = _rpc(rpc, [("eth_getLogs", [{"address": list(pairs), "fromBlock": hex(start),
                             "toBlock": hex(end), "topics": [SYNC]}])])
        for log in logs:
            block = int(log["blockNumber"], 16)
            assert start <= block <= end and not log.get("removed")
            assert log["address"] in pairs and log["topics"] == [SYNC]
            updates.append([block, int(log["logIndex"], 16), log["address"], *_words(log["data"], 2)])
    history, = _rpc(rpc, [("eth_feeHistory", [hex(COUNT + 1), hex(last), []])])
    assert int(history["oldestBlock"], 16) == FIRST
    fees = [int(x, 16) for x in history["baseFeePerGas"][:-1]]
    assert len(fees) == COUNT + 1 and _block(rpc, hex(last))[1] == last_hash
    assert len(set((r[0],r[1]) for r in updates)) == len(updates)
    write_json(SAMPLE, {"chain_id": 1, "first": FIRST, "count": COUNT, "source": "Ethereum JSON-RPC, factory-confirmed pairs and Sync logs",
                        "parent_hash": parent_hash, "last_hash": last_hash, "initial": list(pairs.values()),
                        "updates": sorted(updates), "base_fees": fees})


if __name__ == "__main__":
    fetch()
