"""Read Ethereum V2 reserves. GeckoTerminal supplies candidates, never swap prices.

Index: https://api.geckoterminal.com/docs/index.html
Factory and reserve ABI: https://github.com/Uniswap/v2-core/tree/master/contracts
Hash-pinned calls: https://eips.ethereum.org/EIPS/eip-1898
"""

import json
import re
import time
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

from .snapshot import read_snapshot


FACTORIES = {
    "uniswap_v2": "0x5c69bee701ef814a2b6a3edd4b1652cb9cc5aa6f",
    "sushiswap": "0xc0aee478e3658e2610c5f7a4a2e1777ce9e4f2ac",
}
GECKO = "https://api.geckoterminal.com/api/v2/networks/eth/dexes"
ADDRESS = re.compile(r"0x[0-9a-fA-F]{40}")
ZERO = "0x" + "0" * 40


class CaptureError(ValueError):
    """An upstream or input failure that prevents a trustworthy snapshot."""


def _request(url, payload=None):
    # Avoid exposing keys embedded in provider URLs or echoed by upstream servers.
    service = "Ethereum RPC" if payload is not None else "GeckoTerminal"
    body = None if payload is None else json.dumps(payload).encode()
    request = Request(url, data=body, headers={
        "Accept": "application/json", "Content-Type": "application/json",
        "User-Agent": "raven-v2-research/1.0",
    })
    for attempt in range(3):
        try:
            with urlopen(request, timeout=25) as response:
                return json.load(response)
        except HTTPError as exc:
            delay = exc.headers.get("Retry-After", "")
            seconds = int(delay) if delay.isdigit() else 2 ** (attempt + 1)
            if exc.code in (429, 502, 503, 504) and attempt < 2 and seconds <= 30:
                time.sleep(seconds)
                continue
            raise CaptureError(f"{service} returned HTTP {exc.code}") from None
        except (URLError, OSError, ValueError) as exc:
            raise CaptureError(f"{service} request failed ({type(exc).__name__})") from None


def _rpc(url, calls):
    # Responses to batched JSON-RPC calls may arrive in any order.
    payload = [{"jsonrpc": "2.0", "id": i, "method": method, "params": params}
               for i, (method, params) in enumerate(calls)]
    single = len(payload) == 1
    reply = _request(url, payload[0] if single else payload)
    rows = [reply] if single else reply
    if not isinstance(rows, list) or len(rows) != len(payload):
        raise CaptureError("Ethereum RPC returned an incomplete batch")
    results = {}
    for row in rows:
        if not isinstance(row, dict):
            raise CaptureError("Ethereum RPC returned an invalid response")
        i = row.get("id")
        if type(i) is not int or i not in range(len(calls)) or i in results:
            raise CaptureError("Ethereum RPC returned an invalid response ID")
        if "error" in row or "result" not in row:
            raise CaptureError(f"Ethereum RPC failed for {calls[i][0]}; check block and provider support")
        results[i] = row["result"]
    return [results[i] for i in range(len(calls))]


@dataclass(frozen=True)
class Candidate:
    dex: str
    address: str
    token0: str
    token1: str
    liquidity: Decimal


def _candidate(row, dex):
    try:
        attrs = row["attributes"]
        address = attrs["address"].lower()
        ids = [row["relationships"][side]["data"]["id"] for side in ("base_token", "quote_token")]
        if not all(isinstance(i, str) and i.startswith("eth_") for i in ids):
            raise ValueError
        token0, token1 = sorted(i[4:].lower() for i in ids)
        if any(not ADDRESS.fullmatch(a) or a == ZERO for a in (address, token0, token1)):
            raise ValueError
        if token0 == token1:
            raise ValueError
        # Unpriced pools sort after pools with a positive liquidity estimate.
        liquidity = Decimal(str(attrs.get("reserve_in_usd") or 0))
        if not liquidity.is_finite() or liquidity < 0:
            raise ValueError
        return Candidate(dex, address, token0, token1, liquidity)
    except (ValueError, KeyError, TypeError, AttributeError, InvalidOperation):
        raise CaptureError("GeckoTerminal returned an invalid pool record") from None


