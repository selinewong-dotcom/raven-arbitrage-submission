"""Run offline: python3 -m benchmarks.compare_sizing. Uses only the standard library."""
import json
import platform
import random
from collections import defaultdict
from itertools import combinations
from math import ceil, isqrt
from statistics import median
from time import perf_counter_ns

from benchmarks.history_sample import SAMPLE, WETH
from raven.bench import make_workload, START_TOKEN, MAX_INPUT
from raven.snapshot import read_snapshot, write_json
from raven.solver import Pool, compare_rankings

SEEDS = (2026, 2027, 2028, 2029, 2030)


def coefficients(route):
    """Compose the continuous V2 swaps, then optimise profit as in Wang et al."""
    a, b, c = 1, 1, 0
    for r, s in route:
        a, b, c = 997 * s * a, 1000 * r * b, 1000 * r * c + 997 * a
    return a, b, c


def replay(route, amount):
    for r, s in route:
        paid = 997 * amount
        amount = paid * s // (1000 * r + paid)
    return amount


def continuous_choice(route, cap):
    a, b, c = coefficients(route)
    floor = (isqrt(a * b) - b) // c
    sizes = {0, min(cap, max(0, floor)), min(cap, max(0, floor + 1))}
    return max((replay(route, n) - n, n) for n in sizes)


