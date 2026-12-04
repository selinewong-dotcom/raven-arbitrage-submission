"""Command-line entry point. All commands are read-only with respect to Ethereum."""

import argparse
import json
import os
import sys
from pathlib import Path

from .path_index import CACHE_POLICIES, CycleIndex
from .research import INDEXED, METHODS, ResearchSession, search
from .snapshot import read_snapshot, write_json
from .solver import compare_rankings


ROOT = Path(__file__).resolve().parents[1]


def positive(text):
    value = int(text)
    if value < 1:
        raise argparse.ArgumentTypeError("expected a positive integer")
    return value


def describe(route):
    if route is None:
        return None
    rate = route.marginal_rate
    return {
        "tokens": list(route.tokens),
        "pool_ids": list(route.pool_ids),
        "marginal_rate": f"{rate.numerator}/{rate.denominator}",
        "amount_in": route.amount_in,
        "amount_out": route.amount_out,
        "profit_after_pool_fees": route.profit,
        "profit_upper_bound": route.profit_upper_bound,
    }


def snapshot_inputs(path, start, *, allow_absent=False):
    snapshot, pools = read_snapshot(path)
    synthetic = snapshot.get("kind") == "synthetic"
    start = start if synthetic else start.lower()
    discovery = snapshot.get("discovery")
    focus = discovery.get("route_focus") if isinstance(discovery, dict) else None
    focused_start = isinstance(focus, dict) and focus.get("start") == start
    if not allow_absent and not focused_start and not any(start in (pool.token0, pool.token1) for pool in pools):
        raise ValueError(f"start token {start} does not occur in this snapshot")
    return snapshot, pools, start


def scan_report(snapshot, pool_count, start, max_input, hops, top, result, stats=None):
    discovery = snapshot.get("discovery")
    focus = discovery.get("route_focus") if isinstance(discovery, dict) else None
    spot = result.marginal_winner
    sized = result.sized_winner
    complete = stats is None or stats["complete_cycle_search"]
    return {
        "source": snapshot["source"],
        "kind": snapshot.get("kind", "ethereum_mainnet"),
        "block_number": snapshot.get("block_number"),
        "block_hash": snapshot.get("block_hash"),
        "pool_count": pool_count,
        **({"capture_focus": focus} if isinstance(focus, dict) else {}),
        "start_token": start,
        "max_input": max_input,
        "max_hops": hops,
        "verified_profitable_route_count": len(result.opportunities),
        "spot_leader": describe(spot),
        "highest_verified_profit_route": describe(sized),
        "verified_improvement_over_spot_leader": (sized.profit if sized else 0) - (spot.profit if spot else 0),
        "global_profit_upper_bound": result.max_profit_upper_bound if complete else None,
        **({"search": stats, "candidate_profit_upper_bound": result.max_profit_upper_bound}
           if stats is not None else {}),
        "top_verified_routes": [describe(route) for route in result.opportunities[:top]],
        "profit_units": "raw start-token units, after pool fees and price impact, before gas",
    }


def scan(path, start, max_input, hops, reference, top, *, method=None, rounds=16, seed=2026, core_size=8):
    snapshot, pools, start = snapshot_inputs(path, start)
    stats = None
    if method:
        result, stats = search(pools, start, max_input, hops, method, rounds, seed, core_size)
    else:
        result = compare_rankings(pools, start, max_input, max_hops=hops, optimized=not reference)
    return scan_report(snapshot, len(pools), start, max_input, hops, top, result, stats)


