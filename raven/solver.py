"""Single-snapshot cyclic arbitrage for constant-product pools with an input fee.

Amounts are integers in each token's smallest unit. A route cannot reuse a pool,
so quoting each hop against its original reserves is valid for the whole route.
"""
from dataclasses import dataclass
from fractions import Fraction
from heapq import heappop, heappush
from typing import Dict, Iterable, List, NamedTuple, Optional, Sequence, Tuple

from .curve import compose


BPS = 10_000
# For large budgets the integer search can stop early. Its remaining upper
# bound is returned with the best size actually quoted.
SIZE_SEARCH_STEPS = 32


@dataclass(frozen=True)
class Pool:
    pool_id: str
    token0: str
    token1: str
    reserve0: int
    reserve1: int
    fee_bps: int = 30

    def __post_init__(self):
        if any(not isinstance(s, str) or not s for s in (self.pool_id, self.token0, self.token1)):
            raise ValueError("pool and token IDs must be nonempty strings")
        if self.token0 == self.token1:
            raise ValueError("a pool needs two distinct tokens")
        if any(type(r) is not int or r <= 0 for r in (self.reserve0, self.reserve1)):
            raise ValueError("reserves must be positive integers")
        if type(self.fee_bps) is not int or not 0 <= self.fee_bps < BPS:
            raise ValueError("fee_bps must be an integer between 0 and 9999")

    def quote(self, token_in: str, amount_in: int) -> int:
        if type(amount_in) is not int or amount_in < 0:
            raise ValueError("amount_in must be a nonnegative integer")
        if token_in == self.token0:
            r_in, r_out = self.reserve0, self.reserve1
        elif token_in == self.token1:
            r_in, r_out = self.reserve1, self.reserve0
        else:
            raise ValueError("input token is absent from this pool")
        paid = amount_in * (BPS - self.fee_bps)
        return paid * r_out // (BPS * r_in + paid)


@dataclass(frozen=True)
class Opportunity:
    tokens: Tuple[str, ...]
    pool_ids: Tuple[str, ...]
    amount_in: int
    amount_out: int
    marginal_rate: Fraction
    profit_upper_bound: int

    @property
    def profit(self) -> int:
        """Round-trip profit in starting-token units, after pool fees, before gas."""
        return self.amount_out - self.amount_in


@dataclass(frozen=True)
class RankingComparison:
    marginal_winner: Optional[Opportunity]
    sized_winner: Optional[Opportunity]
    opportunities: List[Opportunity]
    max_profit_upper_bound: int


class _Hop(NamedTuple):
    pool_id: str
    token_out: str
    # Before rounding, output(x) = a*x / (b + c*x).
    a: int
    b: int
    c: int

    def quote(self, amount):
        return self.a * amount // (self.b + self.c * amount)


def _graph(pools):
    graph = {}
    seen = set()
    for pool in pools:
        if pool.pool_id in seen:
            raise ValueError("duplicate pool ID: " + pool.pool_id)
        seen.add(pool.pool_id)
        keep = BPS - pool.fee_bps
        forward = _Hop(pool.pool_id, pool.token1, keep * pool.reserve1, BPS * pool.reserve0, keep)
        reverse = _Hop(pool.pool_id, pool.token0, keep * pool.reserve0, BPS * pool.reserve1, keep)
        graph.setdefault(pool.token0, []).append(forward)
        graph.setdefault(pool.token1, []).append(reverse)
    # Public output is sorted after sizing, with explicit pool-ID tie breaks.
    return graph


