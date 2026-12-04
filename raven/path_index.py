"""A size-aware incremental index for exact replay of the bounded-cycle scanner.

Inspired by the path indexing and lazy maintenance in Luo et al., ORDER
(doi:10.1145/3802097). This index answers single-start cyclic queries. It uses
Raven's integer sizing model and retains all structural cycles within the hop
limit, including routes that are currently unprofitable.
"""

from collections import OrderedDict, defaultdict
from dataclasses import dataclass, field, replace
from typing import Dict, Optional, Set, Tuple

from .profit_buckets import ProfitBuckets
from .routes import RouteBook, classify, enumerate_paths
from .solver import Opportunity, Pool, RankingComparison


_SIZE_BANDS = 4
_CAPS_PER_BAND = 2
_Route = Tuple[str, ...]
CACHE_POLICIES = ("auto", "retain", "drop")


@dataclass
class _CapState:
    # An absent key needs work. A cached None is a verified marginal rejection.
    quotes: Dict[_Route, Optional[Opportunity]] = field(default_factory=dict)
    # After a full pass, track just the routes needed for the next full query.
    # Partial-only states skip constructing the complement of the selected set.
    dirty: Optional[Set[_Route]] = None
    ranking: Optional[RankingComparison] = None
    profit_buckets: Optional[ProfitBuckets] = None


def _snapshot(pools):
    rows = {}
    for pool in pools:
        if not isinstance(pool, Pool):
            raise ValueError("snapshot entries must be Pool objects")
        if pool.pool_id in rows:
            raise ValueError(f"duplicate pool ID: {pool.pool_id}")
        rows[pool.pool_id] = pool
    return rows


