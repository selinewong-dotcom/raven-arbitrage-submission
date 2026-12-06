# pool-count measurement

## pinned state and factory coverage

- ethereum mainnet block: **26,573,667** (`0x1957b63`).
- block hash: `0x09459499270e017b48a84cab915a46b1f6420703ca3aa1ef6c5a5a70370105b4`.
- provider: `https://ethereum-rpc.publicnode.com`.
- the block was returned by a `finalized` query when selected. the saved header was subsequently requested by its explicit number.
- direct `eth_call` requests used `allPairsLength()` selector `0x574f2ba3`, pinned with `blockHash` and `requireCanonical: true`. response ids 2 and 3 are uniswap and sushiswap respectively; id 1 is the header.

| factory | address | registered pairs | entries examined | share of registered pairs |
| --- | --- | ---: | ---: | ---: |
| uniswap v2 | `0x5c69bee701ef814a2b6a3edd4b1652cb9cc5aa6f` | 529,364 | 1,000 | 0.188906% |
| sushiswap v2 | `0xc0aee478e3658e2610c5f7a4a2e1777ce9e4f2ac` | 4,845 | 1,000 | 20.639835% |

these are the first 1,000 indices of each factory, not random samples, liquidity shares or shares of active pools. the direct counts agree with both collector summaries. [raw factory responses and header](factory-rpc.json)

both captures examined 2,000 entries: 21 were empty, 227 unpriced and none unreadable, leaving **1,752 priceable candidates**. thus `--pools 1752` did retain all priceable candidates at this block, but not all pools in either factory. the 300-pool subset retains 17.1233% of those priceable candidates. [large capture summary](1752/snapshot_26573667.json) · [small capture summary](300/snapshot_26573667.json)

## matched scan results

both scans use `pruned`, a four-hop maximum, weth as the starting token and an input cap of `1000000000000000000` raw units, equal to one weth. eligible routes count all structural directed cycles before marginal-rate screening. gross-positive routes mean routes with a concrete positive quote from the existing bounded integer sizer.

| measurement | 300 pools | 1,752 pools |
| --- | ---: | ---: |
| estimated weth depth of last kept pool | 0.229052541604129883 | 0 |
| eligible directed routes | 736 | 31,346 |
| routes with verified positive gross quote | 31 | 8,028 |
| highest verified gross profit, weth | 0.000014169415646002 | 0.599486718468451299 |
| winning input, weth | 0.002453770954581723 | 0.015294157429340038 |
| winning output, weth | 0.002467940370227725 | 0.614780875897791337 |
| global profit ceiling minus winning profit, wei | 1 | 0 |
| median scan time, ms | 10.575 | 2,527.956792 |
| observed scan time range, ms | 10.306875–12.846667 | 2,503.005458–2,579.328917 |

[300-pool scan](300/scan.json) · [1,752-pool scan](1752/scan.json) · [timing samples and ranked depths](measurement.json)

the zero bound gap for the larger catalog certifies its maximum profit under the scanner's model and query constraints, not an executable trading return. the smaller catalog retains a one-wei sizing gap. counts describe verified positive quotes rather than an independently exhaustive search over every integer input.

### exact winning routes

token addresses are used deliberately; token symbols were not fetched or independently validated in this measurement.

**300 pools**, in swap order:

```text
0xc02aaa39b223fe8d0a0e5c4f27ead9083c756cc2
→ 0x0bc529c00c6401aef6d220be8c6ea1667f6ad93e
→ 0xbcda9e0658f4eecf56a0bd099e6dbc0c91f6a8c2
→ 0x7fc66500c84a76ad7e9c93437bfc5ac33e2ddae9
→ 0xc02aaa39b223fe8d0a0e5c4f27ead9083c756cc2
```

pool sequence:

```text
0x088ee5007c98a9677165d78dd2109ae4a3d04d0c
0x41ca2d9cf874af557b0d75fa9c78f0131c7f345c
0x6c2134dc2ed7e086be2ab6c12916f66c3704b137
0xd75ea151a61d06868e31f8988d28dfe5e9df57b4
```

**1,752 pools**, in swap order:

