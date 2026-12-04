"""Shared route representation for the research scanners. IDs retain parallel pool identity."""

from fractions import Fraction

from .solver import _graph, classify, size_opportunity, validate_query


class RouteBook:
    def __init__(self, pools, start):
        self.start = start
        self.graph = _graph(pools)
        self._by_token_and_pool = {(token, hop.pool_id): hop
                                   for token, edges in self.graph.items() for hop in edges}

    def hops(self, route_ids):
        token = self.start
        hops = []
        seen_tokens = {token}
        for i, pool_id in enumerate(route_ids, 1):
            hop = self._by_token_and_pool.get((token, pool_id))
            if hop is None:
                raise ValueError("route contains a disconnected or unknown pool")
            token = hop.token_out
            if token in seen_tokens and not (i == len(route_ids) and token == self.start):
                raise ValueError("route repeats a token before returning to its starting token")
            seen_tokens.add(token)
            hops.append(hop)
        if token != self.start or len(hops) < 2 or len(set(route_ids)) != len(hops):
            raise ValueError("expected a closed route through distinct pools")
        return tuple(hops)

    def evaluate(self, route_ids, max_input):
        hops = self.hops(route_ids)
        numerator = denominator = 1
        for hop in hops:
            numerator *= hop.a
            denominator *= hop.b
        if numerator <= denominator:
            return None
        tokens = (self.start,) + tuple(hop.token_out for hop in hops)
        return size_opportunity(tokens, hops, Fraction(numerator, denominator), max_input)


def enumerate_paths(pools, start, max_hops):
    """Enumerate topology independent of price, including currently unprofitable loops."""
    validate_query(start, 1, max_hops)
    graph = _graph(pools)

    def walk(token, visited, path):
        for hop in graph.get(token, ()):
            if hop.pool_id in path:
                continue
            next_path = path + (hop.pool_id,)
            if hop.token_out == start:
                yield next_path
            elif len(next_path) < max_hops and hop.token_out not in visited:
                yield from walk(hop.token_out, visited | {hop.token_out}, next_path)

    yield from walk(start, {start}, ())
