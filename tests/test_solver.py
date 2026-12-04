import random
import unittest
from fractions import Fraction

from raven.solver import Pool, compare_rankings, solve


def replay(pools, ids, tokens, size):
    by_id = {p.pool_id: p for p in pools}
    amount = size
    for pool_id, token in zip(ids, tokens):
        amount = by_id[pool_id].quote(token, amount)
    return amount


class SwapTests(unittest.TestCase):
    def test_external_uniswap_v2_example(self):
        # Source: https://pypi.org/project/degenbot/0.6.0a2/
        pool = Pool("p", "WBTC", "WETH", 6390612659, 2534027291379197003140)
        self.assertEqual(pool.quote("WETH", 69600394635598), 175)

    def test_quote_rounding_fee_and_reversed_orientation(self):
        pool = Pool("p", "ETH", "USD", 1000, 2000)
        self.assertEqual(pool.quote("ETH", 100), 181)
        self.assertEqual(pool.quote("USD", 200), 90)
        self.assertEqual(pool.quote("ETH", 0), 0)
        self.assertEqual(pool.quote("USD", 1), 0)
        with self.assertRaises(ValueError):
            pool.quote("BTC", 1)
        with self.assertRaises(ValueError):
            pool.quote("ETH", 0.5)

    def test_validation(self):
        for args in [
            ("p", "A", "A", 1, 1), ("p", "A", "B", 0, 2), ("p", "A", "B", 1, -1),
            ("p", "A", "B", 1, 2, 10000), ("p", "A", "B", 1, 2, -1),
            ("", "A", "B", 1, 2), ("p", "A", "B", 1.5, 2),
        ]:
            with self.subTest(args=args), self.assertRaises(ValueError):
                Pool(*args)

    def test_fee_overwhelms_raw_spread(self):
        pools = [Pool("a", "S", "T", 100000, 100000), Pool("b", "S", "T", 100000, 100500)]
        self.assertEqual(solve(pools, "S", 10_000), [])


class GraphTests(unittest.TestCase):
    def test_two_parallel_pools_and_marginal_rate_vs_best_size(self):
        pools = [
            Pool("a1", "S", "A", 100, 200, 0), Pool("a2", "A", "S", 100, 70, 0),
            Pool("b1", "S", "B", 100000, 100000, 0), Pool("b2", "B", "S", 100000, 110000, 0)
        ]
        c = compare_rankings(pools, "S", 500)
        self.assertEqual(c.marginal_winner.pool_ids, ("a1", "a2"))
        self.assertEqual(c.sized_winner.pool_ids, ("b1", "b2"))
        self.assertGreater(c.sized_winner.profit, c.marginal_winner.profit)
        self.assertEqual(c.sized_winner.profit, c.max_profit_upper_bound)
        self.assertEqual(compare_rankings(reversed(pools), "S", 500), c)
        for opp in c.opportunities:
            self.assertEqual(replay(pools, opp.pool_ids, opp.tokens, opp.amount_in), opp.amount_out)

    def test_requires_four_hops_and_detects_no_single_pool_round_trip(self):
        pools = [Pool("ab", "A", "B", 10000, 10000, 0),
                 Pool("bc", "B", "C", 10000, 10000, 0),
                 Pool("cd", "C", "D", 10000, 10000, 0),
                 Pool("da", "D", "A", 10000, 20000, 0)]
        self.assertEqual(solve(pools, "A", 100), [])
        opportunities = solve(pools, "A", 100, max_hops=4)
        self.assertEqual([op.tokens for op in opportunities], [("A", "B", "C", "D", "A")])
        self.assertEqual(solve(pools[:1], "A", 1), [])
        self.assertEqual(solve(pools, "X", 100), [])

    def test_sub_float_precision_marginal_rate_and_dust(self):
        r = 10 ** 50
        pools = [Pool("f", "S", "T", r, r, 0), Pool("b", "T", "S", r, r + 1, 0)]
        result = compare_rankings(pools, "S", 1000)
        self.assertEqual(result.marginal_winner.marginal_rate, Fraction(r + 1, r))
        self.assertIsNone(result.sized_winner)
        self.assertEqual(result.max_profit_upper_bound, 0)

    def test_branch_pruning_matches_exhaustive_dfs(self):
        rng = random.Random(20261201)
        pairs = ["SB", "SC", "SD", "BC", "CD", "BD", "SB"]
        for _ in range(12):
            pools = [Pool(str(i), a, b, rng.randrange(20, 200), rng.randrange(20, 200), 30)
                     for i, (a, b) in enumerate(pairs)]
            for hops in (2, 3, 4):
                self.assertEqual(compare_rankings(pools, "S", 77, hops, optimized=False),
                                 compare_rankings(pools, "S", 77, hops, optimized=True))

    def test_invalid_limits_and_duplicate_ids(self):
        pool = Pool("p", "A", "B", 1, 1)
        with self.assertRaises(ValueError):
            solve([pool, pool], "A", 1)
        for start, cap, hops in [("", 10, 2), ("A", 0, 2), ("A", 1.1, 2), ("A", 1, 5)]:
            with self.subTest(case=(start, cap, hops)), self.assertRaises(ValueError):
                solve([pool], start, cap, hops)


class SizingTests(unittest.TestCase):
    def test_integer_bounds_against_exhaustive_trade_sizes(self):
        rng = random.Random(3916)
        for cap in (1, 32, 65, 450, 2000):
            for _ in range(10):
                pools = [Pool("ab", "A", "B", rng.randrange(20, 3000), rng.randrange(20, 3000)),
                         Pool("bc", "B", "C", rng.randrange(20, 3000), rng.randrange(20, 3000)),
                         Pool("ca", "C", "A", rng.randrange(20, 3000), rng.randrange(20, 3000))]
                result = compare_rankings(pools, "A", cap)
                brute = max([0] + [
                    replay(pools, ids, tokens, size) - size
                    for ids, tokens in [(("ab", "bc", "ca"), "ABCA"), (("ca", "bc", "ab"), "ACBA")]
                    for size in range(1, cap + 1)
                ])
                achieved = result.sized_winner.profit if result.sized_winner else 0
                self.assertLessEqual(achieved, brute)
                self.assertGreaterEqual(result.max_profit_upper_bound, brute)
                if cap <= 64:
                    self.assertEqual(achieved, brute)
                    self.assertEqual(achieved, result.max_profit_upper_bound)

    def test_coarse_intermediate_units_with_independent_step_oracle(self):
        pools = [Pool("f", "S", "T", 798082111, 518), Pool("b", "T", "S", 278, 51856670)]
        cap = 424969390
        result = compare_rankings(pools, "S", cap)
        winner = result.sized_winner
        self.assertEqual(winner.pool_ids, ("b", "f"))
        # Despite the large cap there are fewer than 278 possible amounts of T.
        # Binary-search the earliest input for each amount as an independent oracle.
        best = 0
        for target in range(1, pools[1].reserve0):
            lo, hi = 1, cap
            while lo < hi:
                mid = (lo + hi) // 2
                if pools[1].quote("S", mid) >= target:
                    hi = mid
                else:
                    lo = mid + 1
            if pools[1].quote("S", lo) >= target:
                best = max(best, replay(pools, winner.pool_ids, winner.tokens, lo) - lo)
        self.assertLessEqual(winner.profit, best)
        self.assertLessEqual(best, result.max_profit_upper_bound)
