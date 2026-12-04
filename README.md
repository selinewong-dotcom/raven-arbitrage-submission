Seline Wongso
<selinewongso@gmail.com>

# Raven multi-hop arbitrage

Imagine six jars offering swaps between different colours of marbles. Each jar charges a fee, and its exchange rate gets worse as you take more of one colour out. You can visit several jars and finish with your original colour. Which loop gives you the most extra marbles, and how many should you start with?

This project models that question with Ethereum Uniswap V2 and SushiSwap V2 pools. The Rust snapshot tool and Python scanner let you record a market, replay it offline, and compare the best advertised exchange rate with the highest profit verified at a concrete trade size. All chain access is read-only.

## Try the marble experiment

From this directory, run these commands with Python 3.9 or later. All dependencies are in the standard library.

```sh
python3 -m raven demo
python3 -m unittest discover -s tests -v
```

The six-pool fixture contains two three-swap loops. Each pool charges 0.30%. Both loops share the same limit of 20,000 starting marbles. The advertised return is the mathematical rate for a trade approaching zero size, after fees.

| Route | Advertised return | One optimal input | Marbles returned | Extra marbles |
| --- | ---: | ---: | ---: | ---: |
| RED → BLUE → GREEN → RED | 23.88% | 378 | 420 | 42 |
| RED → GOLD → SILVER → RED | 9.01% | 15,000 | 15,651 | 651 |

The first loop moves the price so much that it can earn at most 42 extra marbles. The second loop has larger reserves and can absorb a bigger trade. Checking every integer input from 1 through 20,000 independently confirms both profit maxima. The example demonstrates a mechanism. Estimating how often it occurs on Ethereum requires observations from multiple independently selected blocks.

## Run the search on recorded Ethereum pools

The project includes two offline snapshots. Each contains the same 300 pools across 254 tokens. The second snapshot was taken 64 Ethereum blocks later. In that interval, 43 pools changed reserves.

```sh
WETH=0xc02aaa39b223fe8d0a0e5c4f27ead9083c756cc2
FIRST=data/replay/catalog_26553531.json
SECOND=data/replay/catalog_26553595.json
python3 -m raven scan "$FIRST" --start "$WETH" --max-input 1000000000000000000 --max-hops 4 --method pruned --json
python3 -m raven replay "$FIRST" "$SECOND" --start "$WETH" --max-input 1000000000000000000 --max-hops 4 --method order
```

The first command searches for WETH round trips of up to four swaps using at most one WETH. The second reports what changes when the market moves and which route evaluations the index can reuse. The research guide also covers sampled search, lossless shortcuts, top-K queries, and how much verified profit each search order finds within a time budget. [Search methods and benchmark guide](docs/research-cycles.md)

On this catalog, four changes to heavily used pools affected 424 of 736 routes. Four changes to lightly used pools affected 70. For a previously computed full ranking, replay now reuses unaffected quotes. On the recorded change between blocks, keeping 38 quotes saved just three sizing calls, and a fresh pruned scan finished slightly sooner. [Cache experiment, timings and reproduction](results/cache-updates.md)

## Capture Ethereum reserves and scan

Set `ETH_RPC_URL` in your environment to an Ethereum mainnet HTTP RPC endpoint with batched calls and EIP-1898 support. The endpoint can be Raven's or your own. Capturing pools also requires access to GeckoTerminal. A saved snapshot can be replayed offline.

```sh
python3 -m raven capture --limit 300 --output data/mainnet.json
python3 -m raven scan data/mainnet.json \
  --start 0xc02aaa39b223fe8d0a0e5c4f27ead9083c756cc2 \
  --max-input 1000000000000000000 --max-hops 3 --json
```

The example starts and ends in WETH, with a maximum input of one WETH expressed in wei. Each hop uses the receiving token's smallest unit. Raw profits are comparable only within the same starting token. Use `--max-hops 4` to include four-swap loops and `--reference` to run the unpruned search.

Discovery considers up to ten public pages per exchange, sorted by 24-hour volume. It ranks the resulting candidates by indexed USD liquidity and returns up to the requested number of unique, nonempty pairs after verifying each address against its factory. This is a sample of liquid, active pools. The index can change during pagination. The saved reserves, however, all refer to one block. By default capture uses the finalized block, sends its hash with each contract call, and verifies the header again before saving. An explicit `--block` needs a provider with the relevant historical state. Historical captures still discover candidates using today's index.

### Focus an Ethereum capture

For a WETH scan, pass the same start token and hop limit to capture and scan. Capture filters the discovered token pairs before requesting their reserves.

```sh
python3 -m raven capture --start 0xc02aaa39b223fe8d0a0e5c4f27ead9083c756cc2 \
  --max-hops 3 --workers 4 --limit 400 --output data/weth.json
```

The filter keeps every candidate that could occur on a simple round trip within the hop limit, including two different pools trading the same pair. It takes linear time in the number of candidates for the supported two to four hops. The index may omit pools, the requested pool limit can truncate eligible candidates, and verification can exclude empty or invalid pools. The snapshot records the focus, exclusions and number of candidates left unexamined. A focused capture with no eligible pools saves an empty snapshot of that block.

GeckoTerminal discovery covers at most 400 candidates across these two exchanges. To refresh a larger known universe, supply earlier live capture files with repeated `--catalog` arguments. Raven merges pool identities in file order, deduplicates addresses, and checks the factories and reserves again at the new block. Set `--limit` to the desired number of pools. RPC reads use up to four concurrent batches by default, each covering at most ten pools. Set `--workers 1` for serial reads. Capture processes one block per invocation.

