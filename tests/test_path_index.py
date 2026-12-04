import random
import unittest
from dataclasses import replace

from raven.path_index import CycleIndex
from raven.solver import Pool, compare_rankings


def triangle(prefix, a, b):
    return [
        Pool(prefix + "0", "S", a, 1000, 1000),
        Pool(prefix + "1", a, b, 1000, 1300),
        Pool(prefix + "2", b, "S", 1000, 1000),
    ]


class CycleIndexTests(unittest.TestCase):
    def setUp(self):
        self.pools = triangle("a", "A", "B") + triangle("c", "C", "D")
        self.index = CycleIndex(self.pools, "S")

    def check(self, index, pools, cap, hops=3):
        self.assertEqual(index.query(cap), compare_rankings(pools, "S", cap, hops, False))
        stats = index.last_query_stats
        self.assertEqual(stats["candidate_routes"], stats["cache_hits"] + stats["sized_routes"])
        return stats

    def test_repeat_query_and_sparse_change(self):
        first = self.index.query(200)
        self.assertEqual(self.index.last_query_stats["sized_routes"], 4)
        self.assertEqual(len(first.opportunities), 2)
        first.opportunities.clear()
        self.assertEqual(self.check(self.index, self.pools, 200)["sized_routes"], 0)

        # This flips which orientation of the first triangle can be profitable.
        new = [replace(p, reserve1=700) if p.pool_id == "a1" else p for p in self.pools]
        stats = self.index.update(reversed(new))
        self.assertEqual((stats["mode"], stats["dirty_routes"]), ("selective", 2))
        self.assertEqual(self.check(self.index, new, 200)["sized_routes"], 2)
        self.assertEqual(self.index.update(new)["mode"], "unchanged")
        self.assertEqual(self.check(self.index, new, 200)["sized_routes"], 0)

    def test_size_bands_require_exact_caps_and_bound_memory(self):
        for cap, expected_hits in ((32, 0), (33, 0), (32, 4), (34, 0), (33, 0)):
            self.assertEqual(self.check(self.index, self.pools, cap)["cache_hits"], expected_hits)
        for cap in (65, 129, 257, 513, 1025):
            stats = self.check(self.index, self.pools, cap)
            self.assertLessEqual(stats["size_bands"], 4)
            self.assertLessEqual(stats["cached_caps"], 8)
        self.assertEqual(self.check(self.index, self.pools, 32)["sized_routes"], 4)

    def test_pending_updates_across_caps_and_dense_reset(self):
        self.check(self.index, self.pools, 100)
        self.check(self.index, self.pools, 101)
        first = [replace(p, fee_bps=77) if p.pool_id == "a0" else p for p in self.pools]
        self.index.update(first)
        self.assertEqual(self.check(self.index, first, 101)["cache_hits"], 2)
        both = [replace(p, reserve0=1234) if p.pool_id == "c2" else p for p in first]
        self.index.update(both)
        self.assertEqual(self.check(self.index, both, 100)["sized_routes"], 4)
        self.assertEqual(self.check(self.index, both, 101)["sized_routes"], 2)
        dense = [replace(p, fee_bps=70) for p in both]
        self.assertEqual(self.index.update(dense)["mode"], "full_invalidation")
        self.assertEqual(self.check(self.index, dense, 100)["sized_routes"], 4)

    def test_topology_mixed_updates_and_dormant_paths(self):
        self.index.query(100)
        offline = Pool("offline", "X", "Y", 1000, 1500)
        with_extra = self.pools + [offline]
        self.assertTrue(self.index.update(with_extra)["topology_rebuilt"])
        self.check(self.index, with_extra, 100)
        disconnected_change = self.pools + [replace(offline, reserve0=809)]
        self.assertEqual(self.index.update(disconnected_change)["dirty_routes"], 0)
        self.assertEqual(self.check(self.index, disconnected_change, 100)["sized_routes"], 0)
        reassigned = self.pools[:-1] + [replace(self.pools[-1], token0="Y")]
        self.assertTrue(self.index.update(reassigned)["topology_rebuilt"])
        self.check(self.index, reassigned, 100)
        self.assertTrue(self.index.update([])["topology_rebuilt"])
        self.assertEqual(self.check(self.index, [], 100)["candidate_routes"], 0)

    def test_bad_update_preserves_cached_state(self):
        self.check(self.index, self.pools, 50)
        for bad in (self.pools + [self.pools[0]], [None]):
            with self.assertRaises(ValueError):
                self.index.update(bad)
        for cap in (0, -1, 1.5, True):
            with self.assertRaises(ValueError):
                self.index.query(cap)
        self.assertEqual(self.check(self.index, self.pools, 50)["cache_hits"], 4)

    def test_partial_queries_share_full_cache_and_process_pending_changes(self):
        # The two mirrored cycles in each triangle include a cached marginal reject.
        part = [route for route in self.index.paths if "a0" in route]
        first = self.index.query_candidates(300, part + part)
        self.assertEqual(first, compare_rankings(self.pools[:3], "S", 300))
        self.assertEqual(self.index.last_query_stats["sized_routes"], 2)
        self.assertEqual(self.index.last_query_stats["candidate_routes"], 2)
        self.assertEqual(self.check(self.index, self.pools, 300)["cache_hits"], 2)
        self.index.query_candidates(300, part)
        self.assertEqual(self.index.last_query_stats["cache_hits"], 2)
        new = [replace(p, reserve0=2010) if p.pool_id == "a1" else p for p in self.pools]
        self.index.update(new)
        self.index.query_candidates(300, part[:1])
        self.assertEqual(self.index.last_query_stats["sized_routes"], 1)
        self.assertEqual(self.check(self.index, new, 300)["sized_routes"], 1)
        self.assertEqual(self.index.query_candidates(300, []), compare_rankings([], "S", 300))
        with self.assertRaisesRegex(ValueError, "unknown route"):
            self.index.query_candidates(1001, part + [("nine", "ten")])
        self.assertEqual(self.index.last_query_stats["cached_caps"], 1)

    def test_prime_structural_catalog_retains_dormant_routes(self):
        index = CycleIndex(self.pools, "S", core_size=2)
        self.assertEqual(set(index.paths), set(self.index.paths))
        new = [replace(p, reserve0=9000) if p.pool_id == "a0" else p for p in self.pools]
        index.query_candidates(300, index.paths[:1])
        index.update(new)
        self.check(index, new, 300)
        for size in (0, -1, True):
            with self.assertRaises(ValueError):
                CycleIndex([], "S", core_size=size)

    def test_random_snapshots_parallel_pools_and_four_hops(self):
        rng = random.Random(2007)
        pools = [Pool(str(i), a, b, rng.randrange(50, 1000), rng.randrange(50, 1000))
                 for i, (a, b) in enumerate(("SA", "AB", "BC", "CS", "SB", "SA", "SD", "DC"))]
        index = CycleIndex(pools, "S", max_hops=4)
        for _ in range(8):
            for cap in (1, 63, 249):
                self.check(index, pools, cap, 4)
            j = rng.randrange(len(pools))
            pools[j] = replace(pools[j], reserve1=rng.randrange(50, 1000))
            index.update(pools)
