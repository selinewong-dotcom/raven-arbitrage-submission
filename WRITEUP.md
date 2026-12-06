# raven: finding and sizing multi-hop arbitrage

this write-up explains how raven finds weth round trips across 300 uniswap v2 + sushiswap pools, sizes trades with a bounded integer search + checks whether any of it survives gas.

- [approach](#approach) = how the problem was thought about
- [optimisation problems](#optimisation-problems) = the 11 smaller problems it breaks into
- [mainnet finding](#mainnet-finding) = what live data showed
- [assumptions](#assumptions) = which pools, why 300 + what that misses
- [the default solver](#the-default-solver) = capture, graph + search
- [why pruning is safe](#why-pruning-is-safe) = skipping routes without losing profitable ones
- [integer sizing](#integer-sizing-and-the-remaining-uncertainty) = trade sizing and remaining uncertainty
- [benchmarks](#benchmarks) = speed + how it scales
- [results](#results) = the 1,752-pool experiment + the suspect 40x route
- [what repeated snapshots can reuse](#what-repeated-snapshots-can-reuse) = caching between blocks
- [alternatives](#alternatives) = other search methods tested
- [limitations and next steps](#limitations-and-next-steps) = what it doesnt do yet

## approach

<!-- verbatim:start -->
how i realised that the way ai approaches hard problems that we couldnt solve is because that it finds connections between very unrelated fields of study, and by reading an unimaginable amount of papers that humans cannot do hence why we arent able to solve the thing because we just arent able to read that amount of papers in our lifetime even but the answer is actually there already. when solving this i tried to apply that concept
+the realisation that this is a temporal graph problem since the prices keep changing = the fact that edges are time based means routes can or cannot be reused if 100% change + understanding the use of cache to avoid recalculation.
then when approaching everything breaking everything down into smaller optimisation problems that we can just optimise and find a good approach for each. this one i tried to find online for connections using ai to read as many research papers as posssible to find if they have breakthroughs in different areas that can be applied.
throughout the entire process iterate benchmarking + measuring performance to understand which direction to take
<!-- verbatim:end -->

## optimisation problems

this problem can be broken down into 11 optimisation problems, each written without defi words so solutions from other fields become easier to spot:

| # | problem | what it really is | status |
| ---: | --- | --- | --- |
| 1 | state acquisition | consistent batched reads from a remote store | built: multicall + pinned block hash |
| 2 | universe selection | pick k items to watch under uncertainty | simple rule: weth depth |
| 3 | cycle enumeration | bounded simple cycles through one node | built: depth-first search |
| 4 | pruning bounds | branch and bound with an optimistic bound | built: safe marginal-rate bound |
| 5 | trade sizing | integer optimisation of a rounded concave curve | built + measured |
| 6 | top-route selection | top-k with cheap upper bounds | built: `top` mode |
| 7 | incremental updates | keep results current under small changes | built + measured |
| 8 | deadline search | most value found within a time limit | measured |
| 9 | conflict-aware selection | weighted set packing, routes sharing pools | not built |
| 10 | execution decision | act or not, given payoff, cost + competition | gas model only |
| 11 | validity filtering | spot unsafe tokens before trusting a quote | not built, top next step |

the main comparisons here measure pruning, trade sizing, pool selection and incremental updates. optional top-route and deadline searches are covered under alternatives.

## mainnet finding

the best exchange rate for a tiny trade can point to the wrong route for a bigger one = in this mainnet replay a route with a lower starting rate could take about three times the input + returned **2.21 times the verified gross profit**.

| selection rule | marginal return after pool fees | input, weth | verified gross profit, weth |
| --- | ---: | ---: | ---: |
| highest marginal rate, then size that route | 5.5949% | 0.010255822411161648 | 0.000283010726647499 |
| size eligible routes and rank verified profits | 3.9688% | 0.031777232572435449 | 0.000624444723985381 |

the scan covered the same 300 pools at blocks 26,559,139 and 26,559,140 with a four-swap limit + a one-weth budget, both blocks gave the same winning quote and the route was weth → mkr → sil → usdt → weth. four read-only router calls per block matched every hop down to the smallest token unit + the global profit ceiling across eligible routes was 29,020 wei above the verified winner. [saved rankings and bounds](results/live-mainnet-2026-12-04/solver-replay.json) · [router checks](results/live-mainnet-2026-12-04/router-quotes.json)

gas model = 60,000 gas + 85,000 per swap, the observed base fee and a 1 gwei tip. even the cheapest two-swap route would have cost more than the gross-profit ceiling (valuing weth and eth at 1:1) so no route covered gas under those assumptions, and no transaction was submitted. [gas model](benchmarks/compare_sizing.py) · [base fees](results/live-mainnet-2026-12-04/headers.json)

## assumptions

the first 1,000 entries per factory were read as a bounded discovery budget on a free public endpoint + the 300 deepest pools were kept to match the brief asking for a "few hundred top pools". the sample is the oldest factory entries, not random or liquidity-based, so it covers only 0.189% of uniswap v2 but 20.64% of sushiswap.

- block: [26,573,667](results/pool-count/1752/snapshot_26573667.json).
- uniswap v2: [529,364 registered pairs; first 1,000 indices; 0.189% covered](results/pool-count/REPORT.md).
- sushiswap v2: [4,845 registered pairs; first 1,000 indices; 20.64% covered](results/pool-count/REPORT.md).
- discovery: [2,000 examined; 21 empty; 227 unpriceable; 1,752 priceable](results/pool-count/1752/snapshot_26573667.json).
- retention: [300 kept / 1,752 priceable = deepest 17.1%, rounded](results/pool-count/REPORT.md).
- sampling: [first 1,000 factory indices per exchange; not random or liquidity-based sampling; depth ranking only after discovery](results/pool-count/REPORT.md).

## the default solver

rust reads reserves from uniswap v2 and sushiswap v2 at one block hash so every quote uses recorded reserves from the same block. by default the collector looks at the first 1,000 factory entries per exchange + keeps up to 300 pools ranked by estimated weth depth, then python searches the saved snapshot offline. [capture summary](results/live-mainnet-2026-12-04/snapshot_26559139.json)

tokens = graph vertices and each pool = two directed swap edges. pool identities stay separate even when two pools trade the same tokens, since buying on one venue + selling on another can form a two-swap loop. a legal route returns to its starting token in two to four swaps without repeating a token or pool, and excluding repeated pools means each hop can use its saved reserves without simulating how an earlier trade changed a later visit.

the default `scan` = depth-first search with pruning and a three-hop limit, with the caller picking the starting token, input cap and hop limit. the solver sizes the routes that survive + ranks them by output minus input, accounting for fees, price impact and rounding. [entry points](raven/__main__.py) · [solver](raven/solver.py)

`reference` enumerates routes without pruning using the same trade sizer, so comparing its answers with the default scan isolates anything pruning changes.

## why pruning is safe

the fee-adjusted marginal rate of a directed pool = its exchange rate as input goes to zero. finite trades cant beat that rate in the constant-product model since price impact lowers output + integer flooring cant raise it, so multiplying rates along a prefix gives an optimistic conversion rate for that partial route.

before searching, raven builds a table of the best marginal rate back to the starting token for each remaining hop budget. the table allows walks that repeat tokens or pools even though real routes cant = relaxing those rules can only make the estimate more generous. if prefix rate × best allowed suffix rate is at most one, even this optimistic completion cant break even, so every legal continuation gets skipped.

integer fractions are compared by cross multiplication so floating-point rounding cant throw away a small positive spread. [return-rate table and traversal](raven/solver.py)

## integer sizing and the remaining uncertainty

for raw input `x`, input reserve `r`, output reserve `s` and fee-adjusted input `p = x * (10000 - fee_bps)`, a swap returns `(p * s) // (10000 * r + p)`. the division floors each hop separately + a rounding loss changes the next hop input, so rounding only the final continuous answer would model a different trade.

removing the intermediate floors composes a route into `A*x/(B+C*x)`, and subtracting input gives a concave continuous profit curve with a computable peak. the real route never goes above this relaxation so its maximum = a profit ceiling. just rounding the continuous optimum isnt enough since the best integer input can sit at an output-step boundary somewhere else. [curve arithmetic](raven/curve.py) [continuous sizing reference](https://arxiv.org/abs/2105.02784)

inputs get checked exhaustively when the cap is at most 64 raw units. otherwise raven probes around the continuous peak + at the cap, works backwards through the swaps to find inputs that hit a quoted output or the next output step, then refines promising input intervals with a budget of 32 splits. an interval ceiling = the tighter of its continuous bound and `quote(hi) - lo`, since output cant exceed the quote at its largest input + cost cant be less than its smallest input.

an interval whose ceiling cant beat the best profit seen needs no more work, and if the refinement budget runs out first the solver keeps the unresolved upper bound. a positive quote proves that profit is attainable at that input under the model, not that the trade can execute + verified profit = global bound in a complete route search certifies the maximum under the model, while a nonzero gap means the size search is still unresolved even if every eligible route was considered.

the sizing study generated 900 synthetic rings across five seeds (300 each of two, three and four hops) + a separate integer replay checked both directions and every input from zero through 2,048. accuracy below = the 746 rings with positive optimal profit, timings include all 900. [oracle and workload](benchmarks/compare_sizing.py) · [saved cases](results/comparison.json)

| sizing method | exact matches / 746 | share of total optimal profit | worst shortfall, raw units | time per ring |
| --- | ---: | ---: | ---: | ---: |
| raven | 744 | 99.996% | 1 | 42.35 µs |
| local golden-section implementation | 344 | 98.340% | 13 | 8.35 µs |
| continuous-peak rounding rule | 241 | 95.342% | 28 | 2.51 µs |

both misses were on four-hop rings. golden-section search was about five times faster, and the extra sizing work recovered another 1.66 percentage points of aggregate optimal profit on this synthetic workload. all three timings are local python implementations. [comparison harness](benchmarks/sizing_study.py) · [baseline timings](results/sizing-reference.json) · [golden-section reference](https://github.com/flashbots/simple-cyclic-arb/blob/main/src/arb.rs)

## benchmarks

to test whether 300 pools was enough, the same block was scanned with all 1,752 priceable pools = eligible routes went from 736 to 31,346 (about 43x) + median scan time from 10.58 ms to 2.53 s (about 239x).

| claim tested | workload | metrics | what it does not show |
| --- | --- | --- | --- |
| retained-pool cutoff: coverage versus scan cost | [300 versus 1,752 pools; block 26,573,667; up to 4 hops; 1 weth cap](results/pool-count/REPORT.md) | [eligible routes, gross-positive quotes, scan times, depth cutoff](results/pool-count/REPORT.md) | [execution validity, whole-factory coverage, sustained performance, optimal cutoff](results/pool-count/REPORT.md) |

| metric | [300 pools](results/pool-count/300/scan.json) | [1,752 pools](results/pool-count/1752/scan.json) |
| --- | ---: | ---: |
| eligible routes | [736](results/pool-count/measurement.json) | [31,346](results/pool-count/measurement.json) |
| gross-positive routes | [31](results/pool-count/300/scan.json) | [8,028](results/pool-count/1752/scan.json) |
| median scan time, ms | [10.575](results/pool-count/measurement.json) | [2,527.956792](results/pool-count/measurement.json) |
| scan time range, ms | [10.306875–12.846667](results/pool-count/measurement.json) | [2,503.005458–2,579.328917](results/pool-count/measurement.json) |
| last-kept estimated pool depth, weth | [0.229052541604129883](results/pool-count/REPORT.md) | [0](results/pool-count/REPORT.md) |

### performance as the market grows

the scaling experiment uses nested synthetic graphs = a starting-token hub, neighbouring token pairs, occasional parallel pools + one planted discrepancy, with larger workloads extending the smaller ones for the same seed. each method gets a warm-up, timed order alternates + every returned opportunity is checked against the reference outside the timer. measured work = graph construction, search, sizing and sorting, while pool generation, rpc and disk access are excluded.

| pools | eligible directed cycles | reference median | pruned median |
| ---: | ---: | ---: | ---: |
| 100 | 124 | 0.259 ms | 0.205 ms |
| 300 | 384 | 0.713 ms | 0.540 ms |
| 1,000 | 1,288 | 2.205 ms | 1.627 ms |
| 3,000 | 3,878 | 6.784 ms | 5.187 ms |

the saved run = three hops, seed 2026 and 31 timed solves per method and size on arm64 macos with python 3.11.16. pruning saves about 26% at 1,000 pools. eligible cycles grow roughly linearly in this particular construction, so the table doesnt prove general linear complexity. [benchmark implementation](raven/bench.py) · [all samples](results/benchmark.json)

a separate three-hop study across five seeds + 11 timed solves per seed shows the density effect = pruning cut median time from 2.39 to 1.82 ms on a sparse 1,000-pool graph but only from 111.28 to 101.30 ms on a dense 1,035-pool graph, so similar pool counts can cost very differently. these use a different sampling protocol from the table so they shouldnt be combined into one series. [workloads and timing code](benchmarks/compare_sizing.py) · [saved throughput results](results/comparison.json)

## results

the 1,752-pool scan predicted a return of about 40x through a pool ranked 775th with almost no estimated liquidity, while about a quarter of routes looked profitable. this got treated as a suspected model artefact, not real profit = a return like that in a finalised block needed checking + transfer taxes or tokens you cant sell can break the model assumptions, and [mclaughlin et al.](https://www.usenix.org/system/files/usenixsecurity23-mclaughlin.pdf) also account for fee-on-transfer tokens. a local mainnet fork was tried but publicnode needed a personal archive token + drpc rate-limited the fork, so neither route was executed and the predicted return wasnt counted as profit.

- catalog: [1,752 pools](results/pool-count/1752/scan.json).
- winning token path: [weth → `0x86fadb80d8d2cff3c3680819e4da99c10232ba0f` → `0x4d13d624a87baa278733c068a174412afa9ca6c8` → weth](results/pool-count/1752/scan.json).
- input: [0.015294157429340038 weth](results/pool-count/REPORT.md).
- predicted output: [0.614780875897791337 weth](results/pool-count/REPORT.md).
- predicted return multiple, output / input: [40.197107×, calculated from `amount_out / amount_in`](results/pool-count/1752/scan.json); not the profit / input multiple.
- hop count: [3](results/pool-count/REPORT.md).
- middle pool: [`0x8a982c9430c5ba14f3ecfa4a910704d0ab474d04`; depth rank 775; estimated depth 0.000467536468530481 weth](results/pool-count/REPORT.md).
- gross-positive share: [8,028](results/pool-count/1752/scan.json) / [31,346 eligible routes](results/pool-count/measurement.json) = [25.6109%, calculated](results/pool-count/REPORT.md).
- execution: [NOT execution validated; neither winning route executed](results/pool-count/execution-check/REPORT.md).

## what repeated snapshots can reuse

`replay --method order` builds a structural route catalog + a pool-to-route dependency index, caching evaluations for an exact input cap including marginal-rate rejections. unchanged routes keep their answers when reserves change + affected routes get refreshed when queried. routes that are unprofitable today stay indexed since they can become profitable later, and a topology change rebuilds the catalog. [index implementation](raven/path_index.py) [path-indexing reference](https://doi.org/10.1145/3802097)

for a cached full ranking the automatic policy keeps unaffected evaluations unless every route is affected, and without a current full ranking it keeps the existing two-thirds invalidation threshold. counting changed pools isnt enough = four heavily used pools touched 424 of 736 routes while four lightly used pools touched 70, in controlled changes built from the same recorded endpoints.

| observed transition | affected routes | warm update and ranking | fresh pruned ranking |
| --- | ---: | ---: | ---: |
| 43 pools changed across 64 blocks | 698 / 736 | 9.18 ms | 8.96 ms |
| one pool changed between adjacent blocks | 80 / 736 | 2.76 ms | 38.00 ms |

in the first transition keeping 38 evaluations saved only three sizing calls + the fresh scan was slightly faster, so reusing the cache isnt automatically better. the adjacent-block update reused 656 evaluations + needed sizing for only six affected routes = warm update 13.77 times faster, but building and querying the first-block index cost a separate 39.44 ms. avoided evaluations and avoided sizing calls are different measures of work.

the earlier study used 15 timed trials per method and the adjacent study used 16, with each ranking checked against fresh unpruned enumeration. setup, rpc, disk and verification were outside the update timings. [cache study](benchmarks/cache_updates.py) · [cache results](results/cache-updates.json) · [adjacent replay](benchmarks/live_replay.py)

## alternatives

the optional implementations answer different questions = `prime` and `prime-index` keep full structural route coverage through expanded shortcuts, while `rich` and `pipeline` sample candidates and can miss profitable routes + sampled reports dont give a global profit certificate. `top` uses bounds to skip sizing candidates that cant beat its current winners, and `deadlines` measures verified profit reached by elapsed time. [method dispatch](raven/research.py) · [comparison harness](benchmarks/research_cycles.py) · [saved comparisons](results/research-cycles.json) [prime](https://arxiv.org/html/2603.08337v1) · [rich](https://www.vldb.org/pvldb/vol18/p4081-luo.pdf)

the default pruning rule shares an idea with vehicle routing = if even the best way home loses money the branch gets dropped. a separate best-first prototype tested a stronger cutoff against the best trade already found + a molecular-dynamics prototype put buffers around pool reserves to reuse a profit ceiling between blocks, though its end-to-end saving is still unmeasured. [vehicle routing](https://doi.org/10.1002/net.20212) · [molecular dynamics](https://doi.org/10.1016/0010-4655(90)90007-N)

reproduction commands are in the [README](README.md), and assistance and development responsibilities are in [AI_USAGE.md](AI_USAGE.md).

## limitations and next steps

token-safety filtering is now the top next step = widening the pool universe added a lot more computation + a lot of suspect routes, so quotes need checking against real token behaviour before calling them profit.

1. [token-safety filtering](results/pool-count/execution-check/REPORT.md)

2. consecutive-block replay: setup cost, reuse and opportunity lifetime.

the model assumes standard transfers + constant-product v2 pools, so transfer taxes, rebasing, financing, competing transactions and changes before execution are outside it. [execution-check status](results/pool-count/execution-check/REPORT.md)

i spent approximately 15 hours on this challenge.
