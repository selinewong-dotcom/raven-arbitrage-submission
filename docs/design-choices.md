# How Raven finds a trade

Raven asks how much extra WETH a round trip could return if every swap saw the reserves recorded at one Ethereum block. Rust collects the market. Python searches it offline. A result identifies the pools, the amount to put in and the amount the model says would come back.

## 1. Which pools belong in the market?

Rust reads the Uniswap V2 and SushiSwap V2 factories. By default it checks the first 1,000 pair indices from each exchange and keeps up to 300 pools ranked by estimated WETH depth. Every reserve read uses the same block hash. Each pool keeps its own address because buying on one exchange and selling on another can form a two-swap opportunity even when both pools trade the same two tokens.

A fixed catalog makes repeated captures directly comparable. Enumerating every factory entry increases coverage and RPC work. For a specific start token, the optional route filter skips reserve reads for pairs that cannot participate in a round trip within the chosen hop limit. [Capture options](../README.md#capture-ethereum-reserves-and-scan)

## 2. How much work should a new snapshot invalidate?

For replay, Raven records which routes use each pool. With a full ranking already cached, only routes touching changed pools need new quotes. A topology change rebuilds the index. Four heavily used pools touched 424 of 736 routes in a controlled experiment. Four lightly used pools touched 70. Counting changed pools alone hides this difference.

On a subsequent live capture, one pool changed across adjacent blocks. Updating the index took 2.76 ms versus 38.00 ms for a fresh scan, with identical results. [Live replay](../results/live-mainnet-2026-12-04/README.md#what-did-the-index-save)

Starting from scratch remains useful. Across the two original Ethereum snapshots, 43 pools changed. Reusing 38 quotes saved three trade-sizing calls. A fresh pruned scan took 8.96 ms, slightly quicker than the 9.18 ms indexed replay. [Cache experiment](../results/cache-updates.md)

## 3. Which loops deserve a quote?

The default single scan follows each possible two- to four-swap loop using depth-first search. At each step it asks whether the best possible exchange rate back to WETH could still break even. If that optimistic bound already loses, every completion of the partial path can be skipped. This preserves coverage of eligible profitable routes.

Exhaustive search provides the reference answer. RICH-style colour sampling can answer sooner on dense graphs, with a risk of missing profitable loops. On one dense synthetic graph it took 54 ms against 344 ms for the reference and found 195 of 1,095 verified profitable routes. PRIME-style shortcuts offer a complete alternative by expanding each shortcut back into its original pools. [Search methods and benchmarks](research-cycles.md)

## 4. How much should the first swap spend?

A larger trade moves the pool price, and each swap rounds its output down to a whole unit of the receiving token. Raven tries every integer input for caps up to 64 raw units. At larger caps it starts near the peak of the smooth profit curve, probes where rounded output changes, then refines the most promising intervals. The remaining upper bound shows how much profit could still be missing.

Golden-section search is a faster alternative. On 746 profitable synthetic markets Raven reached the exhaustive optimum 744 times versus 344 for the local golden-section implementation. Raven took about five times as long and recovered an extra 1.66 percentage points of aggregate optimal gross profit. [Sizing study](../results/README.md)

## 5. What does the winner earn?

Raven ranks routes by final output minus starting input, after pool fees, price impact and rounding. A replayable positive quote establishes a gross profit at that input. On a complete route search, equality with the global upper bound also certifies the maximum under the model.

Ranking trades after gas would answer a further question. At block 26,553,595 the best verified four-hop quote was 0.000011558056192441 WETH. Under the historical benchmark's assumption of 400,000 gas for four swaps, that profit could pay about 0.029 gwei per gas. A 1 gwei tip would already exceed it. This is a cost scenario for a recorded market. [Gross quote](research-cycles.md#results-from-the-saved-run) · [Gas assumptions](../benchmarks/compare_raven.py)

## Live capture and offline replay

Set `RPC_URL` to an Ethereum mainnet HTTP endpoint for the first command that contacts the chain, `snapshot`. Run the following from the repository root. A fresh temporary directory holds one capture, so the wildcard selects that capture alone.

```sh
capture_dir=$(mktemp -d)
cargo run --locked --release -- snapshot --pools 300 --output "$capture_dir"
cargo run --locked --release -- export "$capture_dir"/snapshot_*.bin > "$capture_dir/pools.json"
python3 -m raven scan "$capture_dir/pools.json" \
  --start 0xc02aaa39b223fe8d0a0e5c4f27ead9083c756cc2 \
  --max-input 1000000000000000000 --max-hops 4 --method pruned --json
```

The export and scan read local files. The previous Python capture command was retired when Rust gained fixed-catalog refresh and route filtering. For the current code as a ZIP, sign in to the private repository and choose **Code → Download ZIP** on `main`. [Submission repository](https://github.com/selinewong-dotcom/raven-arbitrage-submission)
