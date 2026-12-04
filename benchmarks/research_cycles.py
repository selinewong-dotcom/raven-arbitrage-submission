"""Offline comparison of bounded-cycle searches, updates and time to a verified quote."""
import argparse
import json
import os
import platform
import random
import subprocess
import tracemalloc
from dataclasses import dataclass, replace
from itertools import combinations
from pathlib import Path
from statistics import median
from time import perf_counter_ns

from benchmarks.history_sample import WETH
from raven.bench import MAX_INPUT, START_TOKEN, make_workload
from raven.deadlines import time_search
from raven.path_index import CycleIndex
from raven.research import ResearchSession, search
from raven.snapshot import read_snapshot, write_json
from raven.solver import Pool


ROOT = Path(__file__).resolve().parents[1]
BLOCKS = (26_553_531, 26_553_595)
METHODS = ("reference", "pruned", "order", "prime", "prime-index", "rich", "pipeline")
ORDERS = ("traversal", "marginal", "bound")
BUDGETS = (1, 5, 10, 50)


@dataclass(frozen=True)
class Workload:
    name: str
    pools: list
    start: str
    cap: int
    block_hash: str = ""


def real_workload(block, catalog_dir):
    """Prefer a verified portable export; otherwise invoke the offline Rust adapter."""
    source = ROOT / "data" / f"snapshot_{block}"
    summary = json.loads(source.with_suffix(".json").read_text())
    export = catalog_dir / f"catalog_{block}.json"
    if export.is_file():
        data, pools = read_snapshot(export)
    else:
        adapter = ROOT / "target/release/examples" / ("compare_capture.exe" if os.name == "nt" else "compare_capture")
        if not adapter.is_file():
            raise ValueError("Missing catalog export. Build the offline adapter with "
                             "cargo build --locked --release --example compare_capture")
        raw = subprocess.check_output([str(adapter), "catalog"], cwd=ROOT,
                                      env={**os.environ, "RAVEN_SNAPSHOT": str(source.with_suffix(".bin"))})
        data = json.loads(raw)
        pools = [Pool(r["pool_id"].lower(), r["token0"].lower(), r["token1"].lower(),
                      int(r["reserve0"]), int(r["reserve1"]), r["fee_bps"]) for r in data["pools"]]
    if (data["block_number"], data["block_hash"], len(pools)) != (block, summary["block_hash"], summary["saved_pools"]):
        raise ValueError(f"Catalog does not agree with saved metadata at block {block}")
    return Workload(f"mainnet-{block}", pools, WETH, 10**18, data["block_hash"])


