"""Compare research-inspired cycle detectors using Raven's shared integer sizing model."""

from .path_index import CycleIndex
from .prime import prime_candidates
from .rich import rich_candidates
from .routes import RouteBook, classify
from .solver import compare_rankings, validate_query


METHODS = ("pruned", "reference", "rich", "order", "prime", "prime-index", "pipeline")
INDEXED = ("order", "prime-index", "pipeline")
SAMPLED = ("rich", "pipeline")


class ResearchSession:
    """A fixed start token and hop budget, reused over complete pool snapshots."""

    def __init__(self, pools, start, max_hops=3, method="pipeline", rounds=16, seed=2026, core_size=8):
        validate_query(start, 1, max_hops)
        if method not in METHODS:
            raise ValueError(f"unknown research method {method}")
        if type(rounds) is not int or rounds < 1 or type(core_size) is not int or core_size < 1:
            raise ValueError("rounds and core_size must be positive integers")
        if type(seed) is not int:
            raise ValueError("seed must be an integer")
        self.start, self.max_hops, self.method = start, max_hops, method
        self.rounds, self.seed, self.core_size = rounds, seed, core_size
        self.pools = tuple(pools)
        self._sample = None
        self.index = None
        if method in INDEXED:
            core = core_size if method in ("prime-index", "pipeline") else None
            self.index = CycleIndex(self.pools, start, max_hops, core_size=core)

    def update(self, pools, *, cache_policy="auto"):
        """Replace the snapshot and apply the requested policy to any indexed quotes."""
        pools = tuple(pools)
        if self.index is not None:
            change = self.index.update(pools, cache_policy=cache_policy)
        else:
            if cache_policy != "auto":
                raise ValueError("a quote cache policy requires an indexed search method")
            previous = {p.pool_id: p for p in self.pools}
            current = {p.pool_id: p for p in pools}
            if len(current) != len(pools):
                raise ValueError("duplicate pool ID in new snapshot")
            changed = sum(previous.get(i) != current.get(i) for i in previous.keys() | current.keys())
            change = {"changed_pools": changed}
        if change["changed_pools"]:
            self._sample = None
        self.pools = pools
        return change

    def query(self, max_input):
        validate_query(self.start, max_input, self.max_hops)
        stats = {"method": self.method, "complete_cycle_search": self.method not in SAMPLED}
        if self.method in SAMPLED:
            stats.update(rounds=self.rounds, seed=self.seed, reused_color_search=self._sample is not None)
            if self._sample is None:
                self._sample = tuple(rich_candidates(self.pools, self.start, self.max_hops,
                                                     rounds=self.rounds, seed=self.seed))
        if self.index is not None:
            if self.method == "pipeline":
                result = self.index.query_candidates(max_input, self._sample)
            else:
                result = self.index.query(max_input)
            stats.update(self.index.last_query_stats)
        elif self.method in ("prime", "rich"):
            routes = self._sample if self.method == "rich" else tuple(
                prime_candidates(self.pools, self.start, self.max_hops, core_size=self.core_size))
            book = RouteBook(self.pools, self.start)
            result = classify(book.evaluate(ids, max_input) for ids in routes)
            stats["candidate_routes"] = len(routes)
        else:
            result = compare_rankings(self.pools, self.start, max_input, self.max_hops,
                                      optimized=self.method == "pruned")
        return result, stats


def search(pools, start, max_input, max_hops=3, method="reference", rounds=16, seed=2026, core_size=8):
    return ResearchSession(pools, start, max_hops, method, rounds, seed, core_size).query(max_input)