def _discover():
    unique = {}
    for dex in FACTORIES:
        for page in range(1, 11):
            reply = _request(f"{GECKO}/{dex}/pools?page={page}&sort=h24_volume_usd_desc")
            if not isinstance(reply, dict) or not isinstance(reply.get("data"), list):
                raise CaptureError("GeckoTerminal returned an invalid pool page")
            for row in reply["data"]:
                candidate = _candidate(row, dex)
                unique.setdefault(candidate.address, candidate)
            if len(reply["data"]) < 20:
                break
    return sorted(unique.values(), key=lambda c: (-c.liquidity, c.address))


def _block(url, tag):
    block = _rpc(url, [("eth_getBlockByNumber", [tag, False])])[0]
    if not isinstance(block, dict) or not re.fullmatch(r"0x[0-9a-fA-F]{64}", str(block.get("hash"))):
        raise CaptureError("Ethereum RPC did not return the requested block")
    if not re.fullmatch(r"0x[0-9a-fA-F]+", str(block.get("number"))):
        raise CaptureError("Ethereum RPC returned an invalid block height")
    number = int(block["number"], 16)
    if tag != "finalized" and number != int(tag, 16):
        raise CaptureError("Ethereum RPC returned the wrong block height")
    return number, block["hash"].lower()


def _call(to, data, pin):
    return "eth_call", [{"to": to, "data": data}, pin]


def _words(result, count):
    if not isinstance(result, str) or not re.fullmatch(rf"0x[0-9a-fA-F]{{{count * 64}}}", result):
        raise CaptureError("Ethereum RPC returned malformed contract data")
    return [int(result[i:i + 64], 16) for i in range(2, len(result), 64)]


def _catalog(paths):
    """Reuse identities from previous live captures in caller-specified priority order."""
    unique = {}
    for path in paths:
        snapshot, pools = read_snapshot(path)
        if snapshot.get("kind", "ethereum_mainnet") != "ethereum_mainnet":
            raise CaptureError("A catalog must be an Ethereum mainnet capture")
        for row, pool in zip(snapshot["pools"], pools):
            dex = row.get("dex")
            if dex not in FACTORIES:
                raise CaptureError("A catalog pool needs a supported dex identifier")
            t0, t1 = sorted((pool.token0, pool.token1))
            c = Candidate(dex, pool.pool_id, t0, t1, Decimal(0))
            if unique.setdefault(c.address, c) != c:
                raise CaptureError("Conflicting pool identities in capture catalogs")
    return list(unique.values())


def _route_candidates(candidates, start, hops):
    """Union of all simple 2–4 hop cycles from start, before checking reserves."""
    spokes = Counter()
    inner = []
    for c in candidates:
        if start in (c.token0, c.token1):
            other = c.token1 if c.token0 == start else c.token0
            spokes[other] += 1
        else:
            inner.append(c)
    # Two parallel pools suffice for a two-swap loop.
    endpoints = {token for token, count in spokes.items() if count >= 2}
    selected = set()
    # For a four-hop cycle S-A-B-C-S, B needs two distinct neighbours
    # A and C that both connect directly to S.
    neighbours = defaultdict(set)
    if hops == 4:
        for c in inner:
            if c.token0 in spokes:
                neighbours[c.token1].add(c.token0)
            if c.token1 in spokes:
                neighbours[c.token0].add(c.token1)
    if hops >= 3:
        for c in inner:
            a, b = c.token0, c.token1
            if a in spokes and b in spokes:
                endpoints.update((a, b))
                selected.add(c.address)
            if hops == 4:
                for outer, middle in ((a, b), (b, a)):
                    if outer in spokes and len(neighbours[middle]) >= 2:
                        endpoints.add(outer)
                        selected.add(c.address)
    return [c for c in candidates if c.address in selected or
            (start in (c.token0, c.token1) and
             (c.token0 in endpoints or c.token1 in endpoints))]


def _read_batch(rpc_url, pin, batch):
    lookups = []
    for c in batch:
        data = "0xe6a43905" + c.token0[2:].zfill(64) + c.token1[2:].zfill(64)
        lookups.append(_call(FACTORIES[c.dex], data, pin))
    valid = [c for c, result in zip(batch, _rpc(rpc_url, lookups))
             if _words(result, 1)[0] == int(c.address, 16)]
    pools = []
    if valid:
        calls = [_call(c.address, "0x0902f1ac", pin) for c in valid]
        for c, result in zip(valid, _rpc(rpc_url, calls)):
            r0, r1, stamp = _words(result, 3)
            if max(r0, r1) >= 2 ** 112 or stamp >= 2 ** 32:
                raise CaptureError("Pair returned reserves outside the V2 ABI")
            if min(r0, r1) > 0:
                pools.append({"pool_id": c.address, "token0": c.token0, "token1": c.token1,
                              "reserve0": str(r0), "reserve1": str(r1), "fee_bps": 30,
                              "dex": c.dex})
    return pools, len(batch) - len(valid), len(valid) - len(pools)


