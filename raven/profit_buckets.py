"""Exact top-k traversal over cap-specific, optimistic integer-profit buckets."""

from heapq import heappush, heapreplace

from .curve import profit_bound


class _WorstFirst:
    """At the heap root, expose the first winner that a better quote would evict."""

    def __init__(self, quote):
        self.quote = quote

    def __lt__(self, other):
        a, b = self.quote, other.quote
        if a.profit == b.profit:
            return a.pool_ids > b.pool_ids
        return a.profit < b.profit


class ProfitBuckets:
    """One exact input cap. Only active buckets retain a sorted route sequence."""

    def __init__(self):
        self.levels = {}          # profit exponent -> {route: optimistic profit}
        self.route_levels = {}    # positive-bound routes only
        self.ordered_active = {}
        self.dirty = None         # full build required on the first query
        self.window = 1

    def invalidate(self, routes):
        if self.dirty is not None:
            self.dirty.update(routes)

    def refresh(self, book, cap, all_paths):
        """Repair only changed routes, leaving untouched active rankings in place."""
        cold = self.dirty is None
        changed = all_paths if cold else self.dirty
        for path in changed:
            bound = profit_bound(book.hops(path), cap)
            old_level = self.route_levels.get(path)
            if old_level is not None:
                old_bucket = self.levels[old_level]
                if old_bucket[path] == bound:
                    continue
                del old_bucket[path]
                del self.route_levels[path]
                self.ordered_active.pop(old_level, None)
                if not old_bucket:
                    del self.levels[old_level]
            if bound > 0:
                level = bound.bit_length() - 1
                self.levels.setdefault(level, {})[path] = bound
                self.route_levels[path] = level
                self.ordered_active.pop(level, None)
        count = len(changed)
        self.dirty = set()
        return ("build" if cold else "partial" if count else "reuse"), count

    def select(self, k, quotes, evaluate, total):
        """Return up to k positive quotes, ordered exactly as the full scanner."""
        levels = sorted(self.levels, reverse=True)
        window = min(self.window, len(levels))
        active = set(levels[:window])
        for level in self.ordered_active.keys() - active:
            del self.ordered_active[level]

        winners = []
        visited = evaluated = buckets_visited = reserve_visited = sorts = 0
        for level in levels:
            if k == 0:
                break
            # The greatest possible value in level j is 2**(j+1) - 1.
            # Equality must remain eligible for the lexicographic tie-break.
            if len(winners) == k and (1 << (level + 1)) - 1 < winners[0].quote.profit:
                break
            buckets_visited += 1
            if level not in active:
                reserve_visited += 1
            ordered = self.ordered_active.get(level)
            if ordered is None:
                ordered = sorted(self.levels[level].items(), key=lambda pair: (-pair[1], pair[0]))
                sorts += 1
                if level in active:
                    self.ordered_active[level] = ordered
            for path, bound in ordered:
                if len(winners) == k and bound < winners[0].quote.profit:
                    break
                visited += 1
                if path not in quotes:
                    quotes[path] = evaluate(path)
                    evaluated += 1
                quote = quotes[path]
                if quote is None or quote.profit <= 0:
                    continue
                entry = _WorstFirst(quote)
                if len(winners) < k:
                    heappush(winners, entry)
                elif winners[0] < entry:
                    heapreplace(winners, entry)

        # Move halfway toward observed bucket demand, rounding toward demand.
        # Promotions retain sorted members across queries; reserve stays lazy.
        demand = max(1, buckets_visited)
        if k and demand > self.window:
            self.window += (demand - self.window + 1) // 2
        elif k and demand < self.window:
            self.window -= (self.window - demand + 1) // 2
        result = sorted((entry.quote for entry in winners), key=lambda q: (-q.profit, q.pool_ids))
        return result, {
            "candidate_routes": total, "visited_routes": visited,
            "sized_routes": evaluated, "cache_hits": visited - evaluated,
            "skipped_routes": total - visited, "positive_bound_routes": len(self.route_levels),
            "active_window": window, "next_active_window": self.window,
            "active_buckets": window, "reserve_buckets": len(levels) - window,
            "buckets_visited": buckets_visited, "reserve_buckets_visited": reserve_visited,
            "bucket_sorts": sorts,
        }
