"""Lossless core-and-shortcut search for bounded, single-route V2 arbitrage.

Inspired by Xu et al., PRIME, section V-B (https://arxiv.org/abs/2603.08337).
Their objective is split routing between different tokens. Here a route starts
and ends in the same token. Every legal route splits uniquely at its visits to
core tokens, so retaining every feasible segment preserves the search space.
"""

from collections import deque
from typing import Iterable, Iterator, NamedTuple, Optional, Tuple

from .curve import Curve, IDENTITY
from .solver import Pool, _graph


class _Segment(NamedTuple):
    end: str
    interior: Tuple[str, ...]
    pool_ids: Tuple[str, ...]
    curve: Optional[Curve]


def _distances(neighbors, start, max_hops):
    """Minimum raw hops to the anchor. Every pool can be traversed both ways."""
    depth = {start: 0}
    queue = deque([start])
    while queue:
        token = queue.popleft()
        if depth[token] == max_hops:
            continue
        for other in neighbors[token]:
            if other not in depth:
                depth[other] = depth[token] + 1
                queue.append(other)
    return depth


def _build_shortcuts(graph, core, distance, start, limit, initial_curve):
    index = {}
    for origin in core:
        segments = []

        def extend(token, interior, pool_ids, curve):
            for hop in graph[token]:
                end = hop.token_out
                hops = len(pool_ids) + 1
                # A completed cycle must get to origin and then home from end.
                if distance[origin] + hops + distance.get(end, limit + 1) > limit:
                    continue
                if hop.pool_id in pool_ids or end in interior:
                    continue
                ids = pool_ids + (hop.pool_id,)
                composed = curve.then(hop) if curve is not None else None
                if end in core:
                    # Only the anchor may be revisited to close a simple cycle.
                    if end != origin or end == start:
                        segments.append(_Segment(end, interior, ids, composed))
                else:
                    extend(end, interior + (end,), ids, composed)

        extend(origin, (), (), initial_curve)
        index[origin] = segments
    return index


def _prime_routes(pools, start, max_hops, core_size, initial_curve):
    if type(max_hops) is not int or not 2 <= max_hops <= 4:
        raise ValueError("max_hops must be an integer between 2 and 4")
    if type(core_size) is not int or core_size <= 0:
        raise ValueError("core_size must be a positive integer")
    if not isinstance(start, str) or not start:
        raise ValueError("start must be a nonempty token ID")

    graph = _graph(pools)
    if start not in graph:
        return
    neighbors = {token: {hop.token_out for hop in outgoing}
                 for token, outgoing in graph.items()}
    # On a closed walk of at most H hops every visited vertex is at most H/2
    # edges from the anchor: one of the two parts of the cycle goes there.
    distance = _distances(neighbors, start, max_hops // 2)
    ranked = sorted((token for token in distance if token != start),
                    key=lambda token: (-len(neighbors[token]), token))
    core = {start, *ranked[:core_size - 1]}
    for token in distance:
        graph[token].sort(key=lambda hop: hop.pool_id)
    index = _build_shortcuts(graph, core, distance, start, max_hops, initial_curve)
    returning = {token: [segment for segment in segments if segment.end == start]
                 for token, segments in index.items()}

    def join(token, visited_tokens, used_pools, pool_ids, curve):
        remaining = max_hops - len(pool_ids)
        segments = returning[token] if remaining == 1 else index[token]
        for segment in segments:
            end = segment.end
            if len(segment.pool_ids) + distance[end] > remaining:
                continue
            if end != start and end in visited_tokens:
                continue
            if not visited_tokens.isdisjoint(segment.interior):
                continue
            if not used_pools.isdisjoint(segment.pool_ids):
                continue
            full_curve = curve.then(segment.curve) if curve is not None else None
            ids = pool_ids + segment.pool_ids
            if end == start:
                # Output/input decreases with x; the marginal ratio at zero is
                # a/b. If a <= b even the unrounded route can never make money.
                if full_curve is None or full_curve.a > full_curve.b:
                    yield ids
            else:
                yield from join(end, visited_tokens.union(segment.interior, (end,)),
                                used_pools.union(segment.pool_ids), ids, full_curve)

    yield from join(start, {start}, set(), (), initial_curve)


def prime_paths(pools: Iterable[Pool], start: str, max_hops: int,
                core_size: int = 8) -> Iterator[Tuple[str, ...]]:
    """Yield every simple anchored route, independent of balances and fees.

    The anchor counts towards core_size. Hubs fill remaining slots by distinct
    neighbor count (token-ID tiebreak). This topology proxy avoids summing raw
    balances in unrelated tokens. The index is reusable after reserve changes.
    """
    return _prime_routes(pools, start, max_hops, core_size, None)


def prime_candidates(pools: Iterable[Pool], start: str, max_hops: int,
                     core_size: int = 8) -> Iterator[Tuple[str, ...]]:
    """Yield the snapshot's positive-marginal subset of prime_paths.

    Hop and segment curves are composed without intermediate floors. Integer
    profitability must subsequently be verified with the original pool IDs.
    """
    return _prime_routes(pools, start, max_hops, core_size, IDENTITY)
