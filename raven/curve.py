"""Continuous V2 swap composition and gross-profit bounds on integer inputs."""

from math import isqrt
from typing import NamedTuple


class Curve(NamedTuple):
    """Unrounded output is a*x/(b+c*x). Actual quotes still floor at each pool."""

    a: int
    b: int
    c: int

    def then(self, next_curve):
        """Pass this curve's output into the next hop or composed segment."""
        return Curve(self.a * next_curve.a, self.b * next_curve.b,
                     self.c * next_curve.b + self.a * next_curve.c)

    def peak_floor(self):
        """Floor of the stationary input for profit on a nonempty V2 route."""
        return (isqrt(self.a * self.b) - self.b) // self.c

    def interval_bound(self, lo, hi, peak):
        """Maximum floored continuous profit on integer inputs in [lo, hi].

        Concavity places the maximum at a neighbour of the continuous peak,
        clipped to the interval. Each unrounded swap is increasing, so dropping
        intermediate floors gives an upper bound on the executable profit.
        """
        left = min(hi, max(lo, peak))
        right = min(hi, max(lo, peak + 1))
        a, b, c = self
        left_profit = a * left // (b + c * left) - left
        if left == right:
            return left_profit
        return max(left_profit, a * right // (b + c * right) - right)


IDENTITY = Curve(1, 1, 0)


def compose(hops):
    curve = IDENTITY
    for hop in hops:
        curve = curve.then(hop)
    return curve


def profit_bound(hops, cap):
    """Capped, pre-gas gross-profit bound in a nonempty cycle's start token."""
    curve = compose(hops)
    return curve.interval_bound(0, cap, curve.peak_floor())
