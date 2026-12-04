# Searching for profitable swap loops

The scanner answers a question about **one market snapshot**. If you start with at most one WETH, which sequence of two to four swaps returns the most extra WETH? Every returned trade lists a specific input and output that you can replay, including fees, price impact, and rounding at each pool. The route starts and ends in the same token. Intermediate tokens and pool IDs are distinct. Two different pools for the same token pair can form a two-swap loop.

## Run a comparison

Run these commands from the repository root. The Python scanner and benchmark use the standard library. Only the chart requires Matplotlib.

```sh
WETH=0xc02aaa39b223fe8d0a0e5c4f27ead9083c756cc2
FIRST=data/replay/catalog_26553531.json
SECOND=data/replay/catalog_26553595.json
CAP=1000000000000000000

python3 -m raven scan "$FIRST" --start "$WETH" --max-input "$CAP" --max-hops 4 --method reference --json
python3 -m raven scan "$FIRST" --start "$WETH" --max-input "$CAP" --max-hops 4 --method rich --rounds 16 --seed 2026 --json
python3 -m raven replay "$FIRST" "$SECOND" --start "$WETH" --max-input "$CAP" --max-hops 4 --method prime-index
python3 -m raven top "$FIRST" "$SECOND" --start "$WETH" --max-input "$CAP" --max-hops 4 --k 3 --core-size 8
python3 -m raven deadlines "$FIRST" --start "$WETH" --max-input "$CAP" --max-hops 4 --budgets-ms 1 5 10 50
```

`replay` processes complete snapshots in command-line order. Supply them chronologically to benchmark forward updates. Another order still computes each snapshot's individual answer. The report shows the update mode and which route evaluations it reused. `top` returns up to K positive routes. Its power-of-two profit buckets group routes by an optimistic bound for the exact input cap. Once the largest remaining bound falls below the Kth verified profit, no remaining candidate can displace that winner. Equal bounds remain eligible to resolve ties by pool ID.

`deadlines` runs each search order through completion and records the best quote already verified at each stated wall-clock deadline. Traversal order can verify its first route immediately after discovering it. Marginal-rate order and profit-bound order enumerate and sort candidates first, and that preparation counts toward their elapsed time. A zero at a deadline means that no positive quote had finished by then.

## How the search methods differ

All methods use the same pool quotes and capped trade sizer. The complete methods preserve every route that could earn a positive profit. Sampled methods evaluate a subset. The reported spot leader for a sampled search is the leader within that subset.

| CLI method | Work performed | Coverage |
| --- | --- | --- |
| `reference` | Walk every eligible simple cycle and evaluate those with positive fee-adjusted marginal spread. | Complete |
| `pruned` | Bound the best remaining exchange rate back to the start, then discard partial paths that cannot break even. The default for a single scan. | Complete |
| `order` | Index routes and record which ones use each pool. After a reserve update, refresh affected quotes when queried. Cache each input cap separately. | Complete |
| `prime` | Pick a core containing the start token and other well-connected tokens. Join shortcuts through peripheral tokens, then expand them into their original pool IDs. | Complete |
| `prime-index` | Build the reusable index from the full set of shortcut-expanded paths, including paths that are unprofitable today but could improve later. | Complete |
| `rich` | Give intermediate tokens random colours. For each colouring, retain competitive marginal rates in the search states and quote the surviving cycles. A seed makes the sample repeatable. | Sampled |
| `pipeline` | Use the PRIME structural catalog, RICH candidate selection and ORDER-style cached evaluations together. Changed snapshots trigger new candidate selection. | Sampled |

The shortcut core always includes the starting token. The other slots go to reachable tokens with the most distinct neighbours, with token ID breaking ties. This proxy avoids adding reserve quantities expressed in different currencies. A shortcut retains its interior tokens, pools and original length. These checks prevent two individually valid shortcuts from forming a route that visits a token twice. They also preserve opportunities through pools outside the core. The index rebuilds after a topology change. With a current full ranking it keeps unaffected quotes until an update touches every route. Without a current full ranking, the automatic policy clears quotes when at least two-thirds of structural routes change. Use `--cache-policy retain` or `--cache-policy drop` with `replay` or `top` to compare those decisions on the same snapshots.

A route's marginal rate describes an infinitesimal trade. Under colour coding, a pool with the highest marginal rate can crowd out another pool that earns more on a bigger trade. Increasing `--rounds` tests additional colourings and gives more routes a chance to appear. The sampled report leaves `global_profit_upper_bound` empty and reports a bound covering only its candidates.

## Read a profit figure

For the commands above, an input of `1000000000000000000` equals one WETH and a profit of `1000` means 1,000 wei of WETH. `profit_after_pool_fees` is the modelled gain before gas, financing costs and any change in reserves. Gas and competing transactions can erase a positive quote.

Integer division at each swap makes the best trade size harder to find. All scanners check every integer input up to a cap of 64. At larger caps, the shared sizer tests selected inputs and keeps an upper bound on remaining profit. When the highest verified profit equals the global upper bound in a complete search, that value is optimal under the model. A gap quantifies the remaining uncertainty. A complete route search, including `top`, does not by itself certify that every integer size was optimized.

## What the benchmark measures

The first Ethereum snapshot used block 26,553,531 and the second used block 26,553,595. Both contain the same 300 pools and 254 tokens. Reserves differ in 43 pools. The Rust reader sampled the first 1,000 factory indices per venue, ranked eligible pools using WETH-denominated depth, and retained 300. The replay JSON contains pool IDs, token addresses and raw reserves at a recorded block hash. The interval between snapshots supplies one observed transition. [First capture summary](../data/snapshot_26553531.json) · [Second capture summary](../data/snapshot_26553595.json)

