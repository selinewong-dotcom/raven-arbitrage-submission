# Integer trade sizing on Uniswap V2 cycles

Raven matched the maximum attainable gross profit on 744 of 746 profitable synthetic rings. On the two misses, both four-hop rings, it fell short by one unit of the starting token. The Flashbots golden-section reference matched the optimum on 344 rings, and the continuous sizing rule adapted from Wang et al. matched it on 241. Raven took about five times as long as the golden-section method to size a ring in Python.

![Exact optimum recovery by hop count and median Python sizing time per ring](sizing-comparison.png)

**Figure 1.** Panel A compares each method with exhaustive integer search on the same profitable rings. Panel B includes all 900 rings. Each marker is the median of five seed-level timings, and each line spans their observed range. Each seed timing is the median of nine warmed batches of 180 rings. The timer covers sizing both directions with routes already prepared. Method order rotates between batches.

| Sizing method | Exact matches / 746 | Share of total optimal gross profit | Worst shortfall, raw units | Time per ring |
|---|---:|---:|---:|---:|
| Raven | 744 (99.7%) | 99.996% | 1 | 42.35 µs |
| Flashbots golden section | 344 (46.1%) | 98.340% | 13 | 8.35 µs |
| Wang et al. closed form | 241 (32.3%) | 95.342% | 28 | 2.51 µs |
| Exhaustive integer search | 746 (100%) | 100% | 0 | — |

The gap between exact matches and profit share matters. The Flashbots rule missed the optimum on 402 rings yet recovered 98.34% of the available gross profit. Raven improved on it in 400 paired cases and tied it in the other 346. Moving from golden-section search to Raven recovered another 1.66 percentage points of aggregate optimal profit.

### Experimental design

Five fixed seeds (2026–2030) generated 300 rings each of two, three and four hops, for 900 rings total. All methods used the same reserves, a 0.30% pool fee, integer rounding at every hop, and an input cap of 2,048 raw units. Exhaustive search checked both directions and every integer input from zero through the cap. Accuracy excludes the 154 rings whose best possible profit was zero. Profit share divides summed method profit by summed optimal profit (52,895 raw units).

The Wang baseline tests the two integers adjacent to the continuous optimum, clips them to the input budget, and replays the swaps. The Flashbots baseline reproduces the project's integer golden-section update and its example setting of 60 iterations, with the shared input cap. Timings cover local Python implementations on arm64 macOS with Python 3.11.16. The upstream Flashbots implementation is Rust. [Wang et al., WWW 2022](https://arxiv.org/abs/2105.02784) · [Flashbots sizing implementation](https://github.com/flashbots/simple-cyclic-arb/blob/main/src/arb.rs) · [Flashbots example configuration](https://github.com/flashbots/simple-cyclic-arb/blob/main/config.example.toml)

### Whole-graph scan time

![Raven scan latency with and without pruning on sparse and dense pool graphs](scan-latency.png)

**Figure 2.** On sparse graphs, pruning reduced median scan time from 2.39 to 1.82 ms at 1,000 pools (24%) and from 6.96 to 5.37 ms at 3,000 pools (23%). On the dense 1,035-pool graph it reduced the median from 111.28 to 101.30 ms (9%). Each workload includes five seeds and 11 timed solves per seed per mode, with a three-hop limit. Both modes returned identical opportunities. This experiment measures Raven's own pruning contribution.

### Scope and reproduction

Small synthetic reserves expose the effect of rounding. The six-pool Ethereum replay at block 23,275,492 had zero attainable gross profit. The planned 1,000-block archive sample is absent. Ranking production searchers or estimating realized net profit would require matched historical opportunities, execution costs and native end-to-end timing.

Run `python3 -m benchmarks.sizing_study` and then `python3 -m benchmarks.plot_results` from the repository root with Matplotlib installed. The first command checks both Raven and continuous-rule profits against the saved cases before writing the Flashbots results and fresh local timings. [Original cases and scan timings](comparison.json) · [Flashbots outcomes and sizing timings](sizing-reference.json)
