"""Repeatable, in-memory comparisons of the reference and optimized solvers."""

import platform
import random
from collections import Counter
from statistics import median
from time import perf_counter_ns

from .solver import Pool, solve


START_TOKEN = "BASE"
MAX_HOPS = 3
MAX_INPUT = 10_000


def make_workload(size, seed):
    """Generate a nested, connected pool graph with exactly size pools."""
    if size < 3:
        raise ValueError("benchmark size must be at least three pools")

    rng = random.Random(seed)
    pools = []

    def add(token0, token1, planted=False):
        liquidity = rng.randint(200_000, 2_000_000)
        quote_bps = 10_800 if planted else 10_000 + rng.randint(-12, 12)
        pools.append(Pool(
            pool_id=f"pool-{len(pools):06d}",
            token0=token0,
            token1=token1,
            reserve0=liquidity,
            reserve1=liquidity * quote_bps // 10_000,
            fee_bps=30,
        ))

    previous = None
    index = 1
    while len(pools) < size:
        current = f"T{index:06d}"
        add(START_TOKEN, current)
        if previous and len(pools) < size:
            add(previous, current, planted=(index == 2))
        if index % 8 == 0 and len(pools) < size:
            add(START_TOKEN, current)
        previous = current
        index += 1
    return pools


def _graph_stats(pools):
    """Count ordered cycles from BASE of length two or three in this topology."""
    spokes = Counter(pool.token1 for pool in pools if pool.token0 == START_TOKEN)
    two_hop = sum(count * (count - 1) for count in spokes.values())
    three_hop = sum(
        2 * spokes[pool.token0] * spokes[pool.token1]
        for pool in pools if pool.token0 != START_TOKEN
    )
    return {
        "tokens": len(spokes) + 1,
        "pool_edges_from_start": sum(spokes.values()),
        "directed_candidate_cycles": two_hop + three_hop,
    }


def run_benchmarks(sizes=(100, 300, 1000), repeats=3, seed=2026):
    """Time complete solve calls, checking every returned field outside the timer."""
    sizes = tuple(sizes)
    if not sizes or any(size < 3 for size in sizes):
        raise ValueError("provide at least one size, each at least three pools")
    if repeats < 1:
        raise ValueError("repeats must be at least one")

    rows = []
    for size in sizes:
        pools = make_workload(size, seed)
        expected = solve(pools, START_TOKEN, MAX_INPUT, MAX_HOPS, optimized=False)
        warmup = solve(pools, START_TOKEN, MAX_INPUT, MAX_HOPS, optimized=True)
        if warmup != expected:
            raise AssertionError(f"solver outputs differ at {size} pools during warm-up")
        if not expected:
            raise AssertionError("the solver missed the planted profitable triangle")

        samples = {False: [], True: []}
        for run in range(repeats):
            order = (False, True) if run % 2 == 0 else (True, False)
            for optimized in order:
                before = perf_counter_ns()
                result = solve(pools, START_TOKEN, MAX_INPUT, MAX_HOPS, optimized=optimized)
                elapsed = perf_counter_ns() - before
                if result != expected:
                    raise AssertionError(f"solver outputs changed at {size} pools")
                samples[optimized].append(elapsed / 1_000_000)
                del result
        reference_ms = median(samples[False])
        optimized_ms = median(samples[True])
        rows.append({
            "pools": size,
            **_graph_stats(pools),
            "profitable_routes": len(expected),
            "best_profit": expected[0].profit,
            "reference_median_ms": reference_ms,
            "optimized_median_ms": optimized_ms,
            "speedup": reference_ms / optimized_ms,
            "reference_samples_ms": samples[False],
            "optimized_samples_ms": samples[True],
        })

    return {
        "schema_version": 1,
        "workload": (
            "Synthetic hub with neighbouring token pairs, occasional parallel pools, "
            "one planted 8% price discrepancy and 30 bps pool fees. Each larger size "
            "extends the smaller graph for a fixed seed. Times cover a complete solve "
            "including graph construction, cycle search, sizing and result ordering. "
            "Pool generation, RPC, validation of result equality and file I/O are "
            "outside the timer. Each solver has one unmeasured warm-up per size."
        ),
        "environment": {
            "python": platform.python_version(),
            "system": platform.system(),
            "machine": platform.machine(),
        },
        "seed": seed,
        "repeats_per_solver": repeats,
        "start_token": START_TOKEN,
        "max_hops": MAX_HOPS,
        "max_input": MAX_INPUT,
        "rows": rows,
    }
