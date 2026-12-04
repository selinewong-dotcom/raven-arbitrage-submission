# AI contribution log

## Rust M1 — Ethereum pool snapshots

The student chose Rust and approved the data milestone. Codex wrote the snapshot CLI, contract config, discovery and ranking code, binary writer and offline checks. The Rust math and route-search milestones are pending student review.

Codex captured the [snapshot summary](../data/snapshot_26553531.json) and [binary](../data/snapshot_26553531.bin) on Ethereum mainnet using a public RPC. The first 1,000 factory indices on each exchange supplied the candidate set. The ranking uses WETH-side reserves for WETH pairs. For other pairs it values each reserve through the deepest direct WETH market in the sample and uses the smaller estimate. Two tokens returned no usable decimals. Raw reserve values are preserved.

The first fixture request at an old block received HTTP 403. Codex recorded a recent finalized block instead, verified the aggregate response against direct reads at that hash, and added a test against the saved USDC/WETH reserves.

From the repository root, run the offline checks with `cargo test --locked`. To take a fresh snapshot with `RPC_URL` set, run `cargo run --locked -- snapshot --pools 300`. Add `--block <number>` for historical state or `--per-factory <count>` to change the candidate budget. Use `--all-pairs` for full factory coverage. Use `--output <directory>` to compare captures of the same block.

## Rust M1 comparison with Python

Codex added the benchmark adapters and ran both readers on block 26,553,595. During validation, Codex corrected a list-versus-tuple assertion in the benchmark. The old catalog capture confirmed the 300 pools independently, and the original solver ran on the Rust data. The timing samples and default-discovery limitation are in the [comparison](../results/rust-vs-python.md).