The other workloads are synthetic. One places a known spread in a sparse 1,000-pool market, and the other connects every pair of 20 tokens across 190 pools. The benchmark rotates search order, discards a warm-up for each cold-search method, and times from in-memory pool data through discovery and sizing. Each replay update trial starts with a fresh, queried index. The zero-change, one-pool and 20% perturbations are controlled experiments. Pool input, network access and disk I/O are outside the cold-search clock. Index memory uses Python allocations recorded by `tracemalloc`.

```sh
python3 -m benchmarks.research_cycles --repeats 3 --seeds 2026 2027 --hops 3 4 \
  --rounds 16 --core-size 8 --output results/research-cycles.json
python3 -m benchmarks.plot_research_cycles --input results/research-cycles.json \
  --output results/research-time-to-value.png
```

**Route recall** is the fraction of the reference scanner's verified positive routes recovered. **Best-profit share** compares the highest verified quote with the reference's highest verified quote. Both compare methods under the same sizing budget. A single high-value route can give a method 100% of the best verified profit even when its route recall is low. When the reference finds no profitable route, these ratios are undefined. Timing samples and recall for both snapshots are available in the benchmark output. [Benchmark JSON](../results/research-cycles.json)

## Results from the saved run

The table shows median cold times across three runs with seed 2026 on arm64 macOS and Python 3.11.16. Each method includes graph preparation. The top-one times include building the index, computing the bounds and sizing the winning candidates. Reference and RICH produce a list of routes. Top-one answers the narrower question of which single route has the highest verified profit.

| Workload | Hop limit | Full reference | RICH | Verified positive routes found by RICH | Top-one | Routes sized by top-one / structural routes |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Ethereum block 26,553,531, 300 pools | 4 | 12.37 ms | 12.10 ms | 28 / 37 | 5.50 ms | 1 / 736 |
| Ethereum block 26,553,595, 300 pools | 4 | 18.57 ms | 16.47 ms | 44 / 59 | 5.60 ms | 1 / 736 |
| Dense synthetic, 190 pools | 4 | 343.58 ms | 54.14 ms | 195 / 1,095 | 48.51 ms | 1 / 6,156 |
| Sparse synthetic, 1,000 pools | 3 | 2.19 ms | 18.85 ms | 1 / 1 | 8.24 ms | 1 / 1,288 |

On block 26,553,595 the reference winner earned 11,558,056,192,441 wei of gross WETH. Top-one computed cheap upper bounds for all 736 eligible routes. After it sized one route, its achieved profit exceeded the bounds on the other 735, so the search could stop. RICH found the same winning profit with both seeds, recovering 44 of 59 positive routes with seed 2026 and 42 with seed 2027. In a separate regression fixture, a one-round colour sample finds a 42-unit profit and misses a 651-unit opportunity. This explains why a successful benchmark cannot turn sampling into a correctness guarantee.

In the original benchmark, 43 of 300 pools changed reserves across 64 blocks. They appeared in 698 of 736 eligible four-hop routes. The earlier policy discarded all quotes at that coverage. In that run's JSON, the full index field `sized_routes` counted cache misses including marginal-rate rejections. Current reports use `evaluated_routes` for that count and `sized_routes` for actual calls to the integer sizer. The follow-up compares retaining and clearing quotes on the same markets. [Cache study and raw samples](../results/cache-updates.md)

For the dense synthetic graph, depth-first traversal had already found a median 31.4% of the reference's best profit at 10 ms. Neither sorted policy had finished verifying its first route by then. At 50 ms the median had reached 100% for both sorted policies and 65.3% for traversal. Which order helps depends on how long the system can wait for a verified quote. The chart pools six traces per cell, normalized within each workload and seed.

![Share of reference profit already verified at four elapsed deadlines](../results/research-time-to-value.png)

## Research sources

The papers motivated individual algorithmic choices. The measurements in this repository come from its own implementation, snapshots and synthetic experiments.

- Luo et al. use colour coding and dynamic programming to find bounded negative cycles. Raven applies the idea to fee-adjusted rates, anchors the search in a chosen token and verifies finite trade sizes on integer reserves. [RICH, PVLDB 2025](https://www.vldb.org/pvldb/vol18/p4081-luo.pdf)
- Luo et al. study path indexing for exchange routing between a source and target. Raven indexes closed cycles, tracks the pools each route depends on and caches independently sized quotes by exact cap. [ORDER, ACM](https://doi.org/10.1145/3802097)
- Xu et al. use core assets and a shortcut index for nonlinear token routing and allocation across paths. Raven takes the core-and-shortcuts idea, retains all eligible route segments and directs the entire trade through one cycle. [PRIME, section V](https://arxiv.org/html/2603.08337v1)
- McLaughlin et al. revisited historical Ethereum exchange cycles that contained an exchange updated in the prior block. Their study informed the reserve-update comparison here. [USENIX Security 2023, section 4](https://www.usenix.org/system/files/usenixsecurity23-mclaughlin.pdf)
- Öz et al. measured the decline in discoverable arbitrage revenue under time budgets on Algorand. Raven's deadline test measures verified gross profit on the supplied Ethereum and synthetic snapshots, with discovery, ordering and sizing included in the clock. [Playing the MEV Game on a First-Come-First-Served Blockchain, section III](https://www.cs.cit.tum.de/fileadmin/w00cfj/sebis/publications/2024/Oz24c.pdf)
