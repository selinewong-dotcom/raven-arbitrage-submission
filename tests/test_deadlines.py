import json
import unittest
from fractions import Fraction
from unittest.mock import patch

from raven import deadlines
from raven.routes import RouteBook
from raven.solver import Pool, solve


POOLS = (
    Pool("a1", "S", "A", 100, 200, 0),
    Pool("a2", "A", "S", 100, 70, 0),
    Pool("b1", "S", "B", 100000, 100000, 0),
    Pool("b2", "B", "S", 100000, 110000, 0),
)


class ManualClock:
    def __init__(self):
        self.now = 0

    def __call__(self):
        return self.now

    def advance_ms(self, ms):
        self.now += ms * deadlines.NS_PER_MS


class DeadlineTests(unittest.TestCase):
    def test_all_orders_match_exhaustive_reference(self):
        pools = POOLS + (Pool("ab", "A", "B", 150, 500, 40),)
        for cap in (23, 500):
            expected = solve(pools, "S", cap, optimized=False)
            for order in deadlines.ORDERS:
                with self.subTest(cap=cap, order=order):
                    run = deadlines.time_search(iter(pools), "S", cap, order=order,
                                                budgets_ms=(0, 10), clock_ns=lambda: 0)
                    self.assertEqual(run["full_winner"]["pool_ids"], list(expected[0].pool_ids))
                    self.assertEqual(run["full_winner"]["amount_in"], expected[0].amount_in)
                    self.assertEqual(run["full_winner"]["amount_out"], expected[0].amount_out)
                    self.assertEqual(run["best_profit"], expected[0].profit)
                    self.assertEqual(run["total_positive_routes"], len(expected))
                    self.assertTrue(all(row["complete"] for row in run["deadlines"]))
                    self.assertEqual(json.loads(json.dumps(run, allow_nan=False)), run)

    def test_no_future_winner_leaks_into_checkpoints_and_ordering_is_charged(self):
        original_cycles = deadlines._cycles
        original_evaluate = RouteBook.evaluate
        reference = solve(POOLS, "S", 500, optimized=False)
        best, smaller = reference
        for order in deadlines.ORDERS:
            with self.subTest(order=order):
                clock = ManualClock()

                def delayed_pool_source():
                    clock.advance_ms(2)
                    yield from reversed(POOLS)

                def delayed_cycles(*args, **kwargs):
                    for candidate in original_cycles(*args, **kwargs):
                        clock.advance_ms(3)
                        yield candidate
                    # The last candidate is reported before DFS is exhausted.
                    clock.advance_ms(2)

                def delayed_verify(book, route, cap):
                    clock.advance_ms(4)
                    return original_evaluate(book, route, cap)

                with patch.object(deadlines, "_cycles", delayed_cycles), \
                        patch.object(RouteBook, "evaluate", delayed_verify):
                    run = deadlines.time_search(
                        delayed_pool_source(), "S", 500, order=order, clock_ns=clock,
                        budgets_ms=(0, 8.999999, 9, 13.999999, 14, 16, 17.999999, 18),
                    )
                checkpoints = {row["budget_ms"]: row for row in run["deadlines"]}
                self.assertEqual(checkpoints[8.999999]["verified_routes"], 0)
                self.assertEqual(checkpoints[8.999999]["best_profit"], 0)
                if order == "traversal":
                    self.assertEqual(run["time_to_first_positive_ms"], 9)
                    self.assertEqual(checkpoints[9]["best_profit"], smaller.profit)
                    self.assertEqual(checkpoints[16]["best_profit"], best.profit)
                    self.assertFalse(checkpoints[16]["complete"])
                else:
                    # Ranking waits for every candidate and generator exhaustion.
                    self.assertEqual(checkpoints[13.999999]["verified_routes"], 0)
                    self.assertEqual(run["time_to_first_positive_ms"], 14)
                    first = best if order == "bound" else smaller
                    self.assertEqual(checkpoints[14]["best_profit"], first.profit)
                    self.assertEqual(checkpoints[17.999999]["verified_routes"], 1)
                self.assertEqual(run["total_ms"], 18)
                self.assertTrue(checkpoints[18]["complete"])
                self.assertEqual(checkpoints[18]["verified_routes"], 2)
                self.assertEqual(checkpoints[18]["best_profit"], best.profit)

    def test_marginal_dust_does_not_produce_a_positive_timestamp(self):
        large = 10 ** 42
        pools = [Pool("f", "S", "T", large, large, 0),
                 Pool("b", "T", "S", large, large + 1, 0)]
        for order in deadlines.ORDERS:
            run = deadlines.time_search(pools, "S", 10, order=order)
            self.assertEqual(run["total_verified_routes"], 1)
            self.assertEqual(run["best_profit"], 0)
            self.assertIsNone(run["time_to_first_positive_ms"])
            self.assertIsNone(run["full_winner"])

    def test_bound_respects_input_cap_and_integer_rounding(self):
        # Enumerate every trade size independently using the Pool API.
        pools = [Pool("ab", "S", "T", 25, 134, 12),
                 Pool("ba", "T", "S", 75, 50, 31)]
        hops = RouteBook(pools, "S").hops(("ab", "ba"))
        for cap in (1, 2, 3, 8, 9, 12, 23, 49):
            actual = max(pools[1].quote("T", pools[0].quote("S", x)) - x
                         for x in range(cap + 1))
            integer_grid_bound = deadlines._profit_bound(hops, cap)
            self.assertGreaterEqual(integer_grid_bound, actual)
            # Exhaustively maximise the unrounded composition on the integer grid.
            continuous = []
            for x in range(cap + 1):
                price = x
                for hop in hops:
                    price = Fraction(hop.a * price, hop.b + hop.c * price)
                continuous.append(int(price) - x)
            self.assertEqual(integer_grid_bound, max(continuous))

    def test_tied_winners_use_pool_ids_for_all_orders_and_input_permutations(self):
        pools = [Pool("c", "S", "C", 100, 200, 0), Pool("d", "C", "S", 100, 80, 0),
                 Pool("a", "S", "A", 100, 200, 0), Pool("b", "A", "S", 100, 80, 0)]
        for sequence in (pools, list(reversed(pools))):
            for order in deadlines.ORDERS:
                run = deadlines.time_search(sequence, "S", 100, order=order)
                self.assertEqual(run["full_winner"]["pool_ids"], ["a", "b"])

    def test_invalid_parameters(self):
        for extra in ({"order": "best"}, {"budgets_ms": ()}, {"budgets_ms": (True,)},
                      {"budgets_ms": (-1,)}, {"budgets_ms": (float("nan"),)},
                      {"budgets_ms": (float("inf"),)}, {"max_hops": 5}):
            with self.subTest(extra=extra), self.assertRaises(ValueError):
                deadlines.time_search(POOLS, "S", 80, **extra)
        with self.assertRaises(ValueError):
            deadlines.time_search(POOLS, "S", 0)
