"""Seeded colour-coding for anchored, marginally profitable cycle candidates.

Inspired by the colour-coding principle used in RICH. This implementation uses
a reverse edge back to a fixed start token and exact fee-adjusted ratios.
It does not reproduce the paper's implementation or benchmark.
"""
import random
from dataclasses import dataclass
from typing import Iterable, Tuple

from .solver import Pool, _graph


@dataclass(frozen=True)
class _Path:
    num: int
    den: int
    ids: Tuple[str, ...]

    def extend(self, edge):
        return _Path(self.num * edge.a, self.den * edge.b, self.ids + (edge.pool_id,))

    def beats(self, other):
        if other is None:
            return True
        left = self.num * other.den
        right = other.num * self.den
        return left > right or (left == right and self.ids < other.ids)


def _near_anchor(graph, start, max_hops):
    # Every vertex on an anchored H-hop cycle is within floor(H/2) edges
    # of the anchor in the underlying undirected, bidirectionally tradable graph.
    distance = {start: 0}
    layer = {start}
    for depth in range(1, max_hops // 2 + 1):
        upcoming = {edge.token_out for token in layer for edge in graph.get(token, ())
                    if edge.token_out not in distance}
        distance.update((token, depth) for token in upcoming)
        layer = upcoming
    return distance


def _first_hops(outgoing):
    # For two-hop loops, the best outward pool may also be the return pool.
    # Two choices suffice to find the best compatible outward leg for each exit.
    leaders = {}
    for edge in outgoing:
        path = _Path(edge.a, edge.b, (edge.pool_id,))
        first, second = leaders.get(edge.token_out, (None, None))
        if path.beats(first):
            leaders[edge.token_out] = path, first
        elif path.beats(second):
            leaders[edge.token_out] = first, path
    return leaders


def _color_round(bits, first_hops, internal, returns, distance, max_hops, candidates):
    # The bitmask prevents repeated colours and hence repeated intermediate tokens.
    # For equal (mask, endpoint) with at least two intermediate tokens, all
    # continuations are equally available. Retaining the best rate is exact for
    # the best marginal cycle in this colouring, but can discard a deeper pool
    # offering more profit at a finite size.
    layer = {(bits[token], token): first for token, (first, _) in first_hops.items()}
    for used_hops in range(2, max_hops):
        next_layer = {}
        for (mask, token), prefix in layer.items():
            for edge in internal[token]:
                other = edge.token_out
                bit = bits[other]
                if mask & bit or distance[other] > max_hops - used_hops:
                    continue
                key = mask | bit, other
                path = prefix.extend(edge)
                if path.beats(next_layer.get(key)):
                    next_layer[key] = path
        for (_, token), path in next_layer.items():
            for edge in returns[token]:
                if path.num * edge.a > path.den * edge.b:
                    candidates.add(path.ids + (edge.pool_id,))
        if not next_layer:
            break
        layer = next_layer


def rich_candidates(pools: Iterable[Pool], start: str, max_hops: int, rounds: int = 16,
                    seed: int = 2026) -> Tuple[Tuple[str, ...], ...]:
    """Return deduplicated, deterministically ordered pool-ID cycles of 2..max_hops.

    Each round independently assigns each interior token one of max_hops-1
    colours. The returned set contains a marginal-rate maximiser among the
    positive colourful cycles of each round. A fixed four-hop cycle has a 2/9
    chance of being colourful per round when max_hops=4. A particular path can
    still lose its DP state to a higher-rate candidate. Sized-profit recall has
    no guarantee. Two-hop cycles have a deterministic best candidate per exit.
    """
    if type(max_hops) is not int or not 2 <= max_hops <= 4:
        raise ValueError("max_hops must be an integer between 2 and 4")
    if not isinstance(start, str) or not start:
        raise ValueError("start must be a nonempty string")
    if type(rounds) is not int or rounds <= 0:
        raise ValueError("rounds must be a positive integer")
    if type(seed) is not int:
        raise ValueError("seed must be an integer")

    graph = _graph(pools)
    distance = _near_anchor(graph, start, max_hops)
    tokens = sorted(set(distance) - {start})
    first_hops = _first_hops(graph.get(start, ()))
    returns = {v: [edge for edge in graph[v] if edge.token_out == start] for v in tokens}
    candidates = set()
    for token, (first, second) in first_hops.items():
        for edge in returns[token]:
            path = second if first.ids[0] == edge.pool_id else first
            if path is not None and path.num * edge.a > path.den * edge.b:
                candidates.add(path.ids + (edge.pool_id,))

    if max_hops > 2 and len(tokens) >= 2:
        internal = {v: [edge for edge in graph[v]
                        if edge.token_out != start and edge.token_out in distance] for v in tokens}
        rng = random.Random(seed)
        for _ in range(rounds):
            bits = {v: 1 << rng.randrange(max_hops - 1) for v in tokens}
            _color_round(bits, first_hops, internal, returns, distance, max_hops, candidates)
    return tuple(sorted(candidates))
