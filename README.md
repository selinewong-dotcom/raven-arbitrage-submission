Seline Wongso
<selinewongso@gmail.com>

scan ethereum pool reserves for profitable multi-hop round trips, size each trade exactly + check whether it survives gas.

main finding: ranking routes by sized profit picked a route earning 2.21x the profit of the best-rate route, but no route covered gas under the assumed gas model. full details in the [write-up](WRITEUP.md), see [mainnet finding](WRITEUP.md#mainnet-finding), [benchmarks](WRITEUP.md#benchmarks) + [limitations](WRITEUP.md#limitations-and-next-steps). ai usage is in [AI_USAGE.md](AI_USAGE.md).

## scan a saved snapshot (python only, no setup)

```sh
python3 -m raven scan data/replay/catalog_26553595.json --start 0xc02aaa39b223fe8d0a0e5c4f27ead9083c756cc2 --max-input 1000000000000000000 --max-hops 4
```

## capture fresh reserves (needs rust + RPC_URL)

```sh
cargo build --release --locked
RPC_URL=<your mainnet endpoint> target/release/raven-snapshot snapshot --pools 300
```

## run the tests

python 3.9+, standard library only.

```sh
python3 -m unittest discover -s tests -v
cargo test --locked
```

## repo map

- `src/` = rust capture, pinned to one block hash
- `raven/` = python solver: search, pruning, exact sizing, caching
- `tests/` = one test file per module
- `benchmarks/` = scripts that produce everything in `results/`
- `data/` = saved snapshots so it all runs offline
