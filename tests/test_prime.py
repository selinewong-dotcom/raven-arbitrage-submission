import random
import unittest
from fractions import Fraction
from itertools import combinations

from raven.prime import Curve, prime_candidates, prime_paths
from raven.solver import BPS, Pool, solve


def reference_cycles(pools, start, max_hops, positive_only=True):
    """Direct enumeration on original pools with exact rational spot prices."""
    candidates = {}

    def visit(token, seen, ids, rate):
        for pool in pools:
            if pool.pool_id in ids or token not in (pool.token0, pool.token1):
                continue
            if pool.token0 == token:
                end, balance_in, balance_out = pool.token1, pool.reserve0, pool.reserve1
            else:
                end, balance_in, balance_out = pool.token0, pool.reserve1, pool.reserve0
            rate_after = rate * Fraction((BPS - pool.fee_bps) * balance_out,
                                         BPS * balance_in)
            trail = ids + (pool.pool_id,)
            if end == start:
                if not positive_only or rate_after > 1:
                    candidates[trail] = seen
            elif end not in seen and len(trail) < max_hops:
                visit(end, seen + (end,), trail, rate_after)

    visit(start, (start,), (), Fraction(1))
    return candidates


class ShortcutTests(unittest.TestCase):
    def test_polygon_returning_to_single_core_token(self):
        pools = [Pool("AB", "A", "B", 1000, 1000),
                 Pool("BC", "B", "C", 1000, 1000),
                 Pool("CD", "C", "D", 1000, 1000),
                 Pool("DA", "D", "A", 1000, 1500)]
        for core_size in (1, 2, 3, 4, 20):
            with self.subTest(core_size=core_size):
                self.assertEqual(list(prime_candidates(pools, "A", 4, core_size)),
                                 [("AB", "BC", "CD", "DA")])
                self.assertEqual(list(prime_candidates(pools, "A", 3, core_size)), [])
                self.assertCountEqual(prime_paths(pools, "A", 4, core_size),
                                      [("AB", "BC", "CD", "DA"), ("DA", "CD", "BC", "AB")])

    def test_parallel_pools_and_overlapping_shortcuts(self):
        # S and H are hubs. S-X-H and H-X-S can have four distinct pool IDs,
        # but combining them would visit X twice. S-X-H-Y-S is permissible.
        pools = [Pool("sx", "S", "X", 100, 300), Pool("xs", "X", "S", 100, 500),
                 Pool("xh", "X", "H", 100, 200), Pool("hx", "H", "X", 100, 500),
                 Pool("hy", "H", "Y", 100, 100), Pool("ys", "Y", "S", 100, 120),
                 Pool("hz", "H", "Z", 100, 100), Pool("hQ", "H", "Q", 100, 100)]
        expected = reference_cycles(pools, "S", 4)
        routes = list(prime_candidates(pools, "S", 4, core_size=2))
        self.assertCountEqual(routes, expected.keys())
        self.assertIn(("sx", "xs"), routes)
        self.assertIn(("sx", "xh", "hy", "ys"), routes)
        self.assertNotIn(("sx", "xh", "hx", "xs"), routes)
        self.assertFalse(any(len(route) != len(set(route)) for route in routes))
        self.assertEqual(routes, list(prime_candidates(reversed(pools), "S", 4, 2)))

    def test_shortcut_curve_is_nonlinear_upper_relaxation_of_integer_route(self):
        first = Curve(330, 170, 3)
        second = Curve(1700, 497, 9)
        shortcut = first.then(second)
        for size in (1, 10, 100, 10000):
            after_one = Fraction(first.a * size, first.b + first.c * size)
            continuous = second.a * after_one / (second.b + second.c * after_one)
            first_floor = int(after_one)
            integer_output = second.a * first_floor // (second.b + second.c * first_floor)
            self.assertEqual(continuous, Fraction(shortcut.a * size, shortcut.b + shortcut.c * size))
            self.assertLessEqual(integer_output, continuous)

    def test_reference_and_integer_profit_match_over_random_graphs(self):
        rng = random.Random(260308337)
        tokens = ["S", "A", "B", "C", "D", "E"]
        pairs = list(combinations(tokens, 2))
        for _ in range(12):
            sample = rng.sample(pairs, 8)
            sample += rng.sample(sample, 2)
            pools = [Pool(str(i), a, b, rng.randrange(20, 200), rng.randrange(20, 200),
                          rng.choice([0, 30, 200])) for i, (a, b) in enumerate(sample)]
            by_id = {pool.pool_id: pool for pool in pools}
            for hops in (2, 3, 4):
                expected = reference_cycles(pools, "S", hops)
                core_size = rng.randint(1, 8)
                candidates = list(prime_candidates(pools, "S", hops, core_size))
                self.assertCountEqual(candidates, expected.keys())
                all_paths = reference_cycles(pools, "S", hops, positive_only=False)
                self.assertCountEqual(prime_paths(pools, "S", hops, core_size), all_paths.keys())
                profits = {}
                for ids in candidates:
                    best = 0
                    for size in range(1, 33):
                        amount = size
                        for token, pool_id in zip(expected[ids], ids):
                            amount = by_id[pool_id].quote(token, amount)
                        best = max(best, amount - size)
                    if best > 0:
                        profits[ids] = best
                self.assertEqual(profits, {trade.pool_ids: trade.profit for trade in
                                            solve(pools, "S", 32, hops, optimized=False)})

    def test_structural_routes_survive_reserve_replacements(self):
        original = [Pool("p", "S", "T", 500, 500), Pool("q", "S", "T", 500, 500)]
        changed = [Pool("p", "S", "T", 300, 900), original[1]]
        self.assertEqual(list(prime_paths(original, "S", 2)), list(prime_paths(changed, "S", 2)))
        self.assertEqual(list(prime_candidates(original, "S", 2)), [])
        self.assertEqual(list(prime_candidates(changed, "S", 2)), [("p", "q")])

    def test_empty_graph_and_invalid_input(self):
        pool = Pool("edge", "S", "T", 100, 100)
        self.assertEqual(list(prime_candidates([pool], "S", 4)), [])
        self.assertEqual(list(prime_candidates([pool], "absent", 4)), [])
        for args in [([pool, pool], "S", 2, 2), ([pool], "S", 2, 0),
                     ([pool], "S", 5, 2), ([pool], "", 2, 2)]:
            with self.subTest(args=args), self.assertRaises(ValueError):
                list(prime_candidates(*args))
