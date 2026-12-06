Seline Wongso
<selinewongso@gmail.com>

the rust cli discovers pools on ethereum and records their reserves.
the solver searches round trips of two to four swaps with a starting budget of up to 1 weth. it ranks each trade by the weth returned minus the weth spent, after exchange fees, price impact and rounding.

## capture ethereum reserves and scan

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

[docs/WRITEUP.md](docs/WRITEUP.md)
