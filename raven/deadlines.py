"""Offline time-to-value experiment on one in-memory V2 reserve snapshot."""

from fractions import Fraction
from math import isfinite
from time import perf_counter_ns

from .curve import profit_bound as _profit_bound
from .routes import RouteBook
from .solver import _cycles, validate_query


ORDERS = ("traversal", "marginal", "bound")
NS_PER_MS = 1_000_000


def _ordered_routes(graph, start, max_hops, max_input, order):
    # Reference DFS visits all simple cycles and yields those with a marginal
    # rate above one. Other cycles cannot turn a profit under V2 price impact.
    cycles = _cycles(graph, start, max_hops, optimized=False)
    if order == "traversal":
        for _, hops, _ in cycles:
            yield tuple(hop.pool_id for hop in hops)
        return

    ranked = []
    for _, hops, rate in cycles:
        score = rate if order == "marginal" else _profit_bound(hops, max_input)
        ranked.append((-score, tuple(hop.pool_id for hop in hops)))
    ranked.sort()
    for _, route in ranked:
        yield route


def _deadline_budgets(budgets_ms):
    budgets = []
    for ms in budgets_ms:
        if (type(ms) not in (float, int) or ms < 0
                or (type(ms) is float and not isfinite(ms))):
            raise ValueError("budgets_ms must contain finite, nonnegative milliseconds")
        # The clock is discrete. Floor the exact decimal boundary so a fractional
        # millisecond rounded up by binary floating point never admits a late quote.
        budgets.append((int(Fraction(str(ms)) * NS_PER_MS), ms))
    if not budgets:
        raise ValueError("provide at least one timing budget")
    return sorted(budgets)


def _winner_record(winner):
    if winner is None:
        return None
    return {
        "pool_ids": list(winner.pool_ids),
        "tokens": list(winner.tokens),
        "amount_in": winner.amount_in,
        "amount_out": winner.amount_out,
        "profit": winner.profit,
        "marginal_rate": str(winner.marginal_rate),
        "profit_upper_bound": winner.profit_upper_bound,
    }


def time_search(pools, start, max_input, max_hops=3, order="traversal",
                budgets_ms=(1, 5, 10, 50), *, clock_ns=perf_counter_ns):
    """Observe a complete cold scan at inclusive wall-clock deadlines.

    The input is an already available snapshot. Timing includes pool indexing,
    graph building, DFS, any ranking/sorting, and integer sizing. Deadlines are
    sampled retrospectively; they do not interrupt a running verification.
    """
    if order not in ORDERS:
        raise ValueError("order must be traversal, marginal, or bound")
    validate_query(start, max_input, max_hops)
    budgets = _deadline_budgets(budgets_ms)
    deadlines = []
    winner = None
    first_positive_ns = None
    verified = 0
    positive = 0

    def record_checkpoint(complete):
        _, ms = budgets[len(deadlines)]
        deadlines.append({
            "budget_ms": ms,
            "best_profit": winner.profit if winner else 0,
            "verified_routes": verified,
            "complete": complete,
        })

    start_ns = clock_ns()
    book = RouteBook(sorted(pools, key=lambda pool: pool.pool_id), start)
    for route in _ordered_routes(book.graph, start, max_hops, max_input, order):
        result = book.evaluate(route, max_input)
        elapsed = clock_ns() - start_ns
        # Strict inequality admits a verification finishing exactly at the
        # deadline, including multiple finishes on the same clock tick.
        while len(deadlines) < len(budgets) and budgets[len(deadlines)][0] < elapsed:
            record_checkpoint(False)
        verified += 1
        if result is not None and result.profit > 0:
            positive += 1
            if first_positive_ns is None:
                first_positive_ns = elapsed
            if (winner is None or result.profit > winner.profit
                    or (result.profit == winner.profit and result.pool_ids < winner.pool_ids)):
                winner = result

    total_ns = clock_ns() - start_ns
    while len(deadlines) < len(budgets):
        record_checkpoint(budgets[len(deadlines)][0] >= total_ns)
    return {
        "order": order,
        "timing_scope": (
            "Cold in-memory search on a supplied snapshot, including graph construction, "
            "enumeration, ranking and integer route sizing. Deadlines are observational, "
            "not hard cutoffs. Verified routes are completed evaluations of cycles with "
            "positive marginal spread. Profit is in raw start-token units before gas."
        ),
        "deadlines": deadlines,
        "time_to_first_positive_ms": None if first_positive_ns is None else first_positive_ns / NS_PER_MS,
        "total_ms": total_ns / NS_PER_MS,
        "complete": True,
        "total_verified_routes": verified,
        "total_positive_routes": positive,
        "best_profit": winner.profit if winner else 0,
        "full_winner": _winner_record(winner),
    }
