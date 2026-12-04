import random
import unittest
from dataclasses import replace

from raven.path_index import CycleIndex
from raven.solver import Pool, compare_rankings


def pair(token, depth):
    return [
        Pool(token + "1", "S", token, depth, 2 * depth),
        Pool(token + "2", token, "S", depth, depth),
    ]


class ProfitBucketTests(unittest.TestCase):
    def check(self, index, pools, cap, k, hops=3):
        expected = compare_rankings(pools, "S", cap, hops, False).opportunities[:k]
        self.assertEqual(index.top(cap, k), expected)
        stats = index.last_top_stats
        self.assertEqual(stats["visited_routes"], stats["cache_hits"] + stats["sized_routes"])
        self.assertEqual(stats["indexed_routes"], stats["visited_routes"] + stats["skipped_routes"])
        return stats

    def test_lazy_reserve_activation_and_window_adapts_in_both_directions(self):
        pools = [p for symbol, depth in zip("ABCDE", (100, 400, 1600, 6400, 25600))
                 for p in pair(symbol, depth)]
        index = CycleIndex(pools, "S")
        first = self.check(index, pools, 20000, 1)
        self.assertEqual(first["bounds_computed"], 10)
        self.assertEqual(first["sized_routes"], 1)
        self.assertEqual(first["reserve_buckets_visited"], 0)
        broad = self.check(index, pools, 20000, 10)
        self.assertEqual(broad["bound_refresh"], "reuse")
        self.assertEqual(broad["bounds_computed"], 0)
        self.assertGreater(broad["reserve_buckets_visited"], 0)
        self.assertGreater(broad["next_active_window"], broad["active_window"])
        narrow = self.check(index, pools, 20000, 1)
        self.assertEqual(narrow["sized_routes"], 0)
        self.assertEqual(narrow["active_window"], broad["next_active_window"])
        self.assertLess(narrow["next_active_window"], narrow["active_window"])

    def test_top_k_equal_profits_empty_and_invalid_limits(self):
        pools = pair("Z", 1000) + pair("A", 1000)
        index = CycleIndex(pools, "S")
        self.assertEqual(self.check(index, pools, 400, 0)["bounds_computed"], 0)
        self.check(index, pools, 400, 1)
        self.assertEqual(index.top(400, 1)[0].pool_ids, ("A1", "A2"))
        self.check(index, pools, 400, 2)
        self.check(index, pools, 1, 4)
        index.update([])
        self.assertEqual(self.check(index, [], 100, 1)["candidate_routes"], 0)
        for k in (-1, True, 1.5):
            with self.assertRaises(ValueError):
                index.top(100, k)
        with self.assertRaises(ValueError):
            index.top(0, 0)

    def test_reprice_only_affected_routes_and_share_exact_size_cache(self):
        pools = pair("A", 1000) + pair("B", 2000) + pair("C", 3000)
        index = CycleIndex(pools, "S")
        index.top(2000, 30)
        changed = [replace(p, reserve1=p.reserve0) if p.pool_id == "C1" else p for p in pools]
        self.assertEqual(index.update(changed)["dirty_routes"], 2)
        repaired = self.check(index, changed, 2000, 30)
        self.assertEqual(repaired["bound_refresh"], "partial")
        self.assertEqual(repaired["bounds_computed"], 2)
        self.assertEqual(repaired["sized_routes"], 0)
        self.assertEqual(len(index.query(2000).opportunities), 2)
        self.assertEqual(index.last_query_stats["evaluated_routes"], 4)
        self.assertEqual(index.last_query_stats["sized_routes"], 0)
        self.assertEqual(self.check(index, changed, 2000, 30)["bounds_computed"], 0)
        # A new cap at the same order of magnitude needs independent bounds.
        self.assertEqual(self.check(index, changed, 2001, 30)["bounds_computed"], 6)
        augmented = changed + pair("D", 4000)
        index.update(augmented)
        self.assertEqual(self.check(index, augmented, 2000, 30)["bounds_computed"], 8)

    def test_random_cycles_match_full_scans_after_updates(self):
        rng = random.Random(2837)
        pools = [Pool(str(i), a, b, rng.randrange(35, 900), rng.randrange(35, 900))
                 for i, (a, b) in enumerate(("SA", "SB", "SC", "SD", "AB", "AC", "BD", "CD", "SA"))]
        index = CycleIndex(pools, "S", 4, core_size=2)
        for _ in range(6):
            for cap, k in ((3, 1), (91, 1), (91, 4), (280, 9)):
                self.check(index, pools, cap, k, 4)
            j = rng.randrange(len(pools))
            pools[j] = replace(pools[j], reserve0=rng.randrange(35, 900))
            index.update(pools)