def capture(rpc_url, limit=300, block_number=None, *, workers=4, start=None, max_hops=3, catalogs=()):
    """Return up to limit nonempty, factory-confirmed pools from one Ethereum block.

    Requires a batch-capable HTTP JSON-RPC endpoint supporting EIP-1898.
    Candidate ranking is contemporary even for an explicitly historical block.
    Historical reads require a provider serving state at the requested block.
    """
    if not isinstance(rpc_url, str) or urlsplit(rpc_url).scheme not in ("https", "http") or not urlsplit(rpc_url).hostname:
        raise CaptureError("Provide an HTTP(S) Ethereum RPC endpoint")
    if type(limit) is not int or limit < 1 or (not catalogs and limit > 400):
        raise CaptureError("Use a positive pool limit; limits above 400 require a catalog")
    if type(workers) is not int or not 1 <= workers <= 16:
        raise CaptureError("RPC workers must be between 1 and 16")
    if start is not None:
        if not isinstance(start, str) or not ADDRESS.fullmatch(start) or start.lower() == ZERO:
            raise CaptureError("Provide a nonzero Ethereum start token address")
        start = start.lower()
    if type(max_hops) is not int or not 2 <= max_hops <= 4:
        raise CaptureError("max_hops must be between 2 and 4")
    if block_number is not None and (type(block_number) is not int or block_number < 0):
        raise CaptureError("Block number must be a nonnegative integer")
    if _rpc(rpc_url, [("eth_chainId", [])])[0] != "0x1":
        raise CaptureError("This capture supports Ethereum mainnet (chain ID 1)")
    tag = "finalized" if block_number is None else hex(block_number)
    number, block_hash = _block(rpc_url, tag)
    pin = {"blockHash": block_hash, "requireCanonical": True}
    candidates = _catalog(catalogs) if catalogs else _discover()
    candidate_count = len(candidates)
    if start is not None:
        candidates = _route_candidates(candidates, start, max_hops)
    observed_at = datetime.now(timezone.utc).isoformat()
    pools = []
    unmatched = empty = examined = 0
    with ThreadPoolExecutor(max_workers=workers) as executor:
        while examined < len(candidates) and len(pools) < limit:
            # Bound outstanding requests and stop scheduling once the limit is met.
            end = min(len(candidates), examined + workers * 10, examined + limit - len(pools))
            futures = [executor.submit(_read_batch, rpc_url, pin, candidates[i:min(i + 10, end)])
                       for i in range(examined, end, 10)]
            for future in futures:  # Preserve discovery rank despite completion order.
                rows, mismatches, zeroes = future.result()
                pools.extend(rows)
                unmatched += mismatches
                empty += zeroes
            examined = end
    if not pools and start is None:
        raise CaptureError("No nonempty canonical V2 pools found at this block")
    if _block(rpc_url, hex(number))[1] != block_hash:
        raise CaptureError("Selected block changed during capture; rerun")
    return {
        "schema_version": 1, "chain_id": 1, "block_number": number, "block_hash": block_hash,
        "source": "Ethereum mainnet RPC, canonical Uniswap V2 and SushiSwap pairs",
        "discovery": {
            "source": ("Captured pool catalogs in input order" if catalogs else
                       "GeckoTerminal top 10 pages per DEX by 24h volume, reranked by indexed USD liquidity"),
            "index_observed_at": observed_at, "requested_limit": limit,
            "unique_candidates": candidate_count, "examined": examined,
            "topology_excluded": candidate_count - len(candidates),
            "unexamined_due_to_limit": len(candidates) - examined,
            "route_focus": {"start": start, "max_hops": max_hops} if start else None,
            "factory_mismatch_or_absent": unmatched, "empty_reserves": empty,
        },
        "pools": pools,
    }