def synthetic_workloads(seed):
    """Equal-price spokes with a planted spread; dense complete graph with noisy reserve ratios."""
    rng = random.Random(seed)
    names = [START_TOKEN] + [f"D{i}" for i in range(19)]
    edges = []
    for i, (a, b) in enumerate(combinations(names, 2)):
        depth = rng.randint(100_000, 500_000)
        edges.append(Pool(f"d{i}", a, b, depth, depth * rng.randrange(9800, 10201) // 10_000))
    return [Workload("sparse-1000", make_workload(1000, seed), START_TOKEN, MAX_INPUT),
            Workload("dense-190", edges, START_TOKEN, MAX_INPUT)]


def changed_reserves(pools, count, seed):
    """Increase reserve1 by 1% rounded down (minimum one unit), sampling independent of row order."""
    selected = set(random.Random(seed).sample(sorted(p.pool_id for p in pools), count))
    return [replace(p, reserve1=p.reserve1 + max(1, p.reserve1 // 100)) if p.pool_id in selected else p
            for p in pools]


def quality(result, reference):
    expected = {op.pool_ids: op for op in reference.opportunities}
    found = {op.pool_ids: op for op in result.opportunities}
    if len(found) != len(result.opportunities) or any(expected.get(ids) != op for ids, op in found.items()):
        raise AssertionError("Search returned a duplicate, unknown or inconsistently sized profitable route")
    best = result.sized_winner.profit if result.sized_winner else 0
    target = reference.sized_winner.profit if reference.sized_winner else 0
    return {
        "found_profitable_routes": len(found), "reference_profitable_routes": len(expected),
        "route_recall": len(found) / len(expected) if expected else None,
        "best_verified_profit": best, "reference_best_verified_profit": target,
        "best_verified_profit_share": best / target if target else None,
        "same_ranked_report": result == reference,
    }


def timed(function, *args, **kwargs):
    start = perf_counter_ns()
    result = function(*args, **kwargs)
    return result, (perf_counter_ns() - start) / 1_000_000


def distribution(samples):
    return {"median_ms": median(samples), "samples_ms": samples}


def rotated(values, iteration):
    offset = iteration % len(values)
    return values[offset:] + values[:offset]


def compare_searches(w, hops, seed, repeats, rounds, core):
    params = dict(max_hops=hops, rounds=rounds, seed=seed, core_size=core)
    expected, _ = search(w.pools, w.start, w.cap, method="reference", **params)
    samples = {name: [] for name in METHODS}
    reports = {}
    for iteration in range(repeats + 1):
        answers = {}
        for method in rotated(METHODS, iteration):
            (result, stats), elapsed = timed(search, w.pools, w.start, w.cap, method=method, **params)
            if method not in ("rich", "pipeline") and result != expected:
                raise AssertionError(f"{method} differs from the reference on {w.name}")
            answers[method] = result
            if iteration:
                samples[method].append(elapsed)
            reports[method] = {"accuracy": quality(result, expected), "stats": stats}
        if answers["rich"] != answers["pipeline"]:
            raise AssertionError("The pipeline changed the ranking of RICH candidates")
    for name, report in reports.items():
        report["cold_search"] = distribution(samples[name])
    return expected, reports


def deadline_traces(w, hops, repeats, expected):
    best = expected.sized_winner
    observations = {order: [] for order in ORDERS}
    for iteration in range(repeats):
        for order in rotated(ORDERS, iteration):
            trace = time_search(w.pools, w.start, w.cap, max_hops=hops, order=order, budgets_ms=BUDGETS)
            winner = trace["full_winner"]
            if (trace["best_profit"] != (best.profit if best else 0)
                    or (tuple(winner["pool_ids"]) if winner else None) != (best.pool_ids if best else None)):
                raise AssertionError(f"Completed deadline traversal differs on {w.name}/{order}")
            observations[order].append(trace)
    return observations


def _new_session(w, hops, method, seed, rounds, core):
    if method == "order":
        return CycleIndex(w.pools, w.start, max_hops=hops)
    return ResearchSession(w.pools, w.start, max_hops=hops, method="pipeline",
                           seed=seed, rounds=rounds, core_size=core)


def _query(index, cap, method):
    if method == "order":
        result = index.query(cap)
        return result, index.last_query_stats
    return index.query(cap)


def _memory(w, hops, method, seed, rounds, core):
    """Measure one independent live Python index, excluding pre-existing pool objects."""
    tracemalloc.start()
    try:
        before, _ = tracemalloc.get_traced_memory()
        index = _new_session(w, hops, method, seed, rounds, core)
        built, peak_build = tracemalloc.get_traced_memory()
        _query(index, w.cap, method)
        warm, peak_warm = tracemalloc.get_traced_memory()
        return {"retained_build_bytes": built - before, "peak_build_bytes": peak_build - before,
                "retained_after_query_bytes": warm - before, "peak_build_and_query_bytes": peak_warm - before}
    finally:
        tracemalloc.stop()


def cache_trials(w, states, hops, seed, repeats, rounds, core):
    """Each timed update starts from the original primed snapshot, including zero changes."""
    base, _ = search(w.pools, w.start, w.cap, hops, method="reference")
    rich_base, _ = search(w.pools, w.start, w.cap, hops, method="rich", seed=seed, rounds=rounds)
    expected = {}
    for label, new in states:
        exact, _ = search(new, w.start, w.cap, hops, method="reference")
        approximate, _ = search(new, w.start, w.cap, hops, method="rich", seed=seed, rounds=rounds)
        expected[label] = (exact, approximate)
    reports = {}
    for method in ("order", "pipeline"):
        build, cold, repeat_query = [], [], []
        for _ in range(repeats):
            index, ms = timed(_new_session, w, hops, method, seed, rounds, core)
            build.append(ms)
            (answer, _), ms = timed(_query, index, w.cap, method)
            cold.append(ms)
            (again, warm_stats), ms = timed(_query, index, w.cap, method)
            repeat_query.append(ms)
            if answer != again or answer != (base if method == "order" else rich_base):
                raise AssertionError(f"{method} cold or repeat query disagrees")
        changes = {}
        for label, new in states:
            exact, approximate = expected[label]
            update_ms, query_ms, combined_ms = [], [], []
            for _ in range(repeats):
                index = _new_session(w, hops, method, seed, rounds, core)
                _query(index, w.cap, method)
                update_stats, ms_update = timed(index.update, new)
                (answer, scan_stats), ms_query = timed(_query, index, w.cap, method)
                if answer != (exact if method == "order" else approximate):
                    raise AssertionError(f"{method} after {label} differs from a fresh search")
                update_ms.append(ms_update)
                query_ms.append(ms_query)
                combined_ms.append(ms_update + ms_query)
            changes[label] = {"update": distribution(update_ms), "query_after_update": distribution(query_ms),
                              "update_plus_query": distribution(combined_ms), "update_stats": update_stats,
                              "query_stats": scan_stats, "accuracy": quality(answer, exact)}
        reports[method] = {
            "build": distribution(build), "first_query": distribution(cold),
            "repeat_query": distribution(repeat_query), "repeat_query_stats": warm_stats,
            "index_memory": _memory(w, hops, method, seed, rounds, core), "updates": changes,
        }
    return reports


def top_trials(w, hops, repeats, expected, label, new_pools):
    """Compare the exact top-one prefix to a full fresh ranking at both reserve states."""
    after, _ = search(new_pools, w.start, w.cap, hops, method="reference")
    samples = {name: [] for name in ("build", "first_query", "build_plus_first_query",
                                     "repeat_query", "update", "query_after_update", "update_plus_query")}
    stats = {}
    for _ in range(repeats):
        index, build_ms = timed(CycleIndex, w.pools, w.start, hops)
        samples["build"].append(build_ms)
        cold, query_ms = timed(index.top, w.cap, k=1)
        samples["first_query"].append(query_ms)
        samples["build_plus_first_query"].append(build_ms + query_ms)
        stats["first_query"] = index.last_top_stats.copy()
        warm, warm_ms = timed(index.top, w.cap, k=1)
        samples["repeat_query"].append(warm_ms)
        stats["repeat_query"] = index.last_top_stats.copy()
        update, update_ms = timed(index.update, new_pools)
        samples["update"].append(update_ms)
        changed, changed_ms = timed(index.top, w.cap, k=1)
        samples["query_after_update"].append(changed_ms)
        samples["update_plus_query"].append(update_ms + changed_ms)
        stats["query_after_update"] = index.last_top_stats.copy()
        stats["update"] = update
        if cold != expected.opportunities[:1] or warm != cold or changed != after.opportunities[:1]:
            raise AssertionError(f"Top-one route differs from full reference on {w.name}/{label}")

    def winner(report):
        best = report.sized_winner
        return {"pool_ids": list(best.pool_ids), "profit": best.profit} if best else None

    return {"k": 1, "update_scenario": label, "reference_winner": winner(expected),
            "reference_winner_after_update": winner(after), "matches_reference": True,
            "timings": {name: distribution(values) for name, values in samples.items()}, "stats": stats}


def benchmark(repeats, seeds, hops, rounds, core, catalog_dir):
    first, second = [real_workload(b, catalog_dir) for b in BLOCKS]
    rows = []
    for seed in seeds:
        for w in [first, second, *synthetic_workloads(seed)]:
            states = [("zero", w.pools), ("one", changed_reserves(w.pools, 1, seed)),
                      ("twenty_percent", changed_reserves(w.pools, max(1, len(w.pools) // 5), seed))]
            # The two real snapshots are separated by 64 blocks, not adjacent blocks.
            if w is first:
                states.append(("next_saved_snapshot", second.pools))
            top_label, top_pools = states[-1] if w is first else states[1]
            for limit in hops:
                expected, searches = compare_searches(w, limit, seed, repeats, rounds, core)
                rows.append({
                    "workload": w.name, "block_hash": w.block_hash or None, "pools": len(w.pools),
                    "tokens": len({token for p in w.pools for token in (p.token0, p.token1)}),
                    "start": w.start, "max_input": w.cap, "max_hops": limit, "seed": seed,
                    "searches": searches, "time_to_value": deadline_traces(w, limit, repeats, expected),
                    "session": cache_trials(w, states, limit, seed, repeats, rounds, core),
                    "top_k": top_trials(w, limit, repeats, expected, top_label, top_pools),
                })
    return {"schema_version": 1, "platform": platform.platform(), "python": platform.python_version(),
            "repeats": repeats, "seeds": seeds, "max_hops": hops, "rounds": rounds, "core_size": core,
            "budgets_ms": BUDGETS,
            "methodology": {
                "cold": "From in-memory pools through discovery, sizing and ranking; one discarded run per method, rotating method order; excludes source file I/O and network.",
                "cache": "Fresh index and initial query before every update. Controlled changes increase selected reserve1 by 1% (minimum one raw unit), sampled without replacement from sorted pool IDs. Synthetic reserve perturbations are not observations. next_saved_snapshot is the observed 64-block transition.",
                "memory": "Separate untimed tracemalloc run; Python allocations over pre-existing pool objects. Retained values after construction and after the first query are not process RSS.",
                "accuracy": "Reference enumerates legal routes with the same bounded integer sizer. Route recall counts verified positive routes. Profit share compares the best actually quoted profit. No positive reference makes either ratio null. Raw profits exclude gas.",
                "top_k": "A fresh ORDER index serves k=1, repeats the same query, then applies the next observed snapshot if available or one controlled reserve change. Each returned full Opportunity must equal the first entry from exhaustive route enumeration with the same integer sizer.",
                "deadlines": "Each trace is a complete offline run and logs what was verified by each deadline. Order rotates across repeats. No forced stop or network traffic.",
                "seeds": "Seed controls synthetic graphs, controlled reserve changes, and randomized search. Multiple seeds on the same block are not independent market observations.",
            }, "rows": rows}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--snapshot-dir", type=Path, default=ROOT / "data/replay")
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument("--seeds", nargs="+", type=int, default=[2026, 2027])
    parser.add_argument("--hops", nargs="+", type=int, choices=(2, 3, 4), default=[3, 4])
    parser.add_argument("--rounds", type=int, default=16)
    parser.add_argument("--core-size", type=int, default=8)
    args = parser.parse_args()
    if min(args.repeats, args.rounds, args.core_size) < 1:
        parser.error("repeats, rounds and core size must be positive")
    report = benchmark(args.repeats, args.seeds, args.hops, args.rounds, args.core_size, args.snapshot_dir)
    write_json(args.output, report)


if __name__ == "__main__":
    main()