def sizing_rings():
    for seed in SEEDS:
        rng = random.Random(seed)
        for i in range(180):
            hops = 2 + i % 3
            names = ["S", "A", "B", "C"][:hops]
            scales = [16] + [rng.choice((1, 4, 16, 64)) for _ in range(hops - 1)]
            pools = []
            for j in range(hops):
                k = (j + 1) % hops
                depth = rng.randint(20, 2000)
                ratio_bps = rng.randint(8000, 12500)
                pools.append(Pool(str(j), names[j], names[k], depth * scales[j],
                                  max(1, depth * scales[k] * ratio_bps // 10000)))
            forward = [(p.reserve0, p.reserve1) for p in pools]
            reverse = [(s, r) for r, s in reversed(forward)]
            yield seed, i, pools, forward, reverse


def accuracy():
    # Each case is a ring, so the only legal cycles are its two directions.
    cases = []
    cap = 2048
    for seed, i, pools, forward, reverse in sizing_rings():
        hops = len(pools)
        exact = max(replay(route, n) - n for route in (forward, reverse) for n in range(cap + 1))
        base = max(continuous_choice(route, cap)[0] for route in (forward, reverse))
        result = compare_rankings(pools, "S", cap, hops)
        profit = result.sized_winner.profit if result.sized_winner else 0
        assert 0 <= base <= exact and 0 <= profit <= exact <= result.max_profit_upper_bound
        cases.append([seed, i, hops, exact, base, profit, result.max_profit_upper_bound])
    pos = [r for r in cases if r[3] > 0]
    return {"input_cap": cap, "case_columns": ["seed", "index", "hops", "oracle", "continuous", "raven", "bound"],
            "cases": cases, "profitable": len(pos),
            "metrics_on_profitable_cases": {
                name: {"exact": sum(r[k] == r[3] for r in pos),
                       "profit_share": sum(r[k] for r in pos) / sum(r[3] for r in pos),
                       "max_shortfall": max(r[3] - r[k] for r in pos)}
                for name, k in (("raven", 5), ("continuous", 4))}}


def timing():
    rows = []
    for kind, count in (("sparse", 1000), ("sparse", 3000), ("dense", 1035)):
        samples = {"raven": [], "reference": []}
        for seed in SEEDS:
            if kind == "sparse":
                pools = make_workload(count, seed)
            else:
                rng = random.Random(seed)
                tokens = [START_TOKEN] + [str(i) for i in range(45)]
                pools = [Pool(str(i), a, b, 10**6, 10**6 + rng.randint(-20000, 20000))
                         for i, (a, b) in enumerate(combinations(tokens, 2))]
            expected = compare_rankings(pools, START_TOKEN, MAX_INPUT, 3, False)
            assert compare_rankings(pools, START_TOKEN, MAX_INPUT, 3) == expected
            for i in range(11):
                for optimized in ((True, False) if i % 2 == 0 else (False, True)):
                    before = perf_counter_ns()
                    res = compare_rankings(pools, START_TOKEN, MAX_INPUT, 3, optimized)
                    ms = (perf_counter_ns() - before) / 1e6
                    assert res == expected
                    samples["raven" if optimized else "reference"].append(ms)
        rows.append({"shape": kind, "pools": count, "samples_ms_in_seed_order": samples,
                     "ms": {k: {"median": median(v), "p95": sorted(v)[ceil(.95 * len(v)) - 1]}
                            for k, v in samples.items()}})
    return rows


def routes(pools, start, max_hops):
    adj = defaultdict(list)
    for p in pools:
        adj[p.token0].append((p.token1, p.pool_id))
        adj[p.token1].append((p.token0, p.pool_id))

    def visit(tokens, ids):
        for dst, pid in adj[tokens[-1]]:
            if pid in ids:
                continue
            if dst == start:
                yield tuple(ids + [pid]), tuple(tokens)
            elif dst not in tokens and len(ids) + 1 < max_hops:
                yield from visit(tokens + [dst], ids + [pid])
    return list(visit([start], []))


def oriented(by_id, ids, tokens):
    out = []
    for pid, token in zip(ids, tokens):
        p = by_id[pid]
        out.append((p.reserve0, p.reserve1) if p.token0 == token else (p.reserve1, p.reserve0))
    return out


def historical(sample):
    cap = 10**18
    updates = defaultdict(list)
    for block, _, pid, r0, r1 in sample["updates"]:
        updates[block].append((pid, r0, r1))
    by_id = {p["pool_id"]: Pool(**{k: v for k, v in p.items() if k not in ("dex", "seed_block")}) for p in sample["initial"]}
    paths = routes(by_id.values(), WETH, 4)
    rows = []
    prev = {}
    for index in range(sample["count"] + 1):
        block = sample["first"] + index
        for pid, r0, r1 in updates[block]:
            old = by_id[pid]
            by_id[pid] = Pool(pid, old.token0, old.token1, r0, r1)
        gas_price = sample["base_fees"][index] + 10**9
        for method, (ids, tokens, size) in prev.items():
            out = replay(oriented(by_id, ids, tokens), size)
            rows[-1][method]["delayed_net_wei"] = out - size - gas_price * (60000 + 85000 * len(ids))
        if index == sample["count"]:
            break
        result = compare_rankings(by_id.values(), WETH, cap, 4)
        proposals = {"raven": [(op.profit, op.amount_in, op.pool_ids, op.tokens) for op in result.opportunities],
                     "continuous": [(*continuous_choice(oriented(by_id, ids, tokens), cap), ids, tokens)
                                    for ids, tokens in paths]}
        row = {"block": block}
        prev = {}
        for method, offers in proposals.items():
            best = max(((p - gas_price * (60000 + 85000 * len(ids)), p, n, ids, tokens)
                        for p, n, ids, tokens in offers), default=(0, 0, 0, (), ()))
            row[method] = {"best_gross_wei": max((p[0] for p in offers), default=0),
                           "net_wei": max(0, best[0])}
            if best[0] > 0:
                row[method].update(size=best[2], pool_ids=best[3])
                prev[method] = (best[3], best[4], best[2])
        rows.append(row)
    return {"first": sample["first"], "blocks": len(rows), "pools": len(by_id), "routes": len(paths),
            "cap_wei": cap, "gas_assumption": "60000 + 85000 per hop, block base fee + 1 gwei",
            "summary": {m: {"gross_positive":sum(r[m]["best_gross_wei"] > 0 for r in rows),
                            "net_positive":sum(r[m]["net_wei"] > 0 for r in rows),
                            "positive_after_one_full_block":sum(r[m].get("delayed_net_wei", 0) > 0 for r in rows)}
                        for m in ("raven","continuous")}, "observations": rows}


if __name__ == "__main__":
    report = {"python": platform.python_version(), "platform": platform.platform(), "seeds": SEEDS,
              "sizing_source": "https://doi.org/10.1145/3487553.3524201",
              "sizing": accuracy(), "throughput": timing()}
    fixture, pools = read_snapshot(SAMPLE.parents[1] / "data" / "mainnet-23275492.json")
    by_id = {p.pool_id: p for p in pools}
    paths = routes(pools, WETH, 4)
    result = compare_rankings(pools, WETH, 10**18, 4)
    report["historical_fixture"] = {
        "block": fixture["block_number"], "pool_count": len(pools), "cycle_count": len(paths),
        "cap_wei": 10**18, "max_hops": 4, "raven_profit_upper_bound": result.max_profit_upper_bound,
        "best_continuous_profit": max(continuous_choice(oriented(by_id, *path), 10**18)[0] for path in paths)}
    if SAMPLE.exists():
        report["historical"] = historical(json.loads(SAMPLE.read_text()))
    else:
        report["historical"] = {"status": "missing archive sample", "requested_first": 23300000, "requested_blocks": 1000}
    write_json(SAMPLE.with_name("comparison.json"), report)
