# Ethereum mainnet replay, 4 December 2026

Can choosing the trade size change which route wins? Across two consecutive Ethereum blocks, sizing every eligible WETH round trip found a route quoting **2.21 times** the gross profit of the route with the best marginal rate. Both exchanges' routers reproduced the winning quote exactly. **Zero routes covered estimated gas** under the project's existing cost model.

## Market capture

Rust connected to Ethereum mainnet through `ethereum-rpc.publicnode.com`. The first capture selected the latest finalized block. The second selected the next height and reused the same pool addresses. The second block's parent hash matches the first block's hash. At the 20:34 UTC check, the provider still listed the first block as the finalized head. The Ethereum timestamps are 12 seconds apart. Both states were read around 20:33 to 20:34 UTC, after the blocks were produced. [Block headers and finality observations](headers.json)

| Measurement | Block 26,559,139 | Block 26,559,140 |
| --- | ---: | ---: |
| Block timestamp, UTC | 20:19:35 | 20:19:47 |
| Pool acquisition | Factory discovery | Fixed-catalog refresh |
| Pools examined / retained | 2,000 / 300 | 300 / 300 |
| Unique tokens | 254 | 254 |
| RPC requests | 87 | 12 |
| Capture duration | 13.795 s | 4.998 s |
| Block base fee, gwei per gas | 2.731607040 | 2.715859941 |

Discovery examined the first 1,000 factory entries on each of Uniswap V2 and SushiSwap V2. Of these, 21 were empty and 227 could not be priced in WETH. The collector ranked the remaining 1,752 by estimated WETH depth. Results apply to the selected 300 pools. Two tokens lacked display decimals, so the solver used raw token units throughout. Capture timings include RPC and represent one observation per mode. [Discovery summary](snapshot_26559139.json) · [Refresh summary](snapshot_26559140.json)

## Best advertised rate versus best sized quote

The search allowed up to four swaps and at most one WETH as input. Of the 736 eligible directed round trips, the same 137 returned a positive gross quote at both blocks. The winning route was **WETH → MKR → sil → USDT → WETH**, using Uniswap, SushiSwap, SushiSwap, then Uniswap.

| Selection rule | Marginal return after pool fees | Input, WETH | Gross profit at that input, WETH |
| --- | ---: | ---: | ---: |
| Highest marginal rate, then size that route | 5.5949% | 0.010255822411161648 | 0.000283010726647499 |
| Size all eligible routes and rank their verified profits | 3.9688% | 0.031777232572435449 | 0.000624444723985381 |

The higher rate applied to a very small trade. The second route could take about three times as much WETH at its chosen size and return more total profit. Its final output was 0.032401677296420830 WETH. Eight read-only router calls, four per block, agreed with every hop to the smallest token unit. The solver's upper bound on gross profit across every eligible route was just 29,020 wei above this quote. These were two observations of the same quote. [Routes, integer outputs and upper bounds](solver-replay.json) · [Router addresses, call parameters and responses](router-quotes.json)

## Would the trade pay for gas?

The historical benchmark assumes 60,000 gas plus 85,000 per swap and adds a 1 gwei tip to the observed base fee. A four-swap trade then uses 400,000 gas. Its gross profit could cover an all-in price of **1.5611 gwei per gas**, below the base fee alone at either block. WETH profit and ETH gas are compared at 1:1. [Gas model](../../benchmarks/compare_raven.py) · [Observed base fees](headers.json)

| Winner at each block | Estimated gas cost, ETH | Estimated profit after gas, ETH equivalent |
| --- | ---: | ---: |
| 26,559,139 | 0.001492642816000000 | −0.000868198092014619 |
| 26,559,140 | 0.001486343976400000 | −0.000861899252414619 |

Even a two-swap route would cost at least 0.000854647786430000 ETH in the cheaper block under these assumptions. That exceeds the global gross-profit upper bound of 0.000624444724014401 WETH, ruling out a positive modeled net return anywhere in the catalog. The router reads verify prices. Gas consumption, token transfers, transaction inclusion and realized profit were unmeasured. The run submitted no transaction.

## What did the index save?

Only one of the 300 pools changed reserves. It appeared on 80 of the 736 routes. The index reused 656 cached route evaluations, rechecked 80 and ran trade sizing for six. Its complete second-block ranking and profit bounds matched a fresh exhaustive scan.

| Offline solver operation | Median | Observed range |
| --- | ---: | ---: |
| Build the index and rank the first block | 39.44 ms | 38.97–44.75 ms |
| Rank the second block from scratch with pruning | 38.00 ms | 37.83–39.27 ms |
| Update the existing index and rank the second block | 2.76 ms | 2.70–3.34 ms |

The warm update was 13.77 times faster on this single transition. The benchmark alternated method order, discarded one warm-up per method and timed 16 in-memory trials per method on arm64 macOS with Python 3.11.16. RPC, disk I/O and result verification were outside the timer. The index's first-block setup is reported separately. An earlier 43-pool change made the fresh scan slightly faster, illustrating how the result depends on which routes an update touches. [Raw timings](solver-replay.json) · [Earlier cache experiment](../cache-updates.md)

## Reproduce the search offline

Run from the repository root. These commands export both recorded markets and regenerate the ranking, upper bounds and timings. The timings will vary by machine.

```sh
cargo build --release --locked
run=results/live-mainnet-2026-12-04
replay_dir=$(mktemp -d)
target/release/raven-snapshot export "$run/snapshot_26559139.bin" > "$replay_dir/26559139.json"
target/release/raven-snapshot export "$run/snapshot_26559140.bin" > "$replay_dir/26559140.json"
python3 -m benchmarks.live_replay "$replay_dir/26559139.json" "$replay_dir/26559140.json" --repeats 16 --output "$replay_dir/solver-replay.json"
```

The two binary files contain the original reserves. The adjacent snapshot JSON files summarize collector activity. The replay runs entirely from those reserves. For a new capture, set `RPC_URL` and run the Rust snapshot command in the design guide. [First native snapshot](snapshot_26559139.bin) · [Second native snapshot](snapshot_26559140.bin) · [Replay harness](../../benchmarks/live_replay.py) · [Live capture commands](../../docs/design-choices.md#live-capture-and-offline-replay)
