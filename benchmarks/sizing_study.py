"""Run from the repository root with python3 -m benchmarks.sizing_study."""
import json
import platform
from itertools import groupby
from pathlib import Path
from statistics import median
from time import perf_counter_ns

from benchmarks.compare_sizing import continuous_choice, replay, sizing_rings
from raven.solver import _Hop, _size

RESULTS = Path(__file__).resolve().parents[1] / "results"
FLASHBOTS = "https://github.com/flashbots/simple-cyclic-arb/blob/main/src/arb.rs"


def golden_profit(route, cap):
    """Flashbots integer golden-section rule, shared input cap, 60 iterations."""
    lo, hi = 1, cap
    step = (hi - lo) * 618 // 1000
    left, right = hi - step, lo + step

    def profit(size):
        return replay(route, size) - size

    left_profit, right_profit = profit(left), profit(right)
    for _ in range(60):
        if hi <= lo + 1:
            break
        if left_profit < right_profit:
            lo, left, left_profit = left, right, right_profit
            right = lo + (hi - lo) * 618 // 1000
            right_profit = profit(right)
        else:
            hi, right, right_profit = right, left, left_profit
            left = hi - (hi - lo) * 618 // 1000
            left_profit = profit(left)
    return max(0, left_profit, right_profit)


def raven_profit(route, cap):
    size, output, _ = _size(route, cap)
    return output - size


def continuous_profit(route, cap):
    return continuous_choice(route, cap)[0]


def main():
    saved = json.loads((RESULTS / "comparison.json").read_text())["sizing"]
    cap = saved["input_cap"]
    expected = {(s,i): (o,c,r) for s,i,_,o,c,r,_ in saved["cases"]}
    methods = {"raven": raven_profit, "continuous": continuous_profit, "golden": golden_profit}
    times, golden = [], []
    for group_index, (seed, rings) in enumerate(groupby(sizing_rings(), key=lambda row: row[0])):
        pairs = [(fwd, rev) for _,_,_,fwd,rev in rings]
        # Prebuild native input representations for each kernel outside the timer.
        hops = [tuple([_Hop("", "", 9970*s, 10000*r, 9970) for r,s in route]
                      for route in pair) for pair in pairs]
        def batch(name):
            solve = methods[name]
            inputs = hops if name == "raven" else pairs
            return [max(solve(f, cap), solve(r, cap)) for f,r in inputs]

        profits = {name: batch(name) for name in methods}
        for index, profit in enumerate(profits["golden"]):
            oracle, cont, raven = expected[seed,index]
            assert 0 <= profit <= oracle
            assert (profits["continuous"][index], profits["raven"][index]) == (cont, raven)
            golden.append([seed, index, profit])

        names = list(methods)
        for repeat in range(9):
            offset = (group_index + repeat) % len(names)
            for name in names[offset:] + names[:offset]:
                start = perf_counter_ns()
                result = batch(name)
                us_per_ring = (perf_counter_ns() - start) / (1000 * len(pairs))
                assert result == profits[name]
                times.append([seed, repeat, name, us_per_ring])
    assert len(golden) == len(expected)
    report = {"source": FLASHBOTS, "cap": cap, "iterations": 60,
              "python": platform.python_version(), "platform": platform.platform(),
              "golden_columns": ["seed", "index", "profit"], "golden": golden,
              "timing_columns": ["seed", "repeat", "method", "microseconds_per_ring"],
              "timing": times}
    (RESULTS / "sizing-reference.json").write_text(json.dumps(report, separators=(",", ":")) + "\n")
    for name in methods:
        print(name, median(t[-1] for t in times if t[2] == name), "us/ring")


if __name__ == "__main__":
    main()
