import itertools
import random
import unittest
from fractions import Fraction

from raven.rich import rich_candidates
from raven.solver import Pool, compare_rankings


def colorful_oracle(pools, start, cap, colors):
    """Enumerate every simple colourful route on a tiny graph; no DP merging."""
    edges = {}
    for p in pools:
        keep = Fraction(10000 - p.fee_bps, 10000)
        edges.setdefault(p.token0, []).append((p.token1, p.pool_id, keep * Fraction(p.reserve1, p.reserve0)))
        edges.setdefault(p.token1, []).append((p.token0, p.pool_id, keep * Fraction(p.reserve0, p.reserve1)))
    rates = {}

    def walk(token, ids, used_colors, rate):
        for dest, pool_id, factor in edges.get(token, ()):
            if pool_id in ids:
                continue
            route, product = ids + (pool_id,), rate * factor
            if dest == start:
                if product > 1:
                    rates[route] = product
            elif len(route) < cap and colors[dest] not in used_colors:
                walk(dest, route, used_colors | {colors[dest]}, product)

    walk(start, (), set(), Fraction(1))
    return rates


class RichTests(unittest.TestCase):
    def test_coloring_collision_and_recovery(self):
        pools = [Pool("ab", "A", "B", 10, 20), Pool("bc", "B", "C", 10, 10),
                 Pool("ca", "C", "A", 10, 10)]
        self.assertEqual(rich_candidates(pools, "A", 3, rounds=1, seed=0), ())
        expected = (("ab", "bc", "ca"),)
        self.assertEqual(rich_candidates(pools, "A", 3, rounds=1, seed=4), expected)
        self.assertEqual(rich_candidates(pools, "A", 3, rounds=16, seed=0), expected)
        self.assertEqual(rich_candidates(pools, "A", 2), ())

    def test_best_colorful_cycle_matches_exhaustive_multigraph_search(self):
        tokens = "SABCD"
        for trial in range(4):
            rng = random.Random(trial)
            pools = [Pool(f"{u}{v}", u, v, rng.randint(40, 400), rng.randint(40, 400))
                     for u, v in itertools.combinations(tokens, 2)]
            pools.append(Pool("parallel", "B", "A", 90, 100))
            rng.shuffle(pools)
            for seed in range(8):
                for cap in (2, 3, 4):
                    palette = random.Random(seed)
                    colors = {v: palette.randrange(cap - 1) for v in sorted(tokens[1:])}
                    oracle = colorful_oracle(pools, "S", cap, colors)
                    reported = rich_candidates(pools, "S", cap, 1, seed)
                    with self.subTest(trial=trial, seed=seed, cap=cap):
                        self.assertTrue(set(reported) <= set(oracle))
                        if oracle:
                            winner = min(oracle, key=lambda route: (-oracle[route], route))
                            self.assertIn(winner, reported)
                        else:
                            self.assertEqual(reported, ())
                        self.assertEqual(reported, rich_candidates(reversed(pools), "S", cap, 1, seed))

    def test_rounds_preserve_earlier_candidates(self):
        pools = [Pool(f"{u}{v}", u, v, 100, 170) for u, v in itertools.combinations("SABC", 2)]
        short = rich_candidates(pools, "S", 4, 3, 2026)
        long = rich_candidates(pools, "S", 4, 30, 2026)
        self.assertTrue(set(short).issubset(long))
        self.assertEqual(tuple(sorted(set(long))), long)
        self.assertTrue(any(len(route) == 4 for route in long))

    def test_parallel_pool_tie_and_arbitrary_precision(self):
        big = 10 ** 50
        pools = [Pool("a", "S", "A", big, big + 1, 0),
                 Pool("b", "S", "A", big, big + 1, 0),
                 Pool("c", "S", "A", big, big, 0)]
        # The exact fee-adjusted rate is only 1 + 10^-50. Equal outward
        # rates select the lexicographically first entry; pool reuse is forbidden.
        self.assertEqual(rich_candidates(pools, "S", 2), (("a", "c"),))
        self.assertEqual(rich_candidates(pools[:2], "S", 2), ())
        self.assertEqual(rich_candidates(pools[:1], "S", 4), ())

    def test_best_sized_route_can_be_missing_despite_parallel_pool_coverage(self):
        pools = [Pool("shallow", "S", "A", 50, 70, 0),
                 Pool("deep", "S", "A", 200000, 240000, 0),
                 Pool("return", "A", "S", 200000, 200000, 0)]
        best = compare_rankings(pools, "S", 10000, 2).sized_winner.pool_ids
        self.assertEqual(best, ("deep", "return"))
        self.assertNotIn(best, rich_candidates(pools, "S", 2))

    def test_input_validation_anchor_and_disconnected_graph(self):
        p = Pool("p", "A", "B", 10, 20)
        self.assertEqual(rich_candidates([p], "S", 4), ())
        with self.assertRaises(ValueError):
            rich_candidates([p, p], "S", 3)
        for args in [("", 4, 1, 1), ("S", 5, 1, 1), ("S", 4, 0, 1), ("S", 4, 1, True)]:
            with self.subTest(args=args), self.assertRaises(ValueError):
                rich_candidates([p], *args)