For historical experiments, pick the block interval before examining profits and retain zero-profit observations. Selecting only winning blocks inflates the measured opportunity rate. A pool's unusual price can be exactly what creates an opportunity. The filter uses connectivity and the scanner uses fee-adjusted return bounds.

## Replay a real transaction offline

```sh
python3 -m raven scan data/mainnet-23275492.json \
  --start 0xc02aaa39b223fe8d0a0e5c4f27ead9083c756cc2 \
  --max-input 1000000000000000000
```

The fixture covers six WETH pools paired with USDC, USDT and DAI on two exchanges. Each pool emitted a reserve update and a swap in the first transaction of block 23,275,493. Subtracting the actual input and adding back the output reconstructs the reserves immediately before that transaction. The fixture records the transaction hash, log indices, decoded amounts and token order. All six swap replays reproduce the recorded outputs to the smallest token unit. The parent block hash was unavailable, so the fixture identifies its source by transaction receipt. [Historical Ethereum receipt](https://etherscan.io/tx/0x3636ae55c403cc8c0d5c90eeab8c43208b32522322586b8a86b72be583890fce#eventlog)

The solver finds zero profitable WETH loops in these six pools after fees. This small sample was selected for its auditable swaps. The larger 300-pool examples above were captured with the Rust factory reader. The Python reader also refreshed and verified the same 300 catalog entries at block 26,553,595. Coverage and timing depend on the discovery source and RPC provider. [Capture comparison](results/rust-vs-python.md)

## How the solver works

1. **Quote one swap.** For raw input `x`, fee-adjusted input `p = x * (10000 - fee_bps)`, input reserve `r`, and output reserve `s`, the amount received is `(p * s) // (10000 * r + p)`. Integer division happens after every hop, as it does in a V2 swap quote. The unit tests include a published WETH-to-WBTC example with different token decimals. [Uniswap V2 quote implementation](https://github.com/Uniswap/v2-periphery/blob/master/contracts/libraries/UniswapV2Library.sol) · [Independent example](https://pypi.org/project/degenbot/0.6.0a2/)
2. **Keep each exchange distinct.** Tokens are graph vertices. Every pool contributes an edge in each direction. Parallel pools stay separate because a two-swap round trip can use two different exchanges. The search enumerates simple cycles of two to four hops from the chosen token. Each uses each pool once, so a later hop never reads reserves already changed by an earlier hop.
3. **Skip branches safely.** A reference depth-first search visits all eligible paths. The optimized search computes the best possible fee-adjusted marginal rate back to the start for each remaining hop budget. This bound even permits repeated vertices and ignores price impact. When the partial route cannot break even under these generous assumptions, the solver can discard the entire branch. It compares integer fractions to avoid losing small spreads to floating-point rounding. Dense graphs with many plausible cycles can still require substantial enumeration.
4. **Size the trade.** Removing intermediate rounding produces a concave profit curve whose maximum bounds the real integer result. The solver quotes candidate sizes around its peak and checks input sizes at which a rounded output changes. It then splits promising intervals, tracking an upper bound on each. For caps up to 64 it checks every input. Larger caps use a budget of 32 refinements. The report gives both the highest profit actually quoted and the remaining upper bound. Equal values certify the maximum profit within the stated route and size limits.

All quoted profits account for pool fees, price impact and rounding. They are measured before gas, borrowing costs and competing transactions. The model assumes standard token transfers and constant-product V2 swapping. Transfer-tax tokens, rebasing tokens, V3 pools and reserve changes between observation and execution need different handling. Seeing a positive quote in a historical snapshot establishes what the model returned at that state.

## Scaling result

```sh
python3 -m raven benchmark --sizes 100 300 1000 3000 --repeats 31 --output results/benchmark.json
```

The seeded synthetic graph connects every token directly to the starting token, links neighbours and adds occasional parallel pools. It contains one planted opportunity. Each larger workload extends the smaller graph. The benchmark alternates solver order, warms both versions and times graph construction, search, sizing and sorting together. It checks equality of every returned opportunity. Discovery, network access and file I/O are outside the timer.

| Pools | Eligible directed cycles | Reference median | Pruned median |
| ---: | ---: | ---: | ---: |
| 100 | 124 | 0.259 ms | 0.205 ms |
| 300 | 384 | 0.713 ms | 0.540 ms |
| 1,000 | 1,288 | 2.205 ms | 1.627 ms |
| 3,000 | 3,878 | 6.784 ms | 5.187 ms |

Recorded on arm64 macOS, Python 3.11.16, seed 2026, 31 timed solves per algorithm per size. In this workload pruning saves about 26% of solve time at 1,000 pools. The raw observations are in `results/benchmark.json`. This particular graph grows roughly linearly in eligible cycles. Increasing edge density or allowing a fourth hop can produce a different result.

## Data sources

Discovery uses GeckoTerminal's Ethereum pool index. Factory identity and reserves come from Ethereum contract reads. [GeckoTerminal API](https://api.geckoterminal.com/docs/index.html) · [Uniswap V2 core contracts](https://github.com/Uniswap/v2-core/tree/master/contracts) · [Sushi V2 contracts](https://github.com/sushiswap/v2-core/tree/master/contracts) · [EIP-1898](https://eips.ethereum.org/EIPS/eip-1898)
