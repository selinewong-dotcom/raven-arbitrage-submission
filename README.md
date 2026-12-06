Seline Wongso
<selinewongso@gmail.com>

scan saved ethereum pool reserves for profitable round trips. [algorithm and benchmark results](WRITEUP.md)

## scan a saved snapshot

no rust build needed; run from the repository root with python 3.9 or later.

```sh
python3 -m raven scan data/replay/catalog_26553595.json --start 0xc02aaa39b223fe8d0a0e5c4f27ead9083c756cc2 --max-input 1000000000000000000 --max-hops 4
```

### export a binary snapshot with rust

```sh
cargo build --release --locked
market_dir=$(mktemp -d)
WETH=0xc02aaa39b223fe8d0a0e5c4f27ead9083c756cc2
target/release/raven-snapshot export data/snapshot_26553595.bin > "$market_dir/pools.json"
python3 -m raven scan "$market_dir/pools.json" --start "$WETH" --max-input 1000000000000000000 --max-hops 4 --json
```

## try the marble experiment

from this directory, run these commands with python 3.9 or later. all dependencies are in the standard library.

```sh
python3 -m raven demo
python3 -m unittest discover -s tests -v
```

`cargo test --locked`
