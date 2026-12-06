# Finding and sizing multi-hop arbitrage on Ethereum

*Working draft. The measurements below come from the recorded runs. The final four-hop scaling and reverse-pair experiments are pending.*

Given the balances of 300 liquidity pools at one Ethereum block, what sequence of swaps would return the most extra WETH, and how much WETH should go into the first swap? The solver searches round trips of two to four swaps with a starting budget of up to 1 WETH. It ranks each trade by the WETH returned minus the WETH spent, after exchange fees, price impact and rounding. Gas is assessed separately.

On two adjacent mainnet blocks, the route with the best exchange rate for a tiny trade quoted 0.00028301 WETH of gross profit at its chosen size. A route with a lower initial rate could absorb a larger trade and quoted 0.00062444 WETH, about 2.21 times as much. Neither block offered a route that covered estimated gas. These observations explain why the solver reports an input amount, an output amount and the assumptions behind the quote. [Mainnet replay and router checks](results/live-mainnet-2026-12-04/README.md)

## 1. Capture one market state

A pool holds two tokens. Its *reserves* are the amounts of each token it currently holds. The Rust collector reads Uniswap V2 and SushiSwap V2 on Ethereum. It pins the reserve reads to one block hash so every leg of a proposed trade uses balances that existed together. It can then revisit the same pool addresses at a later block. Python reads the saved reserves, which lets different search methods work on identical inputs.