def _return_rates(graph, start, max_hops):
    """Upper bounds from arbitrary walks with at most k hops back to start.

    Allowing repeated pools/tokens can only raise the bound. Currency ratios are
    compared by cross multiplication to avoid false pruning through float error.
    """
    direct = {start: (1, 1)}
    for hop in graph.get(start, ()):
        # Reverse direction of a start edge: same fee, swapped reserves.
        num = (hop.b // BPS) * hop.c
        den = (hop.a // hop.c) * BPS
        old = direct.get(hop.token_out)
        if old is None or num * old[1] > old[0] * den:
            direct[hop.token_out] = (num, den)
    rates = [{start: (1, 1)}, direct]
    for _ in range(1, max_hops):
        previous = rates[-1]
        current = previous.copy()
        for token, outgoing in graph.items():
            best_num, best_den = current.get(token, (0, 1))
            for hop in outgoing:
                suffix = previous.get(hop.token_out)
                if suffix is None:
                    continue
                numerator, denominator = hop.a * suffix[0], hop.b * suffix[1]
                if numerator * best_den > best_num * denominator:
                    best_num, best_den = numerator, denominator
            if best_num:
                current[token] = (best_num, best_den)
        rates.append(current)
    return rates


def _cycles(graph, start, max_hops, optimized):
    rates = _return_rates(graph, start, max_hops - 1) if optimized else None

    def walk(current, tokens, used_pools, hops, numerator, denominator):
        for hop in graph.get(current, ()):
            if hop.pool_id in used_pools:
                continue
            destination = hop.token_out
            next_num = numerator * hop.a
            next_den = denominator * hop.b
            if destination == start:
                if next_num > next_den:
                    yield tokens + (start,), hops + (hop,), Fraction(next_num, next_den)
                continue

            remaining = max_hops - len(hops) - 1
            if not remaining or destination in tokens:
                continue
            if rates is not None:
                suffix = rates[remaining].get(destination)
                if suffix is None or next_num * suffix[0] <= next_den * suffix[1]:
                    continue
            yield from walk(destination, tokens + (destination,), used_pools | {hop.pool_id},
                            hops + (hop,), next_num, next_den)

    yield from walk(start, (start,), set(), (), 1, 1)


def _size(hops: Sequence[_Hop], cap: int) -> Tuple[int, int, int]:
    """Find an achievable size and certify an upper bound on the best profit.

    Dropping intermediate floors composes the route into A*x/(B+C*x).
    The derivative of continuous profit vanishes at (sqrt(A*B)-B)/C.
    The actual integer route is monotone and never exceeds this relaxation.
    """
    evaluated: Dict[int, int] = {}
    best_in = best_out = 0

    def quote(size):
        if size not in evaluated:
            amount = size
            for hop in hops:
                amount = hop.quote(amount)
            evaluated[size] = amount
        return evaluated[size]

    def consider(size):
        nonlocal best_in, best_out
        out = quote(size)
        if (out - size, -size) > (best_out - best_in, -best_in):
            best_in, best_out = size, out

    def probe(size):
        consider(size)
        output = quote(size)
        # Invert each floored hop to find the first input attaining this output
        # and the first input on the next output step, if reachable within cap.
        for target in (output, output + 1):
            if target <= 0:
                continue
            amount = target
            for hop in reversed(hops):
                divisor = hop.a - hop.c * amount
                if divisor <= 0:
                    break
                amount = (hop.b * amount + divisor - 1) // divisor
            else:
                if amount <= cap:
                    consider(amount)

    if cap <= 64:
        for size in range(1, cap + 1):
            consider(size)
        return best_in, best_out, best_out - best_in

    curve = compose(hops)
    peak = curve.peak_floor()

    def upper(lo, hi):
        return min(curve.interval_bound(lo, hi, peak), quote(hi) - lo)

    for size in (min(cap, max(1, peak)), min(cap, max(1, peak + 1)), cap, 1):
        probe(size)

    pending = []

    def enqueue(lo, hi):
        if lo <= hi:
            bound = upper(lo, hi)
            if bound > best_out - best_in:
                heappush(pending, (-bound, lo, hi))

    enqueue(1, cap)
    for _ in range(SIZE_SEARCH_STEPS):
        if not pending or -pending[0][0] <= best_out - best_in:
            break
        _, lo, hi = heappop(pending)
        middle = (lo + hi) // 2
        probe(middle)
        enqueue(lo, middle - 1)
        enqueue(middle + 1, hi)
    residual = -pending[0][0] if pending else 0
    return best_in, best_out, max(residual, best_out - best_in)


def validate_query(start_token, max_input, max_hops):
    if type(max_hops) is not int or not 2 <= max_hops <= 4:
        raise ValueError("max_hops must be an integer between 2 and 4")
    if type(max_input) is not int or max_input <= 0:
        raise ValueError("max_input must be a positive integer in base units")
    if not isinstance(start_token, str) or not start_token:
        raise ValueError("start_token must be a nonempty string")


def size_opportunity(tokens, hops, rate, cap):
    size, output, bound = _size(hops, cap)
    return Opportunity(tuple(tokens), tuple(hop.pool_id for hop in hops), size, output, rate, bound)


def classify(opportunities_to_rank) -> RankingComparison:
    """Summarise sized, marginal-positive cycles within the supplied candidate set."""
    opportunities = []
    marginal_winner = None
    global_upper = 0
    for opportunity in opportunities_to_rank:
        if opportunity is None:
            continue
        global_upper = max(global_upper, opportunity.profit_upper_bound)
        if (marginal_winner is None or opportunity.marginal_rate > marginal_winner.marginal_rate
                or (opportunity.marginal_rate == marginal_winner.marginal_rate
                    and opportunity.pool_ids < marginal_winner.pool_ids)):
            marginal_winner = opportunity
        if opportunity.profit > 0:
            opportunities.append(opportunity)
    opportunities.sort(key=lambda item: (-item.profit, item.pool_ids))
    return RankingComparison(marginal_winner, opportunities[0] if opportunities else None,
                             opportunities, global_upper)


def compare_rankings(pools: Iterable[Pool], start_token: str, max_input: int,
                     max_hops: int = 3, optimized: bool = True) -> RankingComparison:
    """Compare the best marginal-rate cycle and best verified-sized cycle over all eligible paths."""
    validate_query(start_token, max_input, max_hops)
    paths = _cycles(_graph(pools), start_token, max_hops, optimized)
    return classify(size_opportunity(tokens, hops, rate, max_input) for tokens, hops, rate in paths)


def solve(pools: Iterable[Pool], start_token: str, max_input: int, max_hops: int = 3,
          optimized: bool = True) -> List[Opportunity]:
    """Return routes with a verified positive profit, ordered by attained profit."""
    return compare_rankings(pools, start_token, max_input, max_hops, optimized).opportunities
