"""Replay two adjacent mainnet captures and time full rankings on the second block."""
import argparse
import platform
from pathlib import Path

from benchmarks.cache_updates import HOPS, trial
from benchmarks.history_sample import WETH
from benchmarks.research_cycles import Workload, distribution, rotated
from raven.__main__ import describe
from raven.path_index import CycleIndex
from raven.snapshot import read_snapshot, write_json
from raven.solver import compare_rankings


CAP = 10**18


def checked_quote(route, pools):
    if route is None:
        return None
    amounts = [route.amount_in]
    for pool_id, token_in, token_out in zip(route.pool_ids, route.tokens, route.tokens[1:]):
        pool = pools[pool_id]
        if {token_in, token_out} != {pool.token0, pool.token1}:
            raise AssertionError("Winner does not follow its reported token path")
        amounts.append(pool.quote(token_in, amounts[-1]))
    if amounts[-1] != route.amount_out:
        raise AssertionError("Independent pool replay changed the winning quote")
    return {**describe(route), "hop_outputs_raw": amounts[1:]}


def replay(first_path, second_path, repeats):
    if repeats < 1:
        raise ValueError("repeats must be positive")
    captures = [read_snapshot(path) for path in (first_path, second_path)]
    (first_meta, first), (second_meta, second) = captures
    for metadata, _ in captures:
        if metadata.get("kind", "ethereum_mainnet") != "ethereum_mainnet":
            raise ValueError("expected an Ethereum mainnet pool capture")
    if (int(second_meta["block_number"]) != int(first_meta["block_number"]) + 1
            or first_meta["block_hash"].lower() == second_meta["block_hash"].lower()):
        raise ValueError("expected two distinct captures at consecutive ascending block heights")
    before, after = ({p.pool_id: p for p in pools} for _, pools in captures)
    if before.keys() != after.keys() or any(
            (p.token0, p.token1, p.fee_bps) != (after[k].token0, after[k].token1, after[k].fee_bps)
            for k, p in before.items()):
        raise ValueError("expected a fixed catalog of pool IDs, token pairs and fees")
    changed = {key for key in before if before[key] != after[key]}
    index = CycleIndex(first, WETH, HOPS)
    dirty = sum(not changed.isdisjoint(path) for path in index.paths)
    blocks, positive_sets = [], []
    for i, (metadata, pools) in enumerate(captures):
        if i:
            update = index.update(pools)
            if update["changed_pools"] != len(changed) or update["dirty_routes"] != dirty:
                raise AssertionError("Index change counters disagree with pool and route inspection")
        reference = compare_rankings(pools, WETH, CAP, HOPS, optimized=False)
        if compare_rankings(pools, WETH, CAP, HOPS) != reference or index.query(CAP) != reference:
            raise AssertionError("Reference, pruned and indexed rankings differ")
        identities = after if i else before
        best = reference.sized_winner
        blocks.append({
            "block_number": int(metadata["block_number"]), "block_hash": metadata["block_hash"],
            "pool_count": len(pools), "token_count": len({t for p in pools for t in (p.token0, p.token1)}),
            "structural_routes": len(index.paths), "profitable_routes": len(reference.opportunities),
            "marginal_winner": checked_quote(reference.marginal_winner, identities),
            "sized_winner": checked_quote(best, identities),
            "global_profit_upper_bound_wei": reference.max_profit_upper_bound,
            "optimality_gap_wei": reference.max_profit_upper_bound - (best.profit if best else 0),
            "index_stats": index.last_query_stats.copy(),
        })
        positive_sets.append({op.pool_ids for op in reference.opportunities})

    # Each indexed trial builds and queries block one before starting the update timer.
    start = Workload(str(first_meta["block_number"]), first, WETH, CAP, first_meta["block_hash"])
    methods = ("fresh_pruned", "auto")
    raw = {method: [] for method in methods}
    setup_times = []
    for iteration in range(repeats + 1):
        for method in rotated(methods, iteration):
            answer, elapsed, setup, _ = trial(method, start, second)
            if answer != reference:
                raise AssertionError(f"{method} changed the complete second-block ranking")
            if iteration:
                raw[method].append(elapsed)
                if setup is not None:
                    setup_times.append(setup)
    old, new = positive_sets
    return {
        "start_token": WETH, "max_input_wei": CAP, "max_hops": HOPS,
        "blocks": blocks,
        "transition": {**update, "changed_pool_ids": sorted(changed),
                       "positive_entered": len(new - old), "positive_exited": len(old - new),
                       "positive_at_both": len(old & new)},
        "timing": {
            "repeats": repeats, "python": platform.python_version(), "platform": platform.platform(),
            "protocol": "Second block, complete ranked reports. First run discarded per method. "
                        "Method order alternates. Timings start from in-memory pools and exclude RPC, "
                        "disk, validation and the indexed first-block setup recorded separately.",
            "fresh_pruned": distribution(raw["fresh_pruned"]),
            "indexed_update_and_query": distribution(raw["auto"]),
            "indexed_first_block_build_and_query": distribution(setup_times),
        },
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("first", type=Path)
    parser.add_argument("second", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--repeats", type=int, default=10)
    args = parser.parse_args()
    write_json(args.output, replay(args.first, args.second, args.repeats))


if __name__ == "__main__":
    main()
