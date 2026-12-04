# When should a replay reuse old quotes?

Four pool changes can affect 70 routes or 424 routes in the same 300-pool catalog. A pool shared by many WETH round trips makes each of those routes eligible for another quote. The cost also depends on which routes pass the marginal-rate check and reach the integer trade sizer.

![Matched pool updates and median full-ranking times](cache-updates.png)

## What the solver does

When the index has a current full ranking, its automatic policy keeps quotes for routes whose pools are unchanged. It discards all quotes when every route is affected. If no current full ranking is cached, it keeps the existing two-thirds invalidation threshold. A topology change rebuilds the index. A reserve change confined to pools outside every eligible route advances the stored snapshot and skips rebuilding the quote graph.

The previous automatic rule cleared every quote once two-thirds of structural routes were affected. The seeded 16-pool case crossed that threshold. Reusing unaffected quotes saved nine integer sizing calls (32 versus 41) and returned the full ranking in 5.21 ms, versus 6.72 ms when clearing the cache. A fresh pruned scan of the same market took 6.07 ms. The benefit was smaller on the actual Ethereum transition.

## Results

Median milliseconds from 15 in-memory runs per method and scenario. The final two columns time full rankings from exactly the same input as the automatic policy.

| Change from the first snapshot | Affected of 736 routes | Sizer calls with automatic replay | Automatic replay | Clear quotes and re-evaluate | Fresh pruned scan |
|---|---:|---:|---:|---:|---:|
| Four lightly used pools | 70 | 4 | 0.84 ms | 5.29 ms | 4.90 ms |
| Four heavily used pools | 424 | 36 | 5.65 ms | 8.01 ms | 7.64 ms |
| Sixteen seeded on-route pools | 554 | 32 | 5.21 ms | 6.72 ms | 6.07 ms |
| Sixteen pools outside all eligible routes | 0 | 0 | 0.065 ms | 0.066 ms | 5.96 ms |
| Actual transition, 43 changed pools | 698 | 56 | 9.18 ms | 9.49 ms | 8.96 ms |

On the actual transition, replay retained 38 quotes but saved only three sizing calls (56 versus 59). The fresh pruned scan had the lowest median here. The middle half of automatic replay timings spanned 9.12 to 9.34 ms, versus 8.91 to 9.09 ms for the fresh pruned scan. Building and first querying the index took a separate median of 6.73 ms for this row. Repeating an observation on the same machine measures timing variability. Opportunity lifetime and performance across consecutive blocks remain unmeasured.

## How to reproduce it

```sh
PYTHONHASHSEED=2026 python3 -m benchmarks.cache_updates --repeats 15 --output results/cache-updates.json
python3 -m benchmarks.plot_cache_updates
```

The benchmark uses the standard library. The optional chart uses Matplotlib. The saved run used Python 3.11.16 on arm64 macOS. [Raw timings, selected pool IDs and block hashes](cache-updates.json)

- Hold the WETH start, one-WETH cap, integer sizer and four-hop limit fixed. Start every trial at Ethereum block 26,553,531. Of 43 pools with different reserves at block 26,553,595, 23 participate in eligible routes and 20 sit outside them.
- For controlled cases, independently substitute the recorded later reserves for groups of 1, 4, 8 or 16 on-route pools. Select by high coverage, low nonzero coverage or seeded shuffle. Separate controls change zero pools or only off-route pools. Only the final row uses the complete second snapshot. The controlled cases share endpoints and can overlap. Busy and quiet groups also have different reserve movements, so use comparisons within a row to assess policy speed.
- Warm each indexed trial on the first snapshot, then time the update and complete ranking. A fresh scan starts from the same target snapshot without an index. Exclude RPC, disk and validation. Rotate the five methods, discard one warm-up per method, and save all measured samples. Both forced policies preserve the cache on zero-route updates because every stored quote remains valid.
- Check every timed result against fresh unpruned enumeration, including route order, trade inputs and outputs, marginal winner and global profit bound. The JSON distinguishes cache misses (`evaluated_routes`) from calls that passed the marginal screen and entered the sizer (`sized_routes`).
