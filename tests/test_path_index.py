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
        self.assertEqual(stats["candidate_routes"], stats["cache_hits"] + stats["evaluated_routes"])
        self.assertLessEqual(stats["sized_routes"], stats["evaluated_routes"])
        return stats

    def test_repeat_query_and_sparse_change(self):
        first = self.index.query(200)
        self.assertEqual(self.index.last_query_stats["evaluated_routes"], 4)
        self.assertEqual(self.index.last_query_stats["sized_routes"], 2)
        self.assertEqual(len(first.opportunities), 2)
        first.opportunities.clear()
        self.assertEqual(self.check(self.index, self.pools, 200)["evaluated_routes"], 0)

        # This flips which orientation of the first triangle can be profitable.
        new = [replace(p, reserve1=700) if p.pool_id == "a1" else p for p in self.pools]
        stats = self.index.update(reversed(new))
        self.assertEqual((stats["mode"], stats["dirty_routes"]), ("selective", 2))
        self.assertEqual(self.check(self.index, new, 200)["evaluated_routes"], 2)
        self.assertEqual(self.index.update(new)["mode"], "unchanged")
        self.assertEqual(self.check(self.index, new, 200)["evaluated_routes"], 0)

    def test_sizing_counter_includes_trades_that_round_to_zero_profit(self):
        report = self.index.query_candidates(1, self.index.paths)
        self.assertEqual(report.opportunities, [])
        self.assertEqual(self.index.last_query_stats["evaluated_routes"], 4)
        self.assertEqual(self.index.last_query_stats["sized_routes"], 2)
        stats = self.check(self.index, self.pools, 1)
        self.assertEqual((stats["cache_hits"], stats["sized_routes"]), (4, 0))

    def test_forced_and_automatic_policies_across_two_input_caps(self):
        market = self.pools + triangle("e", "E", "F")
        overrides = (("auto", "selective", 4, "selective", 2),
                     ("retain", "selective", 4, "selective", 2),
                     ("drop", "full_invalidation", 0, "full_invalidation", 0))
        for policy, first_mode, first_hits, second_mode, second_hits in overrides:
            with self.subTest(policy=policy):
                index = CycleIndex(market, "S")
                index.query(200)
                index.query(201)
                first = [replace(p, reserve1=700) if p.pool_id == "a1" else p for p in market]
                change = index.update(first, cache_policy=policy)
                self.assertEqual((change["mode"], change["dirty_routes"]), (first_mode, 2))
                self.assertEqual(self.check(index, first, 200)["cache_hits"], first_hits)
                second = [replace(p, reserve1=700) if p.pool_id in ("c1", "e1") else p
                          for p in first]
                change = index.update(second, cache_policy=policy)
                self.assertEqual((change["mode"], change["dirty_routes"]), (second_mode, 4))
                self.assertEqual(self.check(index, second, 200)["cache_hits"], second_hits)
                # The second cap saw all six routes affected across both updates.
                self.assertEqual(self.check(index, second, 201)["cache_hits"], 0)

    def test_forced_policies_rebuild_on_topology_change_and_ignore_off_route_changes(self):
        for policy in ("retain", "drop"):
            with self.subTest(policy=policy):
                index = CycleIndex(self.pools, "S")
                index.query(200)
                extra = Pool("extra", "X", "Y", 10, 20)
                market = self.pools + [extra]
                self.assertTrue(index.update(market, cache_policy=policy)["topology_rebuilt"])
                self.assertEqual(self.check(index, market, 200)["cache_hits"], 0)
                self.assertEqual(index.update(market, cache_policy=policy)["mode"], "unchanged")
                market = self.pools + [replace(extra, reserve1=19)]
                self.assertEqual(index.update(market, cache_policy=policy)["dirty_routes"], 0)
                self.assertEqual(self.check(index, market, 200)["cache_hits"], 4)

    def test_broad_change_keeps_unaffected_quotes_when_a_complete_ranking_is_warm(self):
        pools = [pool for i in range(4) for pool in triangle(str(i), f"A{i}", f"B{i}")]
        changed_ids = {pools[i].pool_id for i in (0, 3, 6)}
        updated = [replace(pool, fee_bps=75) if pool.pool_id in changed_ids else pool for pool in pools]
        full = CycleIndex(pools, "S")
        full.query(200)
        change = full.update(updated)
        self.assertEqual((change["mode"], change["dirty_routes"], change["candidate_routes"]),
                         ("selective", 6, 8))
        self.assertEqual(self.check(full, updated, 200)["cache_hits"], 2)

        partial = CycleIndex(pools, "S")
        partial.top(200)
        self.assertEqual(partial.update(updated)["mode"], "full_invalidation")
        self.assertEqual(self.check(partial, updated, 200)["cache_hits"], 0)

    def test_size_bands_require_exact_caps_and_bound_memory(self):
        for cap, expected_hits in ((32, 0), (33, 0), (32, 4), (34, 0), (33, 0)):
            self.assertEqual(self.check(self.index, self.pools, cap)["cache_hits"], expected_hits)
        for cap in (65, 129, 257, 513, 1025):
            stats = self.check(self.index, self.pools, cap)
            self.assertLessEqual(stats["size_bands"], 4)
            self.assertLessEqual(stats["cached_caps"], 8)
        self.assertEqual(self.check(self.index, self.pools, 32)["evaluated_routes"], 4)

    def test_off_route_updates_skip_graph_work_until_a_quote_needs_it(self):
        idle = Pool("idle", "S", "X", 1000, 1000, 0)
        for change_on_route_first in (False, True):
            with self.subTest(change_on_route_first=change_on_route_first):
                index = CycleIndex(self.pools + [idle], "S")
                for cap in (100, 200):
                    index.query(cap)
                book = index._book
                market = self.pools + [replace(idle, reserve1=9000)]
                self.assertEqual(index.update(market)["dirty_routes"], 0)
                self.assertIs(index._book, book)
                self.assertEqual(index.update(market)["changed_pools"], 0)
                for cap in (100, 200):
                    self.assertEqual(self.check(index, market, cap)["cache_hits"], 4)
                if change_on_route_first:
                    market = [replace(p, reserve1=700) if p.pool_id == "a1" else p for p in market]
                    self.assertEqual(index.update(market)["dirty_routes"], 2)
                    self.assertIsNot(index._book, book)
                    self.check(index, market, 200)
                market.append(Pool("closing", "X", "S", 1000, 1000, 0))
                self.assertTrue(index.update(market)["topology_rebuilt"])
                self.check(index, market, 200)
                self.assertIn("idle", index.query(200).sized_winner.pool_ids)

    def test_pending_updates_across_caps_and_dense_reset(self):
        self.check(self.index, self.pools, 100)
        self.check(self.index, self.pools, 101)
        first = [replace(p, fee_bps=77) if p.pool_id == "a0" else p for p in self.pools]
        self.index.update(first)
        self.assertEqual(self.check(self.index, first, 101)["cache_hits"], 2)
        both = [replace(p, reserve0=1234) if p.pool_id == "c2" else p for p in first]
        self.index.update(both)
        self.assertEqual(self.check(self.index, both, 100)["evaluated_routes"], 4)
        self.assertEqual(self.check(self.index, both, 101)["evaluated_routes"], 2)
        dense = [replace(p, fee_bps=70) for p in both]
        self.assertEqual(self.index.update(dense)["mode"], "full_invalidation")
        self.assertEqual(self.check(self.index, dense, 100)["evaluated_routes"], 4)

    def test_topology_mixed_updates_and_dormant_paths(self):
        self.index.query(100)
        offline = Pool("offline", "X", "Y", 1000, 1500)
        with_extra = self.pools + [offline]
        self.assertTrue(self.index.update(with_extra)["topology_rebuilt"])
        self.check(self.index, with_extra, 100)
        disconnected_change = self.pools + [replace(offline, reserve0=809)]
        self.assertEqual(self.index.update(disconnected_change)["dirty_routes"], 0)
        self.assertEqual(self.check(self.index, disconnected_change, 100)["evaluated_routes"], 0)
        reassigned = self.pools[:-1] + [replace(self.pools[-1], token0="Y")]
        self.assertTrue(self.index.update(reassigned)["topology_rebuilt"])
        self.check(self.index, reassigned, 100)
        self.assertTrue(self.index.update([])["topology_rebuilt"])
        self.assertEqual(self.check(self.index, [], 100)["candidate_routes"], 0)

    def test_bad_update_preserves_cached_state(self):
        self.check(self.index, self.pools, 50)
        with self.assertRaisesRegex(ValueError, "cache_policy"):
            self.index.update([], cache_policy="guess")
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
        self.assertEqual(self.index.last_query_stats["evaluated_routes"], 2)
        self.assertEqual(self.index.last_query_stats["candidate_routes"], 2)
        self.assertEqual(self.check(self.index, self.pools, 300)["cache_hits"], 2)
        self.index.query_candidates(300, part)
        self.assertEqual(self.index.last_query_stats["cache_hits"], 2)
        new = [replace(p, reserve0=2010) if p.pool_id == "a1" else p for p in self.pools]
        self.index.update(new)
        self.index.query_candidates(300, part[:1])
        self.assertEqual(self.index.last_query_stats["evaluated_routes"], 1)
        self.assertEqual(self.check(self.index, new, 300)["evaluated_routes"], 1)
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