The default discovery budget covers the first 1,000 pair entries at each exchange. On the December capture, 1,752 of those 2,000 entries were nonempty and could be valued in WETH. The collector retained the 300 highest-ranked pools within that sample, covering 254 tokens. This bounds the cost of discovery and makes the coverage explicit. A profitable route through an omitted pool is outside the search. [Collector and sampling options](README.md#capture-ethereum-reserves-and-scan) · [Discovery counts](results/live-mainnet-2026-12-04/snapshot_26559139.json)

## 2. Turn pools into routes

Tokens are the nodes of a graph. Each pool supplies two directed edges because either token can be the input. Two pools trading WETH and USDC keep separate identities. Buying USDC through Uniswap and selling it back through SushiSwap is a two-hop loop that would disappear if those pools were merged.

A fresh scan follows one path at a time, returning to WETH within the hop limit. Each intermediate token and pool is used at most once. That restriction lets every hop use the saved reserves of its pool. Revisiting a pool would require accounting for how the earlier swap changed its balances.

The reference search enumerates every eligible loop. The faster search asks, partway down a path, how good the remaining swaps could possibly be. It uses fee-adjusted rates for an infinitesimal trade and even allows repeated tokens in this optimistic estimate. If the path would still return at most the starting WETH, a real trade with price impact cannot do better. The search can skip all continuations of that path. [Route search](raven/solver.py) · [Route representation](raven/routes.py)

## 3. Choose the starting amount

A snapshot fixes the starting balances. The output still depends on the size of the proposed swap. Consider a fee-free pool holding 1 WETH and 3,000 USDC. Starting from that same state, 0.50 WETH buys 1,000 USDC, while 1 WETH buys 1,500 USDC. The extra half WETH buys only 500 more USDC. If those extra 500 USDC return less than half a WETH on the remaining hops, increasing the starting amount reduces profit.

The implementation uses the V2 swap formula with a 0.30% pool fee and rounds down to the smallest unit of the output token after every hop. A USDC rounding loss on one swap changes how much the next swap receives. That is why the final verification replays each hop in order. [Integer quote implementation](raven/solver.py) · [Uniswap V2 reference formula](https://github.com/Uniswap/v2-periphery/blob/master/contracts/libraries/UniswapV2Library.sol)

Trying every starting amount up to 1 WETH would mean checking up to 10¹⁸ integer inputs per route. The solver instead combines the hops into a smooth formula that keeps fees and carries fractional outputs forward. Its profit curve provides a starting point near the peak and a ceiling on attainable profit. For an interval of inputs, a second ceiling comes from the most the route could return at the largest input minus the least it could cost at the smallest input. If the tighter ceiling cannot beat an already verified profit, the solver discards that interval.

For caps up to 64 raw units, the solver checks every input. For larger caps it probes the peak, checks where rounded outputs change and allows up to 32 interval refinements. It returns the best quote found and the remaining upper bound. On 746 profitable synthetic loops with independently computed optima, it matched the optimum on 744 and missed by one raw unit on each of the other two. The local golden-section comparison matched 344 optima and ran about five times faster. This measures the accuracy gained for the extra sizing work. [Sizing method and comparison](results/README.md) · [Upper-bound calculation](raven/curve.py)

## 4. Recompute only what a new block can change

For repeated snapshots, the solver builds an index from each pool to the routes that use it. It remembers each route's answer at the requested input cap, including routes rejected before sizing. With a full ranking already cached, an update to one pool can leave hundreds of answers valid. A change to the set of pools or their token pairs rebuilds the index. A fresh pruned scan provides a baseline for the cost of starting over. [Index implementation](raven/path_index.py)

| Update on a 736-route catalog | Routes affected | Warm update and ranking | Fresh pruned ranking |
| --- | ---: | ---: | ---: |
| Four lightly used pools, controlled change | 70 | 0.84 ms | 4.90 ms |
| Four heavily used pools, controlled change | 424 | 5.65 ms | 7.64 ms |
| 43 changed pools, snapshots 64 blocks apart | 698 | 9.18 ms | 8.96 ms |
| One pool changed between adjacent blocks | 80 | 2.76 ms | 38.00 ms |

The first two rows substitute selected reserve changes from the same pair of snapshots. The last two use observed endpoint states. Each comparison times the complete in-memory ranking on the same target snapshot. The first three rows report medians over 15 runs per method and the fourth over 16. Capture, disk access and the first index build are outside these times. Building the index and ranking the first block of the adjacent pair took a separate 39.44 ms median. [Matched update study](results/cache-updates.md) · [Adjacent-block timings](results/live-mainnet-2026-12-04/solver-replay.json)

Counting changed pools alone hides most of the story. On the wide update, 38 route evaluations survived, but only three of those would have reached the expensive trade sizer. A fresh scan finished slightly sooner. On the adjacent update the index reused 656 evaluations, and only six of the 80 affected routes needed sizing. The two updates show why the value of caching depends on which work it saves.

The index adapts the idea of lazy path maintenance from ORDER to directed round trips. Its automatic policy chooses which cached quotes to keep. The fresh scan in the table is a separately measured alternative. [Research sources and adaptations](docs/research-cycles.md#research-sources)

## 5. Check what the winning quote means

At blocks 26,559,139 and 26,559,140, the best verified route was WETH → MKR → sil → USDT → WETH. It quoted 0.0324016773 WETH back for 0.0317772326 WETH in. Four read-only router calls at each block reproduced every hop to the smallest token unit. The global upper bound was 29,020 wei above the verified gain. The same quote appeared at both blocks, so counting it twice would overstate the opportunity. [Quoted amounts and bounds](results/live-mainnet-2026-12-04/solver-replay.json) · [Router responses](results/live-mainnet-2026-12-04/router-quotes.json)

Under the assumed 400,000 gas for four swaps, the winning quote could pay at most 1.56 gwei per gas. The observed base fee alone was above 2.71 gwei at both blocks. Even the modelled cost of a two-swap route exceeded the gross-profit upper bound for the catalog. No transaction was submitted. The simulation assumes standard V2 pools and token transfers, and the quotes cannot establish execution cost, inclusion or what a competing trade would have changed. [Gas assumptions and block data](results/live-mainnet-2026-12-04/README.md#would-the-trade-pay-for-gas)

## 6. Scaling and the final experiment

The recorded three-hop scaling run used progressively larger synthetic graphs, one fixed seed and 31 timed runs per method and size. The timer included graph construction, search, sizing and sorting. The faster search returned the same opportunities as the reference. [Raw scaling measurements](results/benchmark.json)

| Pools | Eligible directed loops | Reference median | Pruned median |
| ---: | ---: | ---: | ---: |
| 100 | 124 | 0.259 ms | 0.205 ms |
| 300 | 384 | 0.713 ms | 0.540 ms |
| 1,000 | 1,288 | 2.205 ms | 1.627 ms |
| 3,000 | 3,878 | 6.784 ms | 5.187 ms |

These graphs add relatively few loops per new pool. In a separate three-hop study, the pruned scan took a median of 1.82 ms on a sparse 1,000-pool graph and 101.30 ms on a dense 1,035-pool graph. Pool count is therefore useful alongside route count, graph shape and hop limit. [Sparse and dense comparison](results/README.md#whole-graph-scan-time)

**Final measurements pending.** The proposed change pairs each route with its exact reverse through the same pools. If the product of fee-free reserve ratios in one direction is $Q$, and the product of fee multipliers is $F$, the two marginal rates are $FQ$ and $F/Q$. Computing $Q$ once screens both directions. Each qualifying direction still needs its own integer quote. The current implementation screens each direction separately.

After the design is frozen, the final comparison will hold the input cap, four-hop limit, sizer and snapshots fixed. It will check the complete ranking against exhaustive route enumeration, then record the number of route checks, sizing calls and full-update latency for paired and unpaired replay. A separate four-hop scaling run will report pool and route counts together. The question is whether fewer marginal-rate calculations save enough time to improve the full ranking once cache maintenance and sizing are included.