```text
0xc02aaa39b223fe8d0a0e5c4f27ead9083c756cc2
→ 0x86fadb80d8d2cff3c3680819e4da99c10232ba0f
→ 0x4d13d624a87baa278733c068a174412afa9ca6c8
→ 0xc02aaa39b223fe8d0a0e5c4f27ead9083c756cc2
```

pool sequence and ranks within the full priceable catalog:

| swap | pool | depth rank |
| ---: | --- | ---: |
| 1 | `0x3b0f0fe3be830826d833a67cd1d7c80edf3fb49b` | 215 |
| 2 | `0x8a982c9430c5ba14f3ecfa4a910704d0ab474d04` | 775 |
| 3 | `0x231f3381d10478bfc2ca552195b9d8b15968b60c` | 93 |

the middle pool's estimated depth is 0.000467536468530481 weth. the last-kept pool is `0x7b98e476de2c50b6fa284dbd410dd516f9a72b30` in the 300-pool capture and `0xf0532f232f00d6b59a49337949d366fb2a5791c4` in the larger capture.

## depth calculation and checks

depth reproduces the [collector ranking rule](../../src/data/discovery.rs): a direct weth pool uses its weth-side reserve. other pools use the smaller reserve value after conversion through each token's deepest direct weth pool in the sampled market. conversion uses integer arithmetic. this is not total value locked or a reliable executable liquidation price. a priceable, nonempty pool can receive zero depth after integer truncation.

depths were reconstructed from the full retained candidate set, not recalculated using only the top 300. all sampled nonempty direct weth pools are priceable and therefore present in that full set. the reconstructed depths were checked to be nonincreasing in capture order. the independently captured 300-pool catalog was checked to equal the first 300 pools of the larger catalog, including reserves and identities. both captured hashes agree.

## timing protocol and evidence limits

measurements used python 3.14.6 on this arm64 macos machine; the exact platform string is in [measurement.json](measurement.json). each catalog received one untimed warm-up and seven timed calls to `compare_rankings(..., max_hops=4)` with pruning enabled, alternating catalog order. timings were sequential after both captures completed. they include graph construction, return-rate preparation, search, sizing and sorting. rpc, file reads, eligible-route counting and result-equality validation are excluded. each timed answer matched its warmed answer. this is not an independent verification of the sizing algorithm.

the larger capture took 9.061 s and 97 rpc requests; the smaller took 7.947 s and 87 requests. captures overlapped in wall time, so these single acquisition observations are not a controlled capture-speed benchmark. offline scan timings did not overlap.

all profits exclude gas, financing, transfer taxes and intervening market changes. no router validation, token-behaviour audit or transaction execution was performed for these new winners. the large modeled quote should not be described as available trading profit. this single snapshot establishes a coverage/compute trade-off, not a recommended universal cutoff, sustained performance estimate or a guarantee about unsampled pools.

## reproduction

run from the repository root with an endpoint capable of reading this historical block. the commands read chain state only. the commands below use a temporary directory for the new captures.

```sh
run_dir=$(mktemp -d)
RPC_URL=https://ethereum-rpc.publicnode.com target/release/raven-snapshot snapshot --block 26573667 --pools 1752 --per-factory 1000 --output "$run_dir/1752"
RPC_URL=https://ethereum-rpc.publicnode.com target/release/raven-snapshot snapshot --block 26573667 --pools 300 --per-factory 1000 --output "$run_dir/300"
target/release/raven-snapshot export "$run_dir/1752/snapshot_26573667.bin" > "$run_dir/1752/pools.json"
target/release/raven-snapshot export "$run_dir/300/snapshot_26573667.bin" > "$run_dir/300/pools.json"
python3 -m raven scan "$run_dir/1752/pools.json" --start 0xc02aaa39b223fe8d0a0e5c4f27ead9083c756cc2 --max-hops 4 --max-input 1000000000000000000 --method pruned --json
python3 -m raven scan "$run_dir/300/pools.json" --start 0xc02aaa39b223fe8d0a0e5c4f27ead9083c756cc2 --max-hops 4 --max-input 1000000000000000000 --method pruned --json
```

the CLI commands reproduce rankings, not the in-memory timing protocol described above. original binary snapshots and portable catalogs are saved alongside each scan.
