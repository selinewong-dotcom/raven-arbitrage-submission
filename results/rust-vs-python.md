# Rust and Python reserve capture

At Ethereum block 26,553,595, the former Python catalog capture reproduced the Rust snapshot for all 300 pools. Python independently confirmed each pool through its factory and fetched both reserves at the same block hash. Token addresses came from the shared catalog.

![Six reserve-refresh measurements for Rust and Python](capture-latency.png)

| Known-pool reserve refresh | Rust M1 | Original Python reader |
|---|---:|---:|
| Median elapsed | 0.367 s | 13.833 s |
| Observed range | 0.332–0.443 s | 0.932–18.676 s |
| Logical HTTP batches per refresh | 3 | 30 |
| Reserve values matching the snapshot | 600/600 | 600/600 |

The benchmark refreshed an identical list of 300 pools at the same canonical hash via ethereum-rpc.publicnode.com. It warmed each reader once and alternated their order over six timed runs each. Timing includes building, sending and decoding reserve calls. Rust used its release-mode Multicall implementation in batches of 100. Python used its existing RPC and ABI readers in batches of ten with four workers, as in its capture pipeline. Any Python retry delays are included in elapsed time. The 37.7× ratio of medians measures these request strategies and this public endpoint together. The Python samples varied by a factor of 20.

**Discovery.** Rust examined the first 1,000 factory entries on each exchange and selected 300 of the 1,752 priceable pools in 9.739 s. Python refreshed and factory-checked the 300 supplied catalog entries in a single 2.742 s run before the timing series. Its usual discovery service, GeckoTerminal, returned HTTP 429. An end-to-end speed ratio or comparison of pools selected by the two discovery methods therefore remains open.

**Arbitrage.** On Rust's snapshot, both modes of the original Python solver returned the same report. With up to three hops and a 1 WETH input cap, it found 16 positive modeled routes. The best gross gain was 0.00000485758452282 WETH and equalled the solver's upper bound. Gas and execution are outside this calculation. Rust M1 implements capture only.

**Reproduction.** The original two-reader harness is preserved at commit `8003da7`. To rerun it, use that revision with an archive endpoint. On the current branch, run `python3 -m benchmarks.plot_capture` to redraw the figure from the saved measurements. [Original harness](https://github.com/selinewong-dotcom/raven-arbitrage-submission/blob/8003da7/benchmarks/compare_capture.py) · [Raw observations](capture-comparison.json) · [Frozen snapshot](../data/snapshot_26553595.bin)