class CycleIndex:
    """Retain topology and lazily refresh capped quotes affected by new reserves."""

    def __init__(self, pools, start, max_hops=3, *, core_size=None):
        if not isinstance(start, str) or not start:
            raise ValueError("start token must be a nonempty string")
        if type(max_hops) is not int or not 2 <= max_hops <= 4:
            raise ValueError("max_hops must be an integer between 2 and 4")
        if core_size is not None and (type(core_size) is not int or core_size <= 0):
            raise ValueError("core_size must be a positive integer")
        self.start = start
        self.max_hops = max_hops
        self.core_size = core_size
        self._bands = OrderedDict()
        self._install_topology(_snapshot(pools))
        self.last_query_stats = {}
        self.last_top_stats = {}

    def _install_topology(self, rows):
        # Construct the full replacement first so a failed update is atomic.
        book = RouteBook(rows.values(), self.start)
        if self.core_size is None:
            paths = tuple(enumerate_paths(rows.values(), self.start, self.max_hops))
        else:
            from .prime import prime_paths
            paths = tuple(prime_paths(rows.values(), self.start, self.max_hops, self.core_size))
        by_pool = defaultdict(list)
        for path in paths:
            for pool_id in path:
                by_pool[pool_id].append(path)
        self._book, self._rows = book, rows
        self._paths, self._path_set, self._by_pool = paths, frozenset(paths), by_pool
        self._bands.clear()

    @property
    def paths(self):
        """Structural cycles as immutable directed sequences of pool IDs."""
        return self._paths

    def update(self, pools, *, cache_policy="auto"):
        """Replace a snapshot and invalidate quotes affected by the change.

        For reserve or fee changes touching eligible routes, retain preserves
        unaffected quotes and drop clears every cap. Auto keeps a warm full
        ranking's unaffected quotes until every route is dirty. Without a
        current full ranking it clears at two-thirds route coverage.
        All policies rebuild on topology changes.
        """
        if cache_policy not in CACHE_POLICIES:
            raise ValueError("cache_policy must be auto, retain or drop")
        rows = _snapshot(pools)
        changed = rows.keys() ^ self._rows.keys()
        topology_changed = bool(changed)
        for key in rows.keys() & self._rows.keys():
            old, new = self._rows[key], rows[key]
            if old != new:
                changed.add(key)
                if (old.token0, old.token1) != (new.token0, new.token1):
                    topology_changed = True

        if topology_changed:
            self._install_topology(rows)
            mode, dirty_count = "topology_rebuild", len(self._paths)
        elif changed:
            dirty = {path for key in changed for path in self._by_pool.get(key, ())}
            # A quote only uses pools on an indexed route. Off-route updates
            # still advance the snapshot used for subsequent change detection.
            if dirty:
                self._book = RouteBook(rows.values(), self.start)
            self._rows = rows
            dirty_count = len(dirty)
            drop_quotes = cache_policy == "drop"
            if cache_policy == "auto" and 3 * dirty_count >= 2 * len(self._paths):
                drop_quotes = dirty_count == len(self._paths) or not any(
                    state.ranking is not None for band in self._bands.values() for state in band.values()
                )
            if dirty_count and drop_quotes:
                self._bands.clear()
                mode = "full_invalidation"
            else:
                mode = "selective"
                if dirty:
                    for band in self._bands.values():
                        for state in band.values():
                            if state.dirty is not None:
                                state.dirty.update(dirty)
                            if state.profit_buckets is not None:
                                state.profit_buckets.invalidate(dirty)
                            for path in dirty:
                                state.quotes.pop(path, None)
                            state.ranking = None
        else:
            mode, dirty_count = "unchanged", 0
        return {
            "mode": mode, "changed_pools": len(changed), "dirty_routes": dirty_count,
            "candidate_routes": len(self._paths), "topology_rebuilt": topology_changed,
        }

    def _cap_state(self, cap):
        # A band covers [2**k, 2**(k+1)). Adjacent budgets can select different
        # integer quotes; band membership controls retention only.
        if type(cap) is not int or cap <= 0:
            raise ValueError("max_input must be a positive integer in base units")
        exponent = cap.bit_length() - 1
        if exponent not in self._bands:
            self._bands[exponent] = OrderedDict()
            if len(self._bands) > _SIZE_BANDS:
                self._bands.popitem(last=False)
        self._bands.move_to_end(exponent)
        band = self._bands[exponent]
        if cap not in band:
            band[cap] = _CapState()
            if len(band) > _CAPS_PER_BAND:
                band.popitem(last=False)
        band.move_to_end(cap)
        return band[cap]

    def _refresh(self, paths, state, cap):
        evaluated = 0
        sized = 0
        for path in paths:
            if path not in state.quotes:
                quote = self._book.evaluate(path, cap)
                state.quotes[path] = quote
                evaluated += 1
                # None means the marginal-rate screen rejected the path before sizing.
                sized += quote is not None
        return evaluated, sized

    def _stats(self, selected, evaluated, sized):
        self.last_query_stats = {
            "indexed_routes": len(self._paths),
            "candidate_routes": selected, "evaluated_routes": evaluated, "sized_routes": sized,
            "cache_hits": selected - evaluated,
            "size_bands": len(self._bands),
            "cached_caps": sum(len(band) for band in self._bands.values()),
        }

    def query(self, max_input):
        """Match compare_rankings at this exact input cap, including its bounds."""
        state = self._cap_state(max_input)
        evaluated = sized = 0
        if state.ranking is None:
            paths = self._paths if state.dirty is None else state.dirty
            evaluated, sized = self._refresh(paths, state, max_input)
            state.ranking = classify(op for op in state.quotes.values() if op is not None)
            state.dirty = set()
        self._stats(len(self._paths), evaluated, sized)
        # RankingComparison exposes a mutable list. Callers may safely edit it.
        return replace(state.ranking, opportunities=list(state.ranking.opportunities))

    def query_candidates(self, max_input, route_ids):
        """Size only the supplied indexed cycles. Omitted routes remain unevaluated."""
        selected = dict.fromkeys(tuple(ids) for ids in route_ids)
        for path in selected:
            if path not in self._path_set:
                raise ValueError(f"unknown route in cycle index: {path!r}")
        state = self._cap_state(max_input)
        evaluated, sized = self._refresh(selected, state, max_input)
        if state.dirty is not None:
            state.dirty.difference_update(selected)
        self._stats(len(selected), evaluated, sized)
        return classify(state.quotes[path] for path in selected if state.quotes[path] is not None)

    def top(self, max_input, k=1):
        """Return the first k attained-profit winners under the full scanner's ordering.

        At this exact cap, a continuous profit bound puts each route into a
        power-of-two profit band. Positive bands are visited in descending
        order until no remaining route can match the kth profit.
        """
        if type(k) is not int or k < 0:
            raise ValueError("k must be a nonnegative integer")
        state = self._cap_state(max_input)
        if state.profit_buckets is None:
            state.profit_buckets = ProfitBuckets()
        buckets = state.profit_buckets
        mode, count = buckets.refresh(self._book, max_input, self._paths) if k else ("unused", 0)
        result, stats = buckets.select(
            k, state.quotes, lambda path: self._book.evaluate(path, max_input), len(self._paths)
        )
        self.last_top_stats = {
            "indexed_routes": len(self._paths), "bound_refresh": mode, "bounds_computed": count,
            **stats,
        }
        return result
