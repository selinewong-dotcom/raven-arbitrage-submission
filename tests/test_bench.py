import json
import unittest
from unittest.mock import patch

from raven.bench import START_TOKEN, make_workload, run_benchmarks


class BenchmarkTests(unittest.TestCase):
    def test_nested_connected_samples(self):
        small = make_workload(100, 99)
        large = make_workload(300, 99)
        self.assertEqual(small, large[:100])
        self.assertEqual(len({pool.pool_id for pool in large}), 300)
        direct = {pool.token1 for pool in large if pool.token0 == START_TOKEN}
        all_tokens = {token for pool in large for token in (pool.token0, pool.token1)}
        self.assertEqual(direct | {START_TOKEN}, all_tokens)
        self.assertNotEqual(small, make_workload(100, 100))

    def test_triangle_benchmark_exercises_both_solvers(self):
        report = run_benchmarks([3], repeats=2, seed=8)
        json.dumps(report, allow_nan=False)
        row = report["rows"][0]
        self.assertEqual(row["directed_candidate_cycles"], 2)
        self.assertEqual(row["profitable_routes"], 1)
        self.assertGreater(row["best_profit"], 0)
        self.assertEqual(len(row["reference_samples_ms"]), 2)
        self.assertEqual(len(row["optimized_samples_ms"]), 2)

    def test_disagreement_fails_benchmark(self):
        with patch("raven.bench.solve", side_effect=[["reference"], ["different"]]):
            with self.assertRaisesRegex(AssertionError, "outputs differ"):
                run_benchmarks([3], repeats=1, seed=8)


if __name__ == "__main__":
    unittest.main()