def print_scan(report):
    label = "Synthetic example" if report["kind"] == "synthetic" else f"Ethereum block {report['block_number']}"
    print(f"{label} | {report['pool_count']} pools | input cap {report['max_input']:,} raw {report['start_token']}")
    if "capture_focus" in report:
        focus = report["capture_focus"]
        print(f"Captured subset | start {focus.get('start')} | up to {focus.get('max_hops')} hops")
    print(f"Verified profitable routes: {report['verified_profitable_route_count']}")
    for title, field in (("Best rate for a tiny trade", "spot_leader"), ("Highest verified profit", "highest_verified_profit_route")):
        route = report[field]
        if route is None:
            print(f"{title}: none")
            continue
        path = " -> ".join(route["tokens"])
        print(f"{title}: {path}")
        print(f"  Input {route['amount_in']:,} | output {route['amount_out']:,} | profit {route['profit_after_pool_fees']:,}")
    print(f"Difference between the two verified profits: {report['verified_improvement_over_spot_leader']:,}")
    if report["global_profit_upper_bound"] is None:
        print(f"Sampled candidates only | upper bound within sample: {report['candidate_profit_upper_bound']:,}")
    else:
        print(f"Profit upper bound across all eligible routes: {report['global_profit_upper_bound']:,}")
    print(report["profit_units"])


def indexed_replay(args, *, top_only=False):
    """All inputs are complete, ordered snapshots of the same token universe."""
    session = None
    previous_market = None
    reports = []
    for path in args.snapshots:
        snapshot, pools, start = snapshot_inputs(path, args.start, allow_absent=session is not None)
        market = ("synthetic" if snapshot.get("kind") == "synthetic" else snapshot["chain_id"], start)
        if previous_market is not None and market != previous_market:
            raise ValueError("replay requires snapshots from the same market and starting token")
        previous_market = market
        if session is None:
            if top_only:
                session = CycleIndex(pools, start, args.max_hops, core_size=args.core_size)
            else:
                session = ResearchSession(pools, start, args.max_hops, args.method, args.rounds,
                                          args.seed, args.core_size)
            update = {"mode": "initial"}
        else:
            update = session.update(pools, cache_policy=args.cache_policy)
        if top_only:
            winners = session.top(args.max_input, k=args.k)
            report = {"block_number": snapshot.get("block_number"), "block_hash": snapshot.get("block_hash"),
                      "start_token": start, "max_hops": args.max_hops, "max_input": args.max_input,
                      "k": args.k, "top_verified_routes": [describe(route) for route in winners],
                      "search": session.last_top_stats}
        else:
            result, stats = session.query(args.max_input)
            report = scan_report(snapshot, len(pools), start, args.max_input, args.max_hops,
                                 args.top, result, stats)
        reports.append(dict(report, update=update))
    return reports


