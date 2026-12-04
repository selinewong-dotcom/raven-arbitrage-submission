import unittest
from dataclasses import replace

from benchmarks.cache_updates import POLICIES, make_scenarios, study
from benchmarks.research_cycles import Workload
from raven.routes import enumerate_paths
from raven.solver import Pool


class CacheUpdateStudyTests(unittest.TestCase):
    def setUp(self):
        self.pools = [Pool("a" + str(i), "S", "A", 100, 105 + i * 10) for i in range(3)]
        self.pools += [Pool("c" + str(i), "S", "C", 100, 100 + i * 20) for i in range(2)]
        self.pools.append(Pool("isolated", "X", "Y", 100, 100))
        self.changed = [replace(p, reserve0=p.reserve0 + 15) for p in self.pools]
        self.paths = list(enumerate_paths(self.pools, "S", 4))

    def test_groups_match_counts_and_ties_are_independent_of_snapshot_order(self):
        expected = make_scenarios(self.pools, self.changed, self.paths, (1, 2), 3)
        reversed_result = make_scenarios(self.pools[::-1], self.changed[::-1], self.paths, (1, 2), 3)
        self.assertEqual(expected, reversed_result)
        coverage, scenarios = expected
        cases = {name: selected for name, _, _, selected in scenarios}
        self.assertEqual(coverage["isolated"], 0)
        self.assertEqual(cases["busy-2"], ["a0", "a1"])
        self.assertEqual(cases["quiet-2"], ["c0", "c1"])
        self.assertEqual(cases["shuffled-1"], cases["shuffled-2"][:1])
        self.assertEqual(set(cases["observed"]), set(coverage))
        self.assertEqual(cases["off-cycle-1"], ["isolated"])
        with self.assertRaises(ValueError):
            make_scenarios(self.pools, self.changed[:-1], self.paths, (1,), 3)
        with self.assertRaises(ValueError):
            make_scenarios(self.pools, [replace(p, fee_bps=0) for p in self.changed], self.paths, (1,), 3)

    def test_policies_match_whole_ranking_and_count_only_actual_sizes(self):
        first = Workload("before", self.pools, "S", 32)
        second = Workload("after", self.changed, "S", 32)
        report = study(first, second, repeats=1)
        rows = {row["scenario"]: row for row in report["rows"]}
        for row in rows.values():
            self.assertTrue(row["same_ranked_report"])
            self.assertEqual(set(row["policies"]), set(POLICIES))
            for method in POLICIES:
                self.assertEqual(len(row["policies"][method]["samples_ms"]), 1)
        self.assertEqual(rows["off-cycle-1"]["policies"]["retain"]["evaluated_routes"], 0)
        busy = rows["busy-1"]["policies"]["retain"]
        self.assertEqual(busy["evaluated_routes"], 4)
        self.assertLess(busy["sized_routes"], busy["evaluated_routes"])
        self.assertEqual(rows["observed"]["dirty_routes"], len(self.paths))
