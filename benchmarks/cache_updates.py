"""Compare cache policies on matched reserve changes from two saved Ethereum markets."""

import argparse
import json
import platform
import random
from collections import Counter
from pathlib import Path
from time import perf_counter_ns

from benchmarks.research_cycles import BLOCKS, ROOT, distribution, real_workload, rotated
from raven.path_index import CycleIndex
from raven.routes import enumerate_paths
from raven.snapshot import write_json
from raven.solver import compare_rankings


HOPS = 4
GROUP_SIZES = (1, 4, 8, 16)
POLICIES = ("retain", "drop", "auto", "fresh_pruned", "fresh_reference")


def make_scenarios(first, second, paths, sizes, seed):
    """Rank changed pools by their participation in A's directed structural cycles."""
    old = {p.pool_id: p for p in first}
    new = {p.pool_id: p for p in second}
    if len(old) != len(first) or len(new) != len(second) or old.keys() != new.keys():
        raise ValueError("cache experiment requires the same unique pool IDs at both endpoints")
    for key, pool in old.items():
        end = new[key]
        if (pool.token0, pool.token1, pool.fee_bps) != (end.token0, end.token1, end.fee_bps):
            raise ValueError("cache experiment supports reserve-only changes")

    frequency = Counter(key for path in paths for key in path)
    coverage = {key: frequency[key] for key in sorted(old) if old[key] != new[key]}
    active = [key for key in coverage if coverage[key]]
    off_cycle = [key for key in coverage if not coverage[key]]
    shuffled = active.copy()
    random.Random(seed).shuffle(shuffled)
    groups = {
        "busy": sorted(active, key=lambda key: (-coverage[key], key)),
        "quiet": sorted(active, key=lambda key: (coverage[key], key)),
        "shuffled": shuffled,
    }

    scenarios = [("unchanged", "control", "unchanged", [])]
    for count in sizes:
        if 0 < count <= len(active):
            for cohort, members in groups.items():
                scenarios.append((f"{cohort}-{count}", "controlled", cohort, members[:count]))
    if off_cycle:
        count = min(len(off_cycle), max(sizes))
        scenarios.append((f"off-cycle-{count}", "control", "off_cycle", off_cycle[:count]))
    scenarios.append(("observed", "observed", "observed", list(coverage)))
    return coverage, scenarios


def trial(method, first, pools):
    setup_ms = None
    if method in ("fresh_reference", "fresh_pruned"):
        start = perf_counter_ns()
        answer = compare_rankings(pools, first.start, first.cap, HOPS, method == "fresh_pruned")
        elapsed_ms = (perf_counter_ns() - start) / 1_000_000
        stats = {}
    else:
        setup_start = perf_counter_ns()
        index = CycleIndex(first.pools, first.start, HOPS)
        index.query(first.cap)
        start = perf_counter_ns()
        setup_ms = (start - setup_start) / 1_000_000
        change = index.update(pools, cache_policy=method)
        answer = index.query(first.cap)
        elapsed_ms = (perf_counter_ns() - start) / 1_000_000
        stats = {"mode": change["mode"], "dirty_routes": change["dirty_routes"],
                 "changed_pools": change["changed_pools"]}
        for key in ("evaluated_routes", "sized_routes", "cache_hits"):
            stats[key] = index.last_query_stats[key]
    return answer, elapsed_ms, setup_ms, stats


def study(first, second, repeats=7, seed=2026):
    if repeats < 1:
        raise ValueError("repeats must be positive")
    if first.start != second.start or first.cap != second.cap:
        raise ValueError("both workloads must share start token and input cap")
    paths = list(enumerate_paths(first.pools, first.start, HOPS))
    coverage, scenarios = make_scenarios(first.pools, second.pools, paths, GROUP_SIZES, seed)
    second_by_id = {p.pool_id: p for p in second.pools}
    rows = []
    for row_no, (scenario, kind, cohort, members) in enumerate(scenarios):
        changed = set(members)
        pools = [second_by_id[p.pool_id] if p.pool_id in changed else p for p in first.pools]
        if kind == "observed":
            pools = second.pools
        affected = sum(not changed.isdisjoint(path) for path in paths)
        expected = compare_rankings(pools, first.start, first.cap, HOPS, False)
        samples = {method: [] for method in POLICIES}
        setups = {method: [] for method in POLICIES}
        reports = {}
        for iteration in range(repeats + 1):
            for method in rotated(POLICIES, row_no + iteration):
                answer, elapsed, setup, stats = trial(method, first, pools)
                if answer != expected:
                    raise AssertionError(f"{scenario}/{method} disagrees with the full ranked reference")
                if stats and (stats["dirty_routes"] != affected or stats["changed_pools"] != len(members)):
                    raise AssertionError(f"{scenario}/{method} disagrees with independent change counts")
                if iteration:
                    samples[method].append(elapsed)
                    if setup is not None:
                        setups[method].append(setup)
                reports[method] = stats
        for method, report in reports.items():
            report.update(distribution(samples[method]))
            if setups[method]:
                report["initial_index_and_query"] = distribution(setups[method])
        rows.append({
            "scenario": scenario, "kind": kind, "cohort": cohort,
            "changed_pools": len(members), "pool_ids": members,
            "dirty_routes": affected, "structural_routes": len(paths),
            "verified_positive_routes": len(expected.opportunities),
            "best_verified_profit_wei": expected.sized_winner.profit if expected.sized_winner else 0,
            "global_profit_upper_bound_wei": expected.max_profit_upper_bound,
            "same_ranked_report": True, "policies": reports,
        })
    return {
        "first_workload": first.name, "first_block_hash": first.block_hash,
        "second_workload": second.name, "second_block_hash": second.block_hash,
        "pools": len(first.pools), "start_token": first.start, "max_input_wei": first.cap,
        "max_hops": HOPS, "seed": seed, "repeats": repeats, "group_sizes": list(GROUP_SIZES),
        "python": platform.python_version(), "platform": platform.platform(),
        "changed_pool_route_counts": coverage,
        "protocol": [
            "Each controlled case independently applies selected second-endpoint reserves to the first snapshot. "
            "Cases share the same two sources. Only the observed row is a measured market transition.",
            "High, low and shuffled selections use changed pools on at least one structural cycle. "
            "Groups are nested by size. Coverage ties use ascending pool ID. The off-cycle control has zero coverage.",
            "Discard one warm-up per method and case; rotate method order across cases and repetitions. "
            "Time in-memory update plus full ranking for indexes and from-scratch full ranking for fresh scans.",
            "Each indexed trial independently builds and fully queries the first snapshot before the update clock. "
            "These setup timings are recorded separately. Inputs, RPC, disk I/O and validation are outside all timers.",
            "Compare complete RankingComparison objects including positive order, concrete sizes, marginal winner "
            "and global upper bound against the unpruned reference after every trial.",
        ],
        "rows": rows,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repeats", type=int, default=7)
    parser.add_argument("--seed", type=int, default=2026)
    parser.add_argument("--output", type=Path, help="Save JSON instead of printing it.")
    args = parser.parse_args()
    if args.repeats < 1:
        parser.error("--repeats must be positive")
    first, second = (real_workload(block, ROOT / "data/replay") for block in BLOCKS)
    result = study(first, second, args.repeats, args.seed)
    if args.output:
        write_json(args.output, result)
    else:
        print(json.dumps(result, indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