def main(argv=None):
    parser = argparse.ArgumentParser(description="Replay, compare and benchmark multi-hop V2 arbitrage routes.")
    commands = parser.add_subparsers(dest="command", required=True)
    demo = commands.add_parser("demo", help="run the six-pool marble example")
    runner = commands.add_parser("scan", help="scan a synthetic or Ethereum mainnet snapshot")
    runner.add_argument("snapshot", type=Path)
    replay = commands.add_parser("replay", help="reuse a cycle index across ordered snapshots; outputs JSON")
    replay.add_argument("snapshots", nargs="+", type=Path)
    replay.add_argument("--method", choices=INDEXED, default="order")
    replay.add_argument("--top", type=positive, default=5)
    top = commands.add_parser("top", help="find the top K sized routes using a lazy ranked index; outputs JSON")
    top.add_argument("snapshots", nargs="+", type=Path, help="ordered full snapshots")
    top.add_argument("--k", type=positive, default=1)
    top.add_argument("--core-size", type=positive, help="use a core/shortcut catalog for the index")
    for cmd in (replay, top):
        cmd.add_argument("--cache-policy", choices=CACHE_POLICIES, default="auto",
                         help="when eligible routes change, reuse unaffected quotes (retain), "
                              "clear all quotes (drop), or let the index decide (auto)")
    deadlines = commands.add_parser("deadlines", help="measure verified profit by elapsed time; outputs JSON")
    deadlines.add_argument("snapshot", type=Path)
    deadlines.add_argument("--budgets-ms", type=float, nargs="+", default=[1, 5, 10, 50])
    for cmd in (runner, replay, top, deadlines):
        cmd.add_argument("--start", required=True, help="token ID, or mainnet ERC-20 address")
        cmd.add_argument("--max-input", required=True, type=positive, help="capital limit in raw start-token units")
        cmd.add_argument("--max-hops", type=int, choices=(2, 3, 4), default=3)
    for cmd in (demo, runner):
        mode = cmd.add_mutually_exclusive_group()
        mode.add_argument("--reference", action="store_true", help="use reference route enumeration")
        mode.add_argument("--method", choices=METHODS, help="cycle search engine (default: pruned)")
        cmd.add_argument("--json", action="store_true", help="print a machine-readable report")
        cmd.add_argument("--top", type=positive, default=5, help="number of ranked routes in the JSON report")
    for cmd in (demo, runner, replay):
        cmd.add_argument("--rounds", type=positive, default=16, help="number of seeded colourings")
        cmd.add_argument("--seed", type=int, default=2026)
        cmd.add_argument("--core-size", type=positive, default=8, help="maximum number of core tokens")
    capture = commands.add_parser("capture", help="read mainnet V2 reserves via ETH_RPC_URL")
    capture.add_argument("--output", type=Path, required=True)
    capture.add_argument("--limit", type=positive, default=300)
    capture.add_argument("--block", type=positive, help="optional historical block; needs an archival endpoint")
    capture.add_argument("--workers", type=int, choices=range(1, 17), default=4,
                         help="maximum simultaneous RPC batches (default 4)")
    capture.add_argument("--start", help="keep candidates on round trips from this token")
    capture.add_argument("--max-hops", type=int, choices=(2, 3, 4),
                         help="hop limit for --start (default 3)")
    capture.add_argument("--catalog", type=Path, action="append", default=[],
                         help="reuse pool identities from a live capture; repeat to combine catalogs")
    bench = commands.add_parser("benchmark", help="time both solvers on reproducible synthetic graphs")
    bench.add_argument("--sizes", type=positive, nargs="+", default=[100, 300, 1000])
    bench.add_argument("--repeats", type=positive, default=3)
    bench.add_argument("--seed", type=int, default=2026)
    bench.add_argument("--output", type=Path, help="save the JSON report")
    args = parser.parse_args(argv)
    try:
        if args.command in ("demo", "scan"):
            options = dict(method=args.method, rounds=args.rounds, seed=args.seed, core_size=args.core_size)
            if args.command == "demo":
                report = scan(ROOT / "data" / "marbles.json", "RED", 20000, 3, args.reference, args.top, **options)
            else:
                report = scan(args.snapshot, args.start, args.max_input, args.max_hops, args.reference, args.top, **options)
            if args.json:
                print(json.dumps(report, indent=2))
            else:
                print_scan(report)
        elif args.command in ("replay", "top"):
            print(json.dumps(indexed_replay(args, top_only=args.command == "top"), indent=2))
        elif args.command == "deadlines":
            from .deadlines import ORDERS, time_search

            snapshot, pools, start = snapshot_inputs(args.snapshot, args.start)
            results = {name: time_search(pools, start, args.max_input, args.max_hops,
                                         order=name, budgets_ms=args.budgets_ms) for name in ORDERS}
            print(json.dumps({"block": snapshot.get("block_number"), "orders": results}, indent=2))
        elif args.command == "capture":
            from .capture import capture

            rpc = os.environ.get("ETH_RPC_URL")
            if not rpc:
                raise ValueError("set ETH_RPC_URL to an Ethereum mainnet read-only RPC endpoint")
            if args.max_hops is not None and args.start is None:
                raise ValueError("capture --max-hops requires --start")
            snapshot = capture(rpc, limit=args.limit, block_number=args.block, workers=args.workers,
                               start=args.start, max_hops=args.max_hops or 3, catalogs=args.catalog)
            write_json(args.output, snapshot)
            print(f"Saved {len(snapshot['pools'])} pools at block {snapshot['block_number']} to {args.output}")
        else:
            from .bench import run_benchmarks

            report = run_benchmarks(args.sizes, args.repeats, args.seed)
            if args.output:
                write_json(args.output, report)
            print(json.dumps(report, indent=2))
    except (OSError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
