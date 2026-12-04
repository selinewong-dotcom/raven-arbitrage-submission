"""Collect Sync logs and gas prices for the fixed historical comparison."""
import json
import os
import re
import time
from itertools import combinations
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from raven.snapshot import write_json

FIRST = 23_300_000
COUNT = 1000
SAMPLE = Path(__file__).resolve().parents[1] / "results" / "comparison-blocks.json"
WETH = "0xc02aaa39b223fe8d0a0e5c4f27ead9083c756cc2"
FACTORIES = {
    "uniswap_v2": "0x5c69bee701ef814a2b6a3edd4b1652cb9cc5aa6f",
    "sushiswap": "0xc0aee478e3658e2610c5f7a4a2e1777ce9e4f2ac",
}
TOKENS = [WETH, "0xa0b86991c6218b36c1d19d4a2e9eb0ce3606eb48",
          "0xdac17f958d2ee523a2206206994597c13d831ec7", "0x6b175474e89094c44da98b954eedeac495271d0f"]
SYNC = "0x1c411e9a96e071241c2f21f7726b17ae89e3cab4c78be50e062b03a9fffbbad1"


def _request(url, payload):
    for attempt in range(3):
        try:
            request = Request(url, data=json.dumps(payload).encode(),
                              headers={"Content-Type": "application/json", "User-Agent": "raven-v2-research/1.0"})
            with urlopen(request, timeout=25) as response:
                return json.load(response)
        except HTTPError as exc:
            delay = exc.headers.get("Retry-After", "")
            seconds = int(delay) if delay.isdigit() else 2 ** (attempt + 1)
            if exc.code in (429, 502, 503, 504) and attempt < 2 and seconds <= 30:
                time.sleep(seconds)
                continue
            raise ValueError(f"Archive RPC returned HTTP {exc.code}") from None
        except (URLError, OSError, ValueError) as exc:
            # Endpoints and provider diagnostics can contain credentials.
            raise ValueError(f"Archive RPC request failed ({type(exc).__name__})") from None


def _rpc(url, calls):
    if not calls:
        return []
    payload = [{"jsonrpc": "2.0", "id": i, "method": method, "params": params}
               for i, (method, params) in enumerate(calls)]
    if len(calls) == 1:
        rows = [_request(url, payload[0])]
    else:
        rows = _request(url, payload)
    if not isinstance(rows, list) or len(rows) != len(calls):
        raise ValueError("Archive RPC returned an incomplete batch")
    results = {}
    for row in rows:
        i = row.get("id") if isinstance(row, dict) else None
        if type(i) is not int or i not in range(len(calls)) or i in results:
            raise ValueError("Archive RPC returned an invalid response ID")
        if "error" in row or "result" not in row:
            raise ValueError(f"Archive RPC failed for {calls[i][0]}")
        results[i] = row["result"]
    return [results[i] for i in range(len(calls))]


def _block_hash(url, number):
    block, = _rpc(url, [("eth_getBlockByNumber", [hex(number), False])])
    if (not isinstance(block, dict) or not re.fullmatch(r"0x[0-9a-fA-F]+", str(block.get("number")))
            or int(block["number"], 16) != number
            or not re.fullmatch(r"0x[0-9a-fA-F]{64}", str(block.get("hash")))):
        raise ValueError("Archive RPC did not return the requested block")
    return block["hash"].lower()


def _call(address, data, pin):
    return "eth_call", [{"to": address, "data": data}, pin]


def _words(result, count):
    if not isinstance(result, str) or not re.fullmatch(rf"0x[0-9a-fA-F]{{{count * 64}}}", result):
        raise ValueError("Archive RPC returned malformed contract data")
    return [int(result[i:i + 64], 16) for i in range(2, len(result), 64)]


def fetch():
    rpc = os.getenv("RAVEN_BENCH_RPC") or os.getenv("ETH_RPC_URL") or os.getenv("RPC_URL")
    if not rpc:
        raise SystemExit("Set RAVEN_BENCH_RPC or RPC_URL to an Ethereum archive RPC to fetch this sample.")
    last = FIRST + COUNT
    parent_hash = _block_hash(rpc, FIRST - 1)
    last_hash = _block_hash(rpc, last)
    pin = {"blockHash": parent_hash, "requireCanonical": True}
    if _rpc(rpc, [("eth_chainId", [])]) != ["0x1"]:
        raise ValueError("Historical comparison requires Ethereum mainnet")
    universe = [(dex, a, b) for dex in FACTORIES for a, b in combinations(sorted(TOKENS), 2)]
    calls = [_call(FACTORIES[dex], "0xe6a43905" + a[2:].zfill(64) + b[2:].zfill(64), pin)
             for dex, a, b in universe]
    pairs = {}
    for (dex, a, b), result in zip(universe, _rpc(rpc, calls)):
        addr, = _words(result, 1)
        if addr:
            pid = f"0x{addr:040x}"
            pairs[pid] = {"dex": dex, "pool_id": pid, "token0": a, "token1": b}
    if not pairs:
        raise ValueError("No benchmark pairs were found at the start of the archive range")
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
            if (not start <= block <= end or log.get("removed")
                    or log["address"] not in pairs or log["topics"] != [SYNC]):
                raise ValueError("Archive RPC returned a Sync log outside the requested selection")
            updates.append([block, int(log["logIndex"], 16), log["address"], *_words(log["data"], 2)])
    history, = _rpc(rpc, [("eth_feeHistory", [hex(COUNT + 1), hex(last), []])])
    if int(history["oldestBlock"], 16) != FIRST:
        raise ValueError("Archive RPC fee history starts at the wrong block")
    fees = [int(x, 16) for x in history["baseFeePerGas"][:-1]]
    if len(fees) != COUNT + 1 or _block_hash(rpc, last) != last_hash:
        raise ValueError("Archive fee history is incomplete or its final block changed")
    if len({(r[0], r[1]) for r in updates}) != len(updates):
        raise ValueError("Archive RPC returned duplicate logs")
    write_json(SAMPLE, {"chain_id": 1, "first": FIRST, "count": COUNT, "source": "Ethereum JSON-RPC, factory-confirmed pairs and Sync logs",
                        "parent_hash": parent_hash, "last_hash": last_hash, "initial": list(pairs.values()),
                        "updates": sorted(updates), "base_fees": fees})


if __name__ == "__main__":
    fetch()
