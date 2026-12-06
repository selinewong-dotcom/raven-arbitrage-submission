## summary

### raven multi-hop arbitrage

imagine six jars offering swaps between different colours of marbles. each jar charges a fee, and its exchange rate gets worse as you take more of one colour out. you can visit several jars and finish with your original colour. which loop gives you the most extra marbles, and how many should you start with?

this project models that question with ethereum uniswap v2 and sushiswap v2 pools. the rust snapshot tool and python scanner let you record a market, replay it offline, and compare the best advertised exchange rate with the highest profit verified at a concrete trade size. all chain access is read-only.

[Design choices and alternatives at each stage](#how-raven-finds-a-trade) · [4 December live mainnet test, router checks and gas results](#ethereum-mainnet-replay-4-december-2026)

### finding and sizing multi-hop arbitrage on ethereum

*working draft. the measurements below come from the recorded runs. the final four-hop scaling and reverse-pair experiments are pending.*

given the balances of 300 liquidity pools at one ethereum block, what sequence of swaps would return the most extra weth, and how much weth should go into the first swap? the solver searches round trips of two to four swaps with a starting budget of up to 1 weth. it ranks each trade by the weth returned minus the weth spent, after exchange fees, price impact and rounding. gas is assessed separately.

on two adjacent mainnet blocks, the route with the best exchange rate for a tiny trade quoted 0.00028301 weth of gross profit at its chosen size. a route with a lower initial rate could absorb a larger trade and quoted 0.00062444 weth, about 2.21 times as much. neither block offered a route that covered estimated gas. these observations explain why the solver reports an input amount, an output amount and the assumptions behind the quote. [Mainnet replay and router checks](#ethereum-mainnet-replay-4-december-2026)

### how raven finds a trade

raven asks how much extra weth a round trip could return if every swap saw the reserves recorded at one ethereum block. rust collects the market. python searches it offline. a result identifies the pools, the amount to put in and the amount the model says would come back.

### searching for profitable swap loops

the scanner answers a question about **one market snapshot**. if you start with at most one weth, which sequence of two to four swaps returns the most extra weth? every returned trade lists a specific input and output that you can replay, including fees, price impact, and rounding at each pool. the route starts and ends in the same token. intermediate tokens and pool ids are distinct. two different pools for the same token pair can form a two-swap loop.

## approach

## how it works

#### try the marble experiment

from this directory, run these commands with python 3.9 or later. all dependencies are in the standard library.

```sh
python3 -m raven demo
python3 -m unittest discover -s tests -v
```

#### run the search on recorded ethereum pools

```sh
WETH=0xc02aaa39b223fe8d0a0e5c4f27ead9083c756cc2
FIRST=data/replay/catalog_26553531.json
SECOND=data/replay/catalog_26553595.json
python3 -m raven scan "$FIRST" --start "$WETH" --max-input 1000000000000000000 --max-hops 4 --method pruned --json
python3 -m raven replay "$FIRST" "$SECOND" --start "$WETH" --max-input 1000000000000000000 --max-hops 4 --method order
```

the first command searches for weth round trips of up to four swaps using at most one weth. the second reports what changes when the market moves and which route evaluations the index can reuse. the research guide also covers sampled search, lossless shortcuts, top-K queries, and how much verified profit each search order finds within a time budget. [Search methods and benchmark guide](#searching-for-profitable-swap-loops)

#### capture ethereum reserves and scan

the rust cli discovers pools on ethereum and records their reserves. the python solver consumes its portable json export. to run the complete offline path on a saved rust snapshot:

```sh
cargo build --release --locked
market_dir=$(mktemp -d)
WETH=0xc02aaa39b223fe8d0a0e5c4f27ead9083c756cc2
target/release/raven-snapshot export data/snapshot_26553595.bin > "$market_dir/pools.json"
python3 -m raven scan "$market_dir/pools.json" --start "$WETH" --max-input 1000000000000000000 --max-hops 4 --json
```

to capture a new market, set `RPC_URL` to an ethereum mainnet http endpoint with canonical block-hash support. this example uses an explicit historical block so the output name is predictable and requires an endpoint with access to that block. omit `--block` to use the latest finalized block. the cli prints the binary snapshot path.

```sh
target/release/raven-snapshot snapshot --block 26553595 --pools 300 --output "$market_dir"
target/release/raven-snapshot export "$market_dir/snapshot_26553595.bin" > "$market_dir/live-pools.json"
python3 -m raven scan "$market_dir/live-pools.json" --start "$WETH" --max-input 1000000000000000000 --max-hops 4
```

default discovery reads up to 1,000 pair indices from each configured v2 factory, ranks priceable pools by estimated weth liquidity and retains up to the requested pool count. use `--per-factory` to change the sampling budget or `--all-pairs` to enumerate the full factories. multicall reads use the selected block hash. the tool checks the block header again before saving.

to restrict reserve reads to possible round trips, add `--start "$WETH" --max-hops 4` to the snapshot command. the filter looks for eligible two- to four-swap cycles in the candidate graph and keeps parallel pools distinct. the pool limit and liquidity ranking can still restrict the final market. for repeated snapshots of a fixed pool set, supply `--catalog data/replay/catalog_26553531.json`. catalogs can be repeated, and their pool identities are verified at the new block before fresh reserves are accepted.

#### replay a real transaction offline

```sh
python3 -m raven scan data/mainnet-23275492.json \
  --start 0xc02aaa39b223fe8d0a0e5c4f27ead9083c756cc2 \
  --max-input 1000000000000000000
```

#### 1. capture one market state

a pool holds two tokens. its *reserves* are the amounts of each token it currently holds. the rust collector reads uniswap v2 and sushiswap v2 on ethereum. it pins the reserve reads to one block hash so every leg of a proposed trade uses balances that existed together. it can then revisit the same pool addresses at a later block. python reads the saved reserves, which lets different search methods work on identical inputs.

#### 3. choose the starting amount

a snapshot fixes the starting balances. the output still depends on the size of the proposed swap. consider a fee-free pool holding 1 weth and 3,000 usdc. starting from that same state, 0.50 weth buys 1,000 usdc, while 1 weth buys 1,500 usdc. the extra half weth buys only 500 more usdc. if those extra 500 usdc return less than half a weth on the remaining hops, increasing the starting amount reduces profit.

the implementation uses the v2 swap formula with a 0.30% pool fee and rounds down to the smallest unit of the output token after every hop. a usdc rounding loss on one swap changes how much the next swap receives. that is why the final verification replays each hop in order. [Integer quote implementation](../raven/solver.py) · [Uniswap V2 reference formula](https://github.com/Uniswap/v2-periphery/blob/master/contracts/libraries/UniswapV2Library.sol)

#### 1. which pools belong in the market?

rust reads the uniswap v2 and sushiswap v2 factories. by default it checks the first 1,000 pair indices from each exchange and keeps up to 300 pools ranked by estimated weth depth. every reserve read uses the same block hash. each pool keeps its own address because buying on one exchange and selling on another can form a two-swap opportunity even when both pools trade the same two tokens.

a fixed catalog makes repeated captures directly comparable. enumerating every factory entry increases coverage and rpc work. for a specific start token, the optional route filter skips reserve reads for pairs that cannot participate in a round trip within the chosen hop limit. [Capture options](#capture-ethereum-reserves-and-scan)

#### 5. what does the winner earn?

raven ranks routes by final output minus starting input, after pool fees, price impact and rounding. a replayable positive quote establishes a gross profit at that input. on a complete route search, equality with the global upper bound also certifies the maximum under the model.

#### live capture and offline replay

set `RPC_URL` to an ethereum mainnet http endpoint for the first command that contacts the chain, `snapshot`. run the following from the repository root. a fresh temporary directory holds one capture, so the wildcard selects that capture alone.

```sh
capture_dir=$(mktemp -d)
cargo run --locked --release -- snapshot --pools 300 --output "$capture_dir"
cargo run --locked --release -- export "$capture_dir"/snapshot_*.bin > "$capture_dir/pools.json"
python3 -m raven scan "$capture_dir/pools.json" \
  --start 0xc02aaa39b223fe8d0a0e5c4f27ead9083c756cc2 \
  --max-input 1000000000000000000 --max-hops 4 --method pruned --json
```

the export and scan read local files. the previous python capture command was retired when rust gained fixed-catalog refresh and route filtering. for the current code as a zip, sign in to the private repository and choose **code → download zip** on `main`. [Submission repository](https://github.com/selinewong-dotcom/raven-arbitrage-submission)

`replay` processes complete snapshots in command-line order. supply them chronologically to benchmark forward updates. another order still computes each snapshot's individual answer. the report shows the update mode and which route evaluations it reused. `top` returns up to K positive routes. its power-of-two profit buckets group routes by an optimistic bound for the exact input cap. once the largest remaining bound falls below the Kth verified profit, no remaining candidate can displace that winner. equal bounds remain eligible to resolve ties by pool id.

`deadlines` runs each search order through completion and records the best quote already verified at each stated wall-clock deadline. traversal order can verify its first route immediately after discovering it. marginal-rate order and profit-bound order enumerate and sort candidates first, and that preparation counts toward their elapsed time. a zero at a deadline means that no positive quote had finished by then.

## algorithms and data structures

#### how the solver works

1. **quote one swap.** for raw input `x`, fee-adjusted input `p = x * (10000 - fee_bps)`, input reserve `r`, and output reserve `s`, the amount received is `(p * s) // (10000 * r + p)`. integer division happens after every hop, as it does in a v2 swap quote. the unit tests include a published weth-to-wbtc example with different token decimals. [Uniswap V2 quote implementation](https://github.com/Uniswap/v2-periphery/blob/master/contracts/libraries/UniswapV2Library.sol) · [Independent example](https://pypi.org/project/degenbot/0.6.0a2/)
2. **keep each exchange distinct.** tokens are graph vertices. every pool contributes an edge in each direction. parallel pools stay separate because a two-swap round trip can use two different exchanges. the search enumerates simple cycles of two to four hops from the chosen token. each uses each pool once, so a later hop never reads reserves already changed by an earlier hop.
3. **skip branches safely.** a reference depth-first search visits all eligible paths. the optimized search computes the best possible fee-adjusted marginal rate back to the start for each remaining hop budget. this bound even permits repeated vertices and ignores price impact. when the partial route cannot break even under these generous assumptions, the solver can discard the entire branch. it compares integer fractions to avoid losing small spreads to floating-point rounding. dense graphs with many plausible cycles can still require substantial enumeration.
4. **size the trade.** removing intermediate rounding produces a concave profit curve whose maximum bounds the real integer result. the solver quotes candidate sizes around its peak and checks input sizes at which a rounded output changes. it then splits promising intervals, tracking an upper bound on each. for caps up to 64 it checks every input. larger caps use a budget of 32 refinements. the report gives both the highest profit actually quoted and the remaining upper bound. equal values certify the maximum profit within the stated route and size limits.

#### 2. turn pools into routes

tokens are the nodes of a graph. each pool supplies two directed edges because either token can be the input. two pools trading weth and usdc keep separate identities. buying usdc through uniswap and selling it back through sushiswap is a two-hop loop that would disappear if those pools were merged.

a fresh scan follows one path at a time, returning to weth within the hop limit. each intermediate token and pool is used at most once. that restriction lets every hop use the saved reserves of its pool. revisiting a pool would require accounting for how the earlier swap changed its balances.

the reference search enumerates every eligible loop. the faster search asks, partway down a path, how good the remaining swaps could possibly be. it uses fee-adjusted rates for an infinitesimal trade and even allows repeated tokens in this optimistic estimate. if the path would still return at most the starting weth, a real trade with price impact cannot do better. the search can skip all continuations of that path. [Route search](../raven/solver.py) · [Route representation](../raven/routes.py)

trying every starting amount up to 1 weth would mean checking up to 10¹⁸ integer inputs per route. the solver instead combines the hops into a smooth formula that keeps fees and carries fractional outputs forward. its profit curve provides a starting point near the peak and a ceiling on attainable profit. for an interval of inputs, a second ceiling comes from the most the route could return at the largest input minus the least it could cost at the smallest input. if the tighter ceiling cannot beat an already verified profit, the solver discards that interval.

for caps up to 64 raw units, the solver checks every input. for larger caps it probes the peak, checks where rounded outputs change and allows up to 32 interval refinements. it returns the best quote found and the remaining upper bound. on 746 profitable synthetic loops with independently computed optima, it matched the optimum on 744 and missed by one raw unit on each of the other two. the local golden-section comparison matched 344 optima and ran about five times faster. this measures the accuracy gained for the extra sizing work. [Sizing method and comparison](#integer-trade-sizing-on-uniswap-v2-cycles) · [Upper-bound calculation](../raven/curve.py)

#### 3. which loops deserve a quote?

the default single scan follows each possible two- to four-swap loop using depth-first search. at each step it asks whether the best possible exchange rate back to weth could still break even. if that optimistic bound already loses, every completion of the partial path can be skipped. this preserves coverage of eligible profitable routes.

exhaustive search provides the reference answer. rich-style colour sampling can answer sooner on dense graphs, with a risk of missing profitable loops. on one dense synthetic graph it took 54 ms against 344 ms for the reference and found 195 of 1,095 verified profitable routes. prime-style shortcuts offer a complete alternative by expanding each shortcut back into its original pools. [Search methods and benchmarks](#searching-for-profitable-swap-loops)

#### 4. how much should the first swap spend?

a larger trade moves the pool price, and each swap rounds its output down to a whole unit of the receiving token. raven tries every integer input for caps up to 64 raw units. at larger caps it starts near the peak of the smooth profit curve, probes where rounded output changes, then refines the most promising intervals. the remaining upper bound shows how much profit could still be missing.

#### how the search methods differ

all methods use the same pool quotes and capped trade sizer. the complete methods preserve every route that could earn a positive profit. sampled methods evaluate a subset. the reported spot leader for a sampled search is the leader within that subset.

| CLI method | Work performed | Coverage |
| --- | --- | --- |
| `reference` | Walk every eligible simple cycle and evaluate those with positive fee-adjusted marginal spread. | Complete |
| `pruned` | Bound the best remaining exchange rate back to the start, then discard partial paths that cannot break even. The default for a single scan. | Complete |
| `order` | Index routes and record which ones use each pool. After a reserve update, refresh affected quotes when queried. Cache each input cap separately. | Complete |
| `prime` | Pick a core containing the start token and other well-connected tokens. Join shortcuts through peripheral tokens, then expand them into their original pool IDs. | Complete |
| `prime-index` | Build the reusable index from the full set of shortcut-expanded paths, including paths that are unprofitable today but could improve later. | Complete |
| `rich` | Give intermediate tokens random colours. For each colouring, retain competitive marginal rates in the search states and quote the surviving cycles. A seed makes the sample repeatable. | Sampled |
| `pipeline` | Use the PRIME structural catalog, RICH candidate selection and ORDER-style cached evaluations together. Changed snapshots trigger new candidate selection. | Sampled |

the shortcut core always includes the starting token. the other slots go to reachable tokens with the most distinct neighbours, with token id breaking ties. this proxy avoids adding reserve quantities expressed in different currencies. a shortcut retains its interior tokens, pools and original length. these checks prevent two individually valid shortcuts from forming a route that visits a token twice. they also preserve opportunities through pools outside the core. the index rebuilds after a topology change. with a current full ranking it keeps unaffected quotes until an update touches every route. without a current full ranking, the automatic policy clears quotes when at least two-thirds of structural routes change. use `--cache-policy retain` or `--cache-policy drop` with `replay` or `top` to compare those decisions on the same snapshots.

a route's marginal rate describes an infinitesimal trade. under colour coding, a pool with the highest marginal rate can crowd out another pool that earns more on a bigger trade. increasing `--rounds` tests additional colourings and gives more routes a chance to appear. the sampled report leaves `global_profit_upper_bound` empty and reports a bound covering only its candidates.

## optimisations

#### 4. recompute only what a new block can change

for repeated snapshots, the solver builds an index from each pool to the routes that use it. it remembers each route's answer at the requested input cap, including routes rejected before sizing. with a full ranking already cached, an update to one pool can leave hundreds of answers valid. a change to the set of pools or their token pairs rebuilds the index. a fresh pruned scan provides a baseline for the cost of starting over. [Index implementation](../raven/path_index.py)

the index adapts the idea of lazy path maintenance from order to directed round trips. its automatic policy chooses which cached quotes to keep. the fresh scan in the table is a separately measured alternative. [Research sources and adaptations](#research-sources)

#### 2. how much work should a new snapshot invalidate?

for replay, raven records which routes use each pool. with a full ranking already cached, only routes touching changed pools need new quotes. a topology change rebuilds the index. four heavily used pools touched 424 of 736 routes in a controlled experiment. four lightly used pools touched 70. counting changed pools alone hides this difference.

on a subsequent live capture, one pool changed across adjacent blocks. updating the index took 2.76 ms versus 38.00 ms for a fresh scan, with identical results. [Live replay](#what-did-the-index-save)

starting from scratch remains useful. across the two original ethereum snapshots, 43 pools changed. reusing 38 quotes saved three trade-sizing calls. a fresh pruned scan took 8.96 ms, slightly quicker than the 9.18 ms indexed replay. [Cache experiment](#when-should-a-replay-reuse-old-quotes)

#### 1. distributed monitoring and statistical feature selection

**keep evidence for each answer.** babcock and olston monitor changing top-K answers using local constraints. sharfman, schuster and keren ask when local changes can certify that a global threshold has not been crossed. fercoq, gramfort and salmon rule out statistical features safely as related optimisation problems are solved. these papers suggest two different proofs for raven. [Distributed Top-K Monitoring](https://citeseerx.ist.psu.edu/document?doi=cb4ba41fd39bfbb7a4704869fd953a8b3cc3e1c5&repid=rep1&type=pdf) · [Geometric monitoring](https://cs.haifa.ac.il/~dkeren/mypapers/Sharfman-Schuster-Keren-Sigmod06.pdf) · [Safe screening for the Lasso, §3.3](https://proceedings.mlr.press/v37/fercoq15.html)

for **all profitable routes**, store a successful input size. at the next snapshot, re-quote that size. a positive outcome settles the route’s status. a failed quote triggers further checks because a different size might still work. for a negative result, an upper bound of zero suffices. in the 0.10% reserve-band experiment, the 736 cases split into 38 unchanged, 28 proved positive by their old inputs, 127 ruled out by saved bounds, 515 ruled out by current marginal rates, and 28 sent for full evaluation. the reference scanner sent 59 marginal-positive routes for sizing. both produced exactly the same 59 positive identities, with zero unresolved signs. one previously profitable route failed at its old size and succeeded at a new size. this shortcut finds status changes. an exact new ranking of all 59 verified profits needs additional sizing.

for **the best route**, quote the previous winner to establish an achievable threshold. its old input earned 10,255,847,721,942 wei on the second block, or 88.73% of the best verified profit of 11,558,056,192,441 wei. trying the previous top three at their old sizes reached 96.98%. trying the previous top four reached 97.81%, including the new winning route.

the screening pilot bounds how much each directed swap could have improved after reserves changed. for an old unrounded swap and a new one, their output ratio is a ratio of two linear functions of input. the larger endpoint ratio, rounded upwards and at least one, is a safe multiplier. the swap functions are increasing and concave from zero, so the product of the multipliers safely inflates the old composed route curve. check whether that optimistic curve can yield as much as the new verified threshold at any allowed size. the test reduces to a quadratic inequality. preserve ties and re-quote survivors at current reserves.

the test visited **all 736 routes and retained four**, exactly the same four as recomputing all fresh continuous ceilings against that threshold. all four were checked with the existing sizer, recovering the reference winner. the median filtering stage took **0.83 ms** with old curves versus **2.07 ms** when composing fresh curves and applying the same threshold test. this was a 151-repeat, interleaved microbenchmark on prepared data. it excludes topology construction, prior curve preparation and survivor sizing. a simpler conservative drift allowance retained 613 routes. the shape of the bound matters.

#### 2. vehicle routing and robot planning

**reject a whole set of itineraries after inspecting their common first leg.** righini and salani bound elementary vehicle routes by solving a relaxed path problem. lazy robot planners evaluate an expensive check only when it might change the answer. a common prefix in raven can represent many legal loops. [Righini and Salani, Networks](https://expertise.unimi.it/resource/item/73317?language=en_US) · [Dellin and Srinivasa, ICAPS](https://personalrobotics.cs.washington.edu/publications/dellin2016lazysp/) · [Tolpin et al., IJCAI](https://www.ijcai.org/Proceedings/13/Abstracts/106.html)

suppose a route’s first swaps can deliver at most F(x) tokens from x weth base units. let M bound the remaining exchange rate back to weth within the hop limit. every completion earns at most M × F(x) − x. maximising that expression over the input cap bounds the entire branch. allowing repeated vertices to calculate M makes the ceiling optimistic. the search still enforces distinct pools and intermediate tokens when constructing a real route.

on the second block the existing cold top-one index took **5.29 ms** median. screening individual routes by marginal rate first took **3.62 ms**. the best-first prefix search took **1.53 ms**. the prefix version expanded six partial paths beyond the root, calculated 17 nonlinear bounds after the inexpensive sign test and sized one complete trade. it also paid for building the return-rate table and inspecting edges. these costs are included in the elapsed time. all methods returned the same route, input and output. results use 11 rotated repetitions after a warm-up. the prefix and staged methods also matched exhaustive search on 180 small graph and hop-limit cases with exhaustive integer sizing. the outcome depends on how tight the relaxed return rates are.

#### 3. web search and animated graphics

**share the cost of ruling out the ways home.** block-max retrieval skips groups of documents whose highest possible score is below the current threshold. in ray tracing, a hierarchy lets a renderer discard groups of surfaces. after objects move, bounds can be repaired locally. [Ding and Suel, SIGIR](https://research.engineering.nyu.edu/~suel/papers/bmw.pdf) · [Yoon, Curtis and Manocha, Eurographics](https://gamma-web.iacs.umd.edu/SR/)

for raven, group continuations by their current token and remaining hop count. every unrounded v2 suffix with common endpoints can be written as x/(u + v × x). taking the smallest u and smallest v from the group gives a single optimistic curve, even if those coefficients belong to different routes. a curve that combines two routes' strengths is safe but can be too generous. the search expands real edges and verifies a real integer trade before reporting profit.

a cold prototype checked **four complete-route ceilings versus 736** on each real block. it still did 288 prefix checks and 928 edge/curve compositions on each, and sized one winning route. on the second block its paired median was **2.65 ms versus 5.30 ms** for the cold index, across ten alternating runs. a separate update experiment used **276 curve compositions versus 928** for rebuilding the table. it recalculated 134 of 747 non-anchor entries and reproduced every bound and the new winning quote. the update figure measures work. the two cold search experiments were timed separately.

#### 4. molecular dynamics

**give each pool a buffer around its reserves.** molecular simulations reuse neighbour lists while particles move within a permitted range. for raven, prepare each directed swap’s most generous price for the allowed buffer by lowering the input-side reserve and raising the output-side reserve. if subsequent reserves still satisfy those directional inequalities and fees match, the old ceiling remains valid. any breach forces a fresh check. [Chialvo and Debenedetti, Computer Physics Communications](https://doi.org/10.1016/0010-4655(90)90007-N)

in the second snapshot the pilot re-sized the old winner to establish an attainable threshold. a buffer of **0.25%** then let 242 of 736 routes skip a fresh bound calculation. a **0.10%** buffer skipped 190. a **1%** buffer skipped zero. narrow buffers frequently break, while generous buffers promise so much potential profit that few rivals can be excluded. the pilot paid to build 736 ceilings at the first block for each tested width. width selection needs a separate calibration period and overhead-inclusive timing.

#### 5. sql query optimisation

**calculate a shared two-swap segment once.** multi-query database optimisers identify expressions used by several query plans and decide which intermediate results to retain. in raven, different round trips often contain exactly the same directed swaps. [Sellis, Multiple-Query Optimization](https://www.cs.cmu.edu/~natassa/courses/15-721/papers/sellis88.pdf) · [Roy et al., SIGMOD](https://arxiv.org/abs/cs/9910021)

the pilot split each route near the middle and indexed identical two-swap halves by pool id and direction. the 736 routes contained only 161 distinct two-swap halves. when reserves changed, reusing those halves reduced curve compositions from **1,940 to 829** versus already limiting recomputation to affected routes. all 736 resulting curves matched a fresh calculation exactly. integer trade execution still rounds at each original hop. key construction, lookups and memory can outweigh the arithmetic saved in a sparse graph.

#### 6. road traffic and parametric query planning

**keep multiple plausible routes when their ranking depends on a quantity.** in time-dependent road routing the fastest path can change with departure time. in database planning the best plan can change with resources. raven’s analogous parameter is starting amount. a shallow pool can have the best advertised exchange rate and lose badly at larger sizes. [Delling, Time-Dependent SHARC-Routing](https://i11www.iti.kit.edu/extra/publications/d-tdsr-08.pdf) · [Ioannidis et al., Parametric Query Optimization](https://vldb.org/conf/1992/P103.PDF) · [Strasser et al., exact time-dependent routing](https://doi.org/10.4230/LIPIcs.ESA.2020.81)

alongside the marginal-rate winner for a colour-search state, retain the prefixes delivering the greatest rounded output at 0.1%, 1%, 10% and 100% of the input cap. search their union, then size candidates with the usual solver. in the shallow/deep-pool regression example, the original sample verified zero profit and the augmented sample recovered the full reference’s **828 raw units**. on the dense synthetic graph it found **250 versus 195 of 1,095** positive routes with seed 2026, and **239 versus 201 of 872** with seed 2027. both variants found the same best profit on these dense graphs. the four-size version found **zero additional positives on either ethereum snapshot**. it trades additional search work for better candidate coverage and still samples colours and sizes.

### when should a replay reuse old quotes?

four pool changes can affect 70 routes or 424 routes in the same 300-pool catalog. a pool shared by many weth round trips makes each of those routes eligible for another quote. the cost also depends on which routes pass the marginal-rate check and reach the integer trade sizer.

#### what the solver does

when the index has a current full ranking, its automatic policy keeps quotes for routes whose pools are unchanged. it discards all quotes when every route is affected. if no current full ranking is cached, it keeps the existing two-thirds invalidation threshold. a topology change rebuilds the index. a reserve change confined to pools outside every eligible route advances the stored snapshot and skips rebuilding the quote graph.

the previous automatic rule cleared every quote once two-thirds of structural routes were affected. the seeded 16-pool case crossed that threshold. reusing unaffected quotes saved nine integer sizing calls (32 versus 41) and returned the full ranking in 5.21 ms, versus 6.72 ms when clearing the cache. a fresh pruned scan of the same market took 6.07 ms. the benefit was smaller on the actual ethereum transition.

## benchmarks

the original benchmark uses two recorded snapshots. each contains the same 300 pools across 254 tokens. the second snapshot was taken 64 ethereum blocks later. in that interval, 43 pools changed reserves.

the fixture covers six weth pools paired with usdc, usdt and dai on two exchanges. each pool emitted a reserve update and a swap in the first transaction of block 23,275,493. subtracting the actual input and adding back the output reconstructs the reserves immediately before that transaction. the fixture records the transaction hash, log indices, decoded amounts and token order. all six swap replays reproduce the recorded outputs to the smallest token unit. the parent block hash was unavailable, so the fixture identifies its source by transaction receipt. [Historical Ethereum receipt](https://etherscan.io/tx/0x3636ae55c403cc8c0d5c90eeab8c43208b32522322586b8a86b72be583890fce#eventlog)

#### scaling result

```sh
python3 -m raven benchmark --sizes 100 300 1000 3000 --repeats 31 --output results/benchmark.json
```

the seeded synthetic graph connects every token directly to the starting token, links neighbours and adds occasional parallel pools. it contains one planted opportunity. each larger workload extends the smaller graph. the benchmark alternates solver order, warms both versions and times graph construction, search, sizing and sorting together. it checks equality of every returned opportunity. discovery, network access and file i/o are outside the timer.

#### 6. scaling and the final experiment

the recorded three-hop scaling run used progressively larger synthetic graphs, one fixed seed and 31 timed runs per method and size. the timer included graph construction, search, sizing and sorting. the faster search returned the same opportunities as the reference. [Raw scaling measurements](../results/benchmark.json)

#### run a comparison

run these commands from the repository root. the python scanner and benchmark use the standard library. only the chart requires matplotlib.

```sh
WETH=0xc02aaa39b223fe8d0a0e5c4f27ead9083c756cc2
FIRST=data/replay/catalog_26553531.json
SECOND=data/replay/catalog_26553595.json
CAP=1000000000000000000

python3 -m raven scan "$FIRST" --start "$WETH" --max-input "$CAP" --max-hops 4 --method reference --json
python3 -m raven scan "$FIRST" --start "$WETH" --max-input "$CAP" --max-hops 4 --method rich --rounds 16 --seed 2026 --json
python3 -m raven replay "$FIRST" "$SECOND" --start "$WETH" --max-input "$CAP" --max-hops 4 --method prime-index
python3 -m raven top "$FIRST" "$SECOND" --start "$WETH" --max-input "$CAP" --max-hops 4 --k 3 --core-size 8
python3 -m raven deadlines "$FIRST" --start "$WETH" --max-input "$CAP" --max-hops 4 --budgets-ms 1 5 10 50
```

#### what the benchmark measures

the first ethereum snapshot used block 26,553,531 and the second used block 26,553,595. both contain the same 300 pools and 254 tokens. reserves differ in 43 pools. the rust reader sampled the first 1,000 factory indices per venue, ranked eligible pools using weth-denominated depth, and retained 300. the replay json contains pool ids, token addresses and raw reserves at a recorded block hash. the interval between snapshots supplies one observed transition. [First capture summary](../data/snapshot_26553531.json) · [Second capture summary](../data/snapshot_26553595.json)

the other workloads are synthetic. one places a known spread in a sparse 1,000-pool market, and the other connects every pair of 20 tokens across 190 pools. the benchmark rotates search order, discards a warm-up for each cold-search method, and times from in-memory pool data through discovery and sizing. each replay update trial starts with a fresh, queried index. the zero-change, one-pool and 20% perturbations are controlled experiments. pool input, network access and disk i/o are outside the cold-search clock. index memory uses python allocations recorded by `tracemalloc`.

```sh
python3 -m benchmarks.research_cycles --repeats 3 --seeds 2026 2027 --hops 3 4 \
  --rounds 16 --core-size 8 --output results/research-cycles.json
python3 -m benchmarks.plot_research_cycles --input results/research-cycles.json \
  --output results/research-time-to-value.png
```

**route recall** is the fraction of the reference scanner's verified positive routes recovered. **best-profit share** compares the highest verified quote with the reference's highest verified quote. both compare methods under the same sizing budget. a single high-value route can give a method 100% of the best verified profit even when its route recall is low. when the reference finds no profitable route, these ratios are undefined. timing samples and recall for both snapshots are available in the benchmark output. [Benchmark JSON](../results/research-cycles.json)

#### the benchmark i would put in the submission

1. prespecify a contiguous block range for the same pool catalogue. use an earlier chronological prefix to choose any buffer width, shortlist or threshold, then lock those choices. include losing, zero-profit and unchanged blocks.
2. compare a fresh full scan, the current indexed top-one mode, grouped prefix search, and previous-leader screening. for all-route status, compare against the full scan’s positive set at each block. keep the fee model, capital cap, hops, integer sizer and tie rules fixed. exclude rpc from solver timings and report end-to-end ingestion separately if measured.
3. record **missed entries, false exits and unresolved signs** for the monitor. for top-one record achieved profit at each deadline, winning-route agreement, time to first positive quote, p50/p95 update-plus-query latency, memory, cold preparation and total time across the replay. preserve ties. when the reference has no positive quote, mark profit share undefined.
4. stress the cases most likely to overturn the result: changed hub pools, abrupt reserve or fee changes, added/removed pools, near-tied routes, a changed starting cap and small amounts with coarse rounding. rebuild or fall back when the assumptions behind a bound fail.

#### experimental design

five fixed seeds (2026–2030) generated 300 rings each of two, three and four hops, for 900 rings total. all methods used the same reserves, a 0.30% pool fee, integer rounding at every hop, and an input cap of 2,048 raw units. exhaustive search checked both directions and every integer input from zero through the cap. accuracy excludes the 154 rings whose best possible profit was zero. profit share divides summed method profit by summed optimal profit (52,895 raw units).

the wang baseline tests the two integers adjacent to the continuous optimum, clips them to the input budget, and replays the swaps. the flashbots baseline reproduces the project's integer golden-section update and its example setting of 60 iterations, with the shared input cap. timings cover local python implementations on arm64 macos with python 3.11.16. the upstream flashbots implementation is rust. [Wang et al., WWW 2022](https://arxiv.org/abs/2105.02784) · [Flashbots sizing implementation](https://github.com/flashbots/simple-cyclic-arb/blob/main/src/arb.rs) · [Flashbots example configuration](https://github.com/flashbots/simple-cyclic-arb/blob/main/config.example.toml)

run `python3 -m benchmarks.sizing_study` and then `python3 -m benchmarks.plot_results` from the repository root with matplotlib installed. the first command checks both raven and continuous-rule profits against the saved cases before writing the flashbots results and fresh local timings. [Original cases and scan timings](../results/comparison.json) · [Flashbots outcomes and sizing timings](../results/sizing-reference.json)

#### how to reproduce it

```sh
PYTHONHASHSEED=2026 python3 -m benchmarks.cache_updates --repeats 15 --output results/cache-updates.json
python3 -m benchmarks.plot_cache_updates
```

the benchmark uses the standard library. the optional chart uses matplotlib. the saved run used python 3.11.16 on arm64 macos. [Raw timings, selected pool IDs and block hashes](../results/cache-updates.json)

- hold the weth start, one-weth cap, integer sizer and four-hop limit fixed. start every trial at ethereum block 26,553,531. of 43 pools with different reserves at block 26,553,595, 23 participate in eligible routes and 20 sit outside them.
- for controlled cases, independently substitute the recorded later reserves for groups of 1, 4, 8 or 16 on-route pools. select by high coverage, low nonzero coverage or seeded shuffle. separate controls change zero pools or only off-route pools. only the final row uses the complete second snapshot. the controlled cases share endpoints and can overlap. busy and quiet groups also have different reserve movements, so use comparisons within a row to assess policy speed.
- warm each indexed trial on the first snapshot, then time the update and complete ranking. a fresh scan starts from the same target snapshot without an index. exclude rpc, disk and validation. rotate the five methods, discard one warm-up per method, and save all measured samples. both forced policies preserve the cache on zero-route updates because every stored quote remains valid.
- check every timed result against fresh unpruned enumeration, including route order, trade inputs and outputs, marginal winner and global profit bound. the json distinguishes cache misses (`evaluated_routes`) from calls that passed the marginal screen and entered the sizer (`sized_routes`).

#### market capture

rust connected to ethereum mainnet through `ethereum-rpc.publicnode.com`. the first capture selected the latest finalized block. the second selected the next height and reused the same pool addresses. the second block's parent hash matches the first block's hash. at the 20:34 utc check, the provider still listed the first block as the finalized head. the ethereum timestamps are 12 seconds apart. both states were read around 20:33 to 20:34 utc, after the blocks were produced. [Block headers and finality observations](../results/live-mainnet-2026-12-04/headers.json)

| Measurement | Block 26,559,139 | Block 26,559,140 |
| --- | ---: | ---: |
| Block timestamp, UTC | 20:19:35 | 20:19:47 |
| Pool acquisition | Factory discovery | Fixed-catalog refresh |
| Pools examined / retained | 2,000 / 300 | 300 / 300 |
| Unique tokens | 254 | 254 |
| RPC requests | 87 | 12 |
| Capture duration | 13.795 s | 4.998 s |
| Block base fee, gwei per gas | 2.731607040 | 2.715859941 |

discovery examined the first 1,000 factory entries on each of uniswap v2 and sushiswap v2. of these, 21 were empty and 227 could not be priced in weth. the collector ranked the remaining 1,752 by estimated weth depth. results apply to the selected 300 pools. two tokens lacked display decimals, so the solver used raw token units throughout. capture timings include rpc and represent one observation per mode. [Discovery summary](../results/live-mainnet-2026-12-04/snapshot_26559139.json) · [Refresh summary](../results/live-mainnet-2026-12-04/snapshot_26559140.json)

#### reproduce the search offline

run from the repository root. these commands export both recorded markets and regenerate the ranking, upper bounds and timings. the timings will vary by machine.

```sh
cargo build --release --locked
run=results/live-mainnet-2026-12-04
replay_dir=$(mktemp -d)
target/release/raven-snapshot export "$run/snapshot_26559139.bin" > "$replay_dir/26559139.json"
target/release/raven-snapshot export "$run/snapshot_26559140.bin" > "$replay_dir/26559140.json"
python3 -m benchmarks.live_replay "$replay_dir/26559139.json" "$replay_dir/26559140.json" --repeats 16 --output "$replay_dir/solver-replay.json"
```

the two binary files contain the original reserves. the adjacent snapshot json files summarize collector activity. the replay runs entirely from those reserves. for a new capture, set `RPC_URL` and run the rust snapshot command in the design guide. [First native snapshot](../results/live-mainnet-2026-12-04/snapshot_26559139.bin) · [Second native snapshot](../results/live-mainnet-2026-12-04/snapshot_26559140.bin) · [Replay harness](../benchmarks/live_replay.py) · [Live capture commands](#live-capture-and-offline-replay)

the benchmark refreshed an identical list of 300 pools at the same canonical hash via ethereum-rpc.publicnode.com. it warmed each reader once and alternated their order over six timed runs each. timing includes building, sending and decoding reserve calls. rust used its release-mode multicall implementation in batches of 100. python used its existing rpc and abi readers in batches of ten with four workers, as in its capture pipeline. any python retry delays are included in elapsed time. the 37.7× ratio of medians measures these request strategies and this public endpoint together. the python samples varied by a factor of 20.

**reproduction.** the original two-reader harness is preserved at commit `8003da7`. to rerun it, use that revision with an archive endpoint. on the current branch, run `python3 -m benchmarks.plot_capture` to redraw the figure from the saved measurements. [Original harness](https://github.com/selinewong-dotcom/raven-arbitrage-submission/blob/8003da7/benchmarks/compare_capture.py) · [Raw observations](../results/capture-comparison.json) · [Frozen snapshot](../data/snapshot_26553595.bin)

## assumptions

all quoted profits account for pool fees, price impact and rounding. they are measured before gas, borrowing costs and competing transactions. the model assumes standard token transfers and constant-product v2 swapping. transfer-tax tokens, rebasing tokens, v3 pools and reserve changes between observation and execution need different handling. seeing a positive quote in a historical snapshot establishes what the model returned at that state.

the default discovery budget covers the first 1,000 pair entries at each exchange. on the december capture, 1,752 of those 2,000 entries were nonempty and could be valued in weth. the collector retained the 300 highest-ranked pools within that sample, covering 254 tokens. this bounds the cost of discovery and makes the coverage explicit. a profitable route through an omitted pool is outside the search. [Collector and sampling options](#capture-ethereum-reserves-and-scan) · [Discovery counts](../results/live-mainnet-2026-12-04/snapshot_26559139.json)

under the assumed 400,000 gas for four swaps, the winning quote could pay at most 1.56 gwei per gas. the observed base fee alone was above 2.71 gwei at both blocks. even the modelled cost of a two-swap route exceeded the gross-profit upper bound for the catalog. no transaction was submitted. the simulation assumes standard v2 pools and token transfers, and the quotes cannot establish execution cost, inclusion or what a competing trade would have changed. [Gas assumptions and block data](#would-the-trade-pay-for-gas)

ranking trades after gas would answer a further question. at block 26,553,595 the best verified four-hop quote was 0.000011558056192441 weth. under the historical benchmark's assumption of 400,000 gas for four swaps, that profit could pay about 0.029 gwei per gas. a 1 gwei tip would already exceed it. this is a cost scenario for a recorded market. [Gross quote](#results-from-the-saved-run) · [Gas assumptions](../benchmarks/compare_sizing.py)

#### read a profit figure

for the commands above, an input of `1000000000000000000` equals one weth and a profit of `1000` means 1,000 wei of weth. `profit_after_pool_fees` is the modelled gain before gas, financing costs and any change in reserves. gas and competing transactions can erase a positive quote.

integer division at each swap makes the best trade size harder to find. all scanners check every integer input up to a cap of 64. at larger caps, the shared sizer tests selected inputs and keeps an upper bound on remaining profit. when the highest verified profit equals the global upper bound in a complete search, that value is optimal under the model. a gap quantifies the remaining uncertainty. a complete route search, including `top`, does not by itself certify that every integer size was optimized.

#### the question and the available evidence

at block *t*, tokens are vertices. a pool contributes one directed swap in each direction. each swap maps an integer amount in to an integer amount out. that function changes with the reserves, the pool fee and the size of the trade. raven examines simple two- to four-swap loops returning to weth, with up to one weth of input in these experiments. each loop uses a single snapshot for all of its swaps. the temporal part is comparing the answers as snapshots change. a journey that buys using yesterday’s reserves and sells using today’s would answer a different question.

the project already has the rich-inspired colour search, order-inspired index, prime-inspired shortcuts and a bounded integer trade sizer. the methods below were explored in independent research scripts. the timings and counts below are raven measurements. the linked papers supply the ideas. each measured profit is before gas and reflects the saved reserves.

#### would the trade pay for gas?

the historical benchmark assumes 60,000 gas plus 85,000 per swap and adds a 1 gwei tip to the observed base fee. a four-swap trade then uses 400,000 gas. its gross profit could cover an all-in price of **1.5611 gwei per gas**, below the base fee alone at either block. weth profit and eth gas are compared at 1:1. [Gas model](../benchmarks/compare_sizing.py) · [Observed base fees](../results/live-mainnet-2026-12-04/headers.json)

## results

the six-pool fixture contains two three-swap loops. each pool charges 0.30%. both loops share the same limit of 20,000 starting marbles. the advertised return is the mathematical rate for a trade approaching zero size, after fees.

| Route | Advertised return | One optimal input | Marbles returned | Extra marbles |
| --- | ---: | ---: | ---: | ---: |
| RED → BLUE → GREEN → RED | 23.88% | 378 | 420 | 42 |
| RED → GOLD → SILVER → RED | 9.01% | 15,000 | 15,651 | 651 |

the first loop moves the price so much that it can earn at most 42 extra marbles. the second loop has larger reserves and can absorb a bigger trade. checking every integer input from 1 through 20,000 independently confirms both profit maxima. the example demonstrates a mechanism. estimating how often it occurs on ethereum requires observations from multiple independently selected blocks.

on this catalog, four changes to heavily used pools affected 424 of 736 routes. four changes to lightly used pools affected 70. for a previously computed full ranking, replay now reuses unaffected quotes. on the recorded change between blocks, keeping 38 quotes saved just three sizing calls, and a fresh pruned scan finished slightly sooner. [Cache experiment, timings and reproduction](#when-should-a-replay-reuse-old-quotes)

the solver finds zero profitable weth loops in these six pools after fees. this small sample was selected for its auditable swaps. the larger 300-pool examples above were captured with the rust factory reader. the retired python reader independently verified the same 300 catalog entries at block 26,553,595. the historical comparison records both readers’ timings on that provider. [Capture comparison](#rust-and-python-reserve-capture)

| Pools | Eligible directed cycles | Reference median | Pruned median |
| ---: | ---: | ---: | ---: |
| 100 | 124 | 0.259 ms | 0.205 ms |
| 300 | 384 | 0.713 ms | 0.540 ms |
| 1,000 | 1,288 | 2.205 ms | 1.627 ms |
| 3,000 | 3,878 | 6.784 ms | 5.187 ms |

recorded on arm64 macos, python 3.11.16, seed 2026, 31 timed solves per algorithm per size. in this workload pruning saves about 26% of solve time at 1,000 pools. the raw observations are in `results/benchmark.json`. this particular graph grows roughly linearly in eligible cycles. increasing edge density or allowing a fourth hop can produce a different result.

| Update on a 736-route catalog | Routes affected | Warm update and ranking | Fresh pruned ranking |
| --- | ---: | ---: | ---: |
| Four lightly used pools, controlled change | 70 | 0.84 ms | 4.90 ms |
| Four heavily used pools, controlled change | 424 | 5.65 ms | 7.64 ms |
| 43 changed pools, snapshots 64 blocks apart | 698 | 9.18 ms | 8.96 ms |
| One pool changed between adjacent blocks | 80 | 2.76 ms | 38.00 ms |

the first two rows substitute selected reserve changes from the same pair of snapshots. the last two use observed endpoint states. each comparison times the complete in-memory ranking on the same target snapshot. the first three rows report medians over 15 runs per method and the fourth over 16. capture, disk access and the first index build are outside these times. building the index and ranking the first block of the adjacent pair took a separate 39.44 ms median. [Matched update study](#when-should-a-replay-reuse-old-quotes) · [Adjacent-block timings](../results/live-mainnet-2026-12-04/solver-replay.json)

counting changed pools alone hides most of the story. on the wide update, 38 route evaluations survived, but only three of those would have reached the expensive trade sizer. a fresh scan finished slightly sooner. on the adjacent update the index reused 656 evaluations, and only six of the 80 affected routes needed sizing. the two updates show why the value of caching depends on which work it saves.

#### 5. check what the winning quote means

at blocks 26,559,139 and 26,559,140, the best verified route was weth → mkr → sil → usdt → weth. it quoted 0.0324016773 weth back for 0.0317772326 weth in. four read-only router calls at each block reproduced every hop to the smallest token unit. the global upper bound was 29,020 wei above the verified gain. the same quote appeared at both blocks, so counting it twice would overstate the opportunity. [Quoted amounts and bounds](../results/live-mainnet-2026-12-04/solver-replay.json) · [Router responses](../results/live-mainnet-2026-12-04/router-quotes.json)

| Pools | Eligible directed loops | Reference median | Pruned median |
| ---: | ---: | ---: | ---: |
| 100 | 124 | 0.259 ms | 0.205 ms |
| 300 | 384 | 0.713 ms | 0.540 ms |
| 1,000 | 1,288 | 2.205 ms | 1.627 ms |
| 3,000 | 3,878 | 6.784 ms | 5.187 ms |

these graphs add relatively few loops per new pool. in a separate three-hop study, the pruned scan took a median of 1.82 ms on a sparse 1,000-pool graph and 101.30 ms on a dense 1,035-pool graph. pool count is therefore useful alongside route count, graph shape and hop limit. [Sparse and dense comparison](#whole-graph-scan-time)

golden-section search is a faster alternative. on 746 profitable synthetic markets raven reached the exhaustive optimum 744 times versus 344 for the local golden-section implementation. raven took about five times as long and recovered an extra 1.66 percentage points of aggregate optimal gross profit. [Sizing study](#integer-trade-sizing-on-uniswap-v2-cycles)

#### results from the saved run

the table shows median cold times across three runs with seed 2026 on arm64 macos and python 3.11.16. each method includes graph preparation. the top-one times include building the index, computing the bounds and sizing the winning candidates. reference and rich produce a list of routes. top-one answers the narrower question of which single route has the highest verified profit.

| Workload | Hop limit | Full reference | RICH | Verified positive routes found by RICH | Top-one | Routes sized by top-one / structural routes |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Ethereum block 26,553,531, 300 pools | 4 | 12.37 ms | 12.10 ms | 28 / 37 | 5.50 ms | 1 / 736 |
| Ethereum block 26,553,595, 300 pools | 4 | 18.57 ms | 16.47 ms | 44 / 59 | 5.60 ms | 1 / 736 |
| Dense synthetic, 190 pools | 4 | 343.58 ms | 54.14 ms | 195 / 1,095 | 48.51 ms | 1 / 6,156 |
| Sparse synthetic, 1,000 pools | 3 | 2.19 ms | 18.85 ms | 1 / 1 | 8.24 ms | 1 / 1,288 |

on block 26,553,595 the reference winner earned 11,558,056,192,441 wei of gross weth. top-one computed cheap upper bounds for all 736 eligible routes. after it sized one route, its achieved profit exceeded the bounds on the other 735, so the search could stop. rich found the same winning profit with both seeds, recovering 44 of 59 positive routes with seed 2026 and 42 with seed 2027. in a separate regression fixture, a one-round colour sample finds a 42-unit profit and misses a 651-unit opportunity. this explains why a successful benchmark cannot turn sampling into a correctness guarantee.

in the original benchmark, 43 of 300 pools changed reserves across 64 blocks. they appeared in 698 of 736 eligible four-hop routes. the earlier policy discarded all quotes at that coverage. in that run's json, the full index field `sized_routes` counted cache misses including marginal-rate rejections. current reports use `evaluated_routes` for that count and `sized_routes` for actual calls to the integer sizer. the follow-up compares retaining and clearing quotes on the same markets. [Cache study and raw samples](#when-should-a-replay-reuse-old-quotes)

for the dense synthetic graph, depth-first traversal had already found a median 31.4% of the reference's best profit at 10 ms. neither sorted policy had finished verifying its first route by then. at 50 ms the median had reached 100% for both sorted policies and 65.3% for traversal. which order helps depends on how long the system can wait for a verified quote. the chart pools six traces per cell, normalized within each workload and seed.

![Share of reference profit already verified at four elapsed deadlines](../results/research-time-to-value.png)

blocks 26,553,531 and 26,553,595 contained the same 300 pools and 254 tokens, supporting 736 eligible oriented loops. of the 300 pools, 43 changed reserves. those pools appeared in 698 loops. the experiment covers **one transition across 64 blocks**. the intermediate blocks were not observed.

| Status at the first and second endpoints | Routes |
| --- | ---: |
| Profitable at both | 32 |
| Became profitable by the second endpoint | 27 |
| Ceased to be profitable by the second endpoint | 5 |
| Profitable at neither | 672 |

the totals went from 37 to 59. the first block’s winning loop was fourth on the second block. the second block’s winner had been fourth on the first. we cannot tell whether any of the 32 routes stayed profitable for the whole interval. here the reference sizer settled every profitability sign. on another snapshot the proper output for a route with no positive witness and a positive remaining upper bound is **unresolved**.

### integer trade sizing on uniswap v2 cycles

raven matched the maximum attainable gross profit on 744 of 746 profitable synthetic rings. on the two misses, both four-hop rings, it fell short by one unit of the starting token. the flashbots golden-section reference matched the optimum on 344 rings, and the continuous sizing rule adapted from wang et al. matched it on 241. raven took about five times as long as the golden-section method to size a ring in python.

![Exact optimum recovery by hop count and median Python sizing time per ring](../results/sizing-comparison.png)

**figure 1.** panel a compares each method with exhaustive integer search on the same profitable rings. panel b includes all 900 rings. each marker is the median of five seed-level timings, and each line spans their observed range. each seed timing is the median of nine warmed batches of 180 rings. the timer covers sizing both directions with routes already prepared. method order rotates between batches.

| Sizing method | Exact matches / 746 | Share of total optimal gross profit | Worst shortfall, raw units | Time per ring |
|---|---:|---:|---:|---:|
| Raven | 744 (99.7%) | 99.996% | 1 | 42.35 µs |
| Flashbots golden section | 344 (46.1%) | 98.340% | 13 | 8.35 µs |
| Wang et al. closed form | 241 (32.3%) | 95.342% | 28 | 2.51 µs |
| Exhaustive integer search | 746 (100%) | 100% | 0 | — |

the gap between exact matches and profit share matters. the flashbots rule missed the optimum on 402 rings yet recovered 98.34% of the available gross profit. raven improved on it in 400 paired cases and tied it in the other 346. moving from golden-section search to raven recovered another 1.66 percentage points of aggregate optimal profit.

#### whole-graph scan time

![Raven scan latency with and without pruning on sparse and dense pool graphs](../results/scan-latency.png)

**figure 2.** on sparse graphs, pruning reduced median scan time from 2.39 to 1.82 ms at 1,000 pools (24%) and from 6.96 to 5.37 ms at 3,000 pools (23%). on the dense 1,035-pool graph it reduced the median from 111.28 to 101.30 ms (9%). each workload includes five seeds and 11 timed solves per seed per mode, with a three-hop limit. both modes returned identical opportunities. this experiment measures raven's own pruning contribution.

![Matched pool updates and median full-ranking times](../results/cache-updates.png)

median milliseconds from 15 in-memory runs per method and scenario. the final two columns time full rankings from exactly the same input as the automatic policy.

| Change from the first snapshot | Affected of 736 routes | Sizer calls with automatic replay | Automatic replay | Clear quotes and re-evaluate | Fresh pruned scan |
|---|---:|---:|---:|---:|---:|
| Four lightly used pools | 70 | 4 | 0.84 ms | 5.29 ms | 4.90 ms |
| Four heavily used pools | 424 | 36 | 5.65 ms | 8.01 ms | 7.64 ms |
| Sixteen seeded on-route pools | 554 | 32 | 5.21 ms | 6.72 ms | 6.07 ms |
| Sixteen pools outside all eligible routes | 0 | 0 | 0.065 ms | 0.066 ms | 5.96 ms |
| Actual transition, 43 changed pools | 698 | 56 | 9.18 ms | 9.49 ms | 8.96 ms |

on the actual transition, replay retained 38 quotes but saved only three sizing calls (56 versus 59). the fresh pruned scan had the lowest median here. the middle half of automatic replay timings spanned 9.12 to 9.34 ms, versus 8.91 to 9.09 ms for the fresh pruned scan. building and first querying the index took a separate median of 6.73 ms for this row. repeating an observation on the same machine measures timing variability. opportunity lifetime and performance across consecutive blocks remain unmeasured.

### ethereum mainnet replay, 4 december 2026

can choosing the trade size change which route wins? across two consecutive ethereum blocks, sizing every eligible weth round trip found a route quoting **2.21 times** the gross profit of the route with the best marginal rate. both exchanges' routers reproduced the winning quote exactly. **zero routes covered estimated gas** under the project's existing cost model.

#### best advertised rate versus best sized quote

the search allowed up to four swaps and at most one weth as input. of the 736 eligible directed round trips, the same 137 returned a positive gross quote at both blocks. the winning route was **weth → mkr → sil → usdt → weth**, using uniswap, sushiswap, sushiswap, then uniswap.

| Selection rule | Marginal return after pool fees | Input, WETH | Gross profit at that input, WETH |
| --- | ---: | ---: | ---: |
| Highest marginal rate, then size that route | 5.5949% | 0.010255822411161648 | 0.000283010726647499 |
| Size all eligible routes and rank their verified profits | 3.9688% | 0.031777232572435449 | 0.000624444723985381 |

the higher rate applied to a very small trade. the second route could take about three times as much weth at its chosen size and return more total profit. its final output was 0.032401677296420830 weth. eight read-only router calls, four per block, agreed with every hop to the smallest token unit. the solver's upper bound on gross profit across every eligible route was just 29,020 wei above this quote. these were two observations of the same quote. [Routes, integer outputs and upper bounds](../results/live-mainnet-2026-12-04/solver-replay.json) · [Router addresses, call parameters and responses](../results/live-mainnet-2026-12-04/router-quotes.json)

| Winner at each block | Estimated gas cost, ETH | Estimated profit after gas, ETH equivalent |
| --- | ---: | ---: |
| 26,559,139 | 0.001492642816000000 | −0.000868198092014619 |
| 26,559,140 | 0.001486343976400000 | −0.000861899252414619 |

even a two-swap route would cost at least 0.000854647786430000 eth in the cheaper block under these assumptions. that exceeds the global gross-profit upper bound of 0.000624444724014401 weth, ruling out a positive modeled net return anywhere in the catalog. the router reads verify prices. gas consumption, token transfers, transaction inclusion and realized profit were unmeasured. the run submitted no transaction.

#### what did the index save?

only one of the 300 pools changed reserves. it appeared on 80 of the 736 routes. the index reused 656 cached route evaluations, rechecked 80 and ran trade sizing for six. its complete second-block ranking and profit bounds matched a fresh exhaustive scan.

| Offline solver operation | Median | Observed range |
| --- | ---: | ---: |
| Build the index and rank the first block | 39.44 ms | 38.97–44.75 ms |
| Rank the second block from scratch with pruning | 38.00 ms | 37.83–39.27 ms |
| Update the existing index and rank the second block | 2.76 ms | 2.70–3.34 ms |

the warm update was 13.77 times faster on this single transition. the benchmark alternated method order, discarded one warm-up per method and timed 16 in-memory trials per method on arm64 macos with python 3.11.16. rpc, disk i/o and result verification were outside the timer. the index's first-block setup is reported separately. an earlier 43-pool change made the fresh scan slightly faster, illustrating how the result depends on which routes an update touches. [Raw timings](../results/live-mainnet-2026-12-04/solver-replay.json) · [Earlier cache experiment](#when-should-a-replay-reuse-old-quotes)

### rust and python reserve capture

at ethereum block 26,553,595, the former python catalog capture reproduced the rust snapshot for all 300 pools. python independently confirmed each pool through its factory and fetched both reserves at the same block hash. token addresses came from the shared catalog.

![Six reserve-refresh measurements for Rust and Python](../results/capture-latency.png)

| Known-pool reserve refresh | Rust M1 | Original Python reader |
|---|---:|---:|
| Median elapsed | 0.367 s | 13.833 s |
| Observed range | 0.332–0.443 s | 0.932–18.676 s |
| Logical HTTP batches per refresh | 3 | 30 |
| Reserve values matching the snapshot | 600/600 | 600/600 |

**discovery.** rust examined the first 1,000 factory entries on each exchange and selected 300 of the 1,752 priceable pools in 9.739 s. python refreshed and factory-checked the 300 supplied catalog entries in a single 2.742 s run before the timing series. its usual discovery service, geckoterminal, returned http 429. an end-to-end speed ratio or comparison of pools selected by the two discovery methods therefore remains open.

**arbitrage.** on rust's snapshot, both modes of the original python solver returned the same report. with up to three hops and a 1 weth input cap, it found 16 positive modeled routes. the best gross gain was 0.00000485758452282 weth and equalled the solver's upper bound. gas and execution are outside this calculation. rust m1 implements capture only.

## limitations and next steps

**final measurements pending.** the proposed change pairs each route with its exact reverse through the same pools. if the product of fee-free reserve ratios in one direction is $Q$, and the product of fee multipliers is $F$, the two marginal rates are $FQ$ and $F/Q$. computing $Q$ once screens both directions. each qualifying direction still needs its own integer quote. the current implementation screens each direction separately.

after the design is frozen, the final comparison will hold the input cap, four-hop limit, sizer and snapshots fixed. it will check the complete ranking against exhaustive route enumeration, then record the number of route checks, sizing calls and full-update latency for paired and unpaired replay. a separate four-hop scaling run will report pool and route counts together. the question is whether fewer marginal-rate calculations save enough time to improve the full ranking once cache maintenance and sizing are included.

### finding arbitrage as the graph changes

cross-field research and offline experiments on the raven scanner, 4 december 2026

**i would build a monitor that explains which profitable loops appeared or disappeared at each block.** a single successful quote proves that a loop is profitable. proving that it has stopped being profitable takes more work. that asymmetry gives the system a reason to remember the previous block and gives the project a meaningful correctness test. for finding the single highest verified profit under time pressure, my first candidates would be an immediate quote of the previous leaders and a search that prunes whole families of routes.

#### further ideas that answer different questions

| Field | Transfer | What would establish value |
| --- | --- | --- |
| Graphics and computational geometry | For parallel one-hop pools in the same direction, compare the intercept and slope of x/output(x). A pool dominated on both coefficients can be replaced at every input size. Keep two-swap loops separate because the proposed substitute can be the return pool. [Edelsbrunner, Guibas and Sharir](https://pub.ista.ac.at/~edels/Papers/1989-05-EnvelopeAlgorithms.pdf) | On each real block 287 of 736 eligible loops contained a dominated leg and both observed winners survived. This preserves the best attainable value under the stated substitution rule. Full listings require the dominated routes. For parity with a bounded sizing heuristic, verify the substitute at the original input as well. |
| Incremental robot navigation | Propagate a changed return-rate bound one layer backwards only when its numerical value changes. [Koenig, Likhachev and Furcy](https://www.cs.cmu.edu/~maxim/files/aij04.pdf) | 125 of 750 nontrivial marginal return-rate entries differed across the two blocks. This counts changed answers. An efficient repair implementation must also measure the work of discovering which entries changed. |
| Anytime AI search | By a deadline report both the best verified trade and how much the remaining search could possibly improve it. [Hansen and Zhou](https://doi.org/10.1613/jair.2096) | A valid global gap must cover unexplored branches **and** unresolved sizing bounds on already visited routes. Measure the gap at 1, 5, 10 and 50 ms. Raven’s existing deadline traces report achieved profit. A live certified gap remains a proposal. |
| Epidemic sensor placement | Use earlier blocks to choose a short list of complementary routes. A route gains a slot if it adds profit on blocks where the other shortlisted routes were weak. [Leskovec et al., KDD](https://www-cs.stanford.edu/~jure/pubs/detect-kdd07.pdf) | Compare against the previous winner and the previous top three on held-out, consecutive blocks. Model success would require higher early verified profit after charging scheduling time. Two snapshots cannot establish predictive accuracy. |

the immediate claim supported by these pilots is that the second snapshot can often be answered with less work and the same verified answer. consecutive-block latency, sustained memory costs, opportunity lifetimes, predictive accuracy and realised trading profit remain open.

#### scope and reproduction

small synthetic reserves expose the effect of rounding. the six-pool ethereum replay at block 23,275,492 had zero attainable gross profit. the planned 1,000-block archive sample is absent. ranking production searchers or estimating realized net profit would require matched historical opportunities, execution costs and native end-to-end timing.

## time spent

## references

#### data sources

discovery reads pair identities from the configured ethereum factories. pool reserves come from the pair contracts at the same block hash. [Uniswap V2 core contracts](https://github.com/Uniswap/v2-core/tree/master/contracts) · [Sushi V2 contracts](https://github.com/sushiswap/v2-core/tree/master/contracts) · [EIP-1898](https://eips.ethereum.org/EIPS/eip-1898)

#### research sources

the papers motivated individual algorithmic choices. the measurements in this repository come from its own implementation, snapshots and synthetic experiments.

- luo et al. use colour coding and dynamic programming to find bounded negative cycles. raven applies the idea to fee-adjusted rates, anchors the search in a chosen token and verifies finite trade sizes on integer reserves. [RICH, PVLDB 2025](https://www.vldb.org/pvldb/vol18/p4081-luo.pdf)
- luo et al. study path indexing for exchange routing between a source and target. raven indexes closed cycles, tracks the pools each route depends on and caches independently sized quotes by exact cap. [ORDER, ACM](https://doi.org/10.1145/3802097)
- xu et al. use core assets and a shortcut index for nonlinear token routing and allocation across paths. raven takes the core-and-shortcuts idea, retains all eligible route segments and directs the entire trade through one cycle. [PRIME, section V](https://arxiv.org/html/2603.08337v1)
- mclaughlin et al. revisited historical ethereum exchange cycles that contained an exchange updated in the prior block. their study informed the reserve-update comparison here. [USENIX Security 2023, section 4](https://www.usenix.org/system/files/usenixsecurity23-mclaughlin.pdf)
- öz et al. measured the decline in discoverable arbitrage revenue under time budgets on algorand. raven's deadline test measures verified gross profit on the supplied ethereum and synthetic snapshots, with discovery, ordering and sizing included in the clock. [Playing the MEV Game on a First-Come-First-Served Blockchain, section III](https://www.cs.cit.tum.de/fileadmin/w00cfj/sebis/publications/2024/Oz24c.pdf)

## appendix: development log

### ai contribution log

#### rust m1 — ethereum pool snapshots

the student chose rust and approved the data milestone. codex wrote the snapshot cli, contract config, discovery and ranking code, binary writer and offline checks. the rust math and route-search milestones are pending student review.

codex captured the [snapshot summary](../data/snapshot_26553531.json) and [binary](../data/snapshot_26553531.bin) on ethereum mainnet using a public rpc. the first 1,000 factory indices on each exchange supplied the candidate set. the ranking uses weth-side reserves for weth pairs. for other pairs it values each reserve through the deepest direct weth market in the sample and uses the smaller estimate. two tokens returned no usable decimals. raw reserve values are preserved.

the first fixture request at an old block received http 403. codex recorded a recent finalized block instead, verified the aggregate response against direct reads at that hash, and added a test against the saved usdc/weth reserves.

from the repository root, run the offline checks with `cargo test --locked`. to take a fresh snapshot with `RPC_URL` set, run `cargo run --locked -- snapshot --pools 300`. add `--block <number>` for historical state or `--per-factory <count>` to change the candidate budget. use `--all-pairs` for full factory coverage. use `--output <directory>` to compare captures of the same block.

#### rust m1 comparison with python

codex added the benchmark adapters and ran both readers on block 26,553,595. during validation, codex corrected a list-versus-tuple assertion in the benchmark. the old catalog capture confirmed the 300 pools independently, and the original solver ran on the rust data. the timing samples and default-discovery limitation are in the [comparison](#rust-and-python-reserve-capture).
