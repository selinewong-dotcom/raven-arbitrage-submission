# Finding arbitrage as the graph changes

Cross-field research and offline experiments on the Raven scanner, 4 December 2026

**I would build a monitor that explains which profitable loops appeared or disappeared at each block.** A single successful quote proves that a loop is profitable. Proving that it has stopped being profitable takes more work. That asymmetry gives the system a reason to remember the previous block and gives the project a meaningful correctness test. For finding the single highest verified profit under time pressure, my first candidates would be an immediate quote of the previous leaders and a search that prunes whole families of routes.

## The question and the available evidence

At block *t*, tokens are vertices. A pool contributes one directed swap in each direction. Each swap maps an integer amount in to an integer amount out. That function changes with the reserves, the pool fee and the size of the trade. Raven examines simple two- to four-swap loops returning to WETH, with up to one WETH of input in these experiments. Each loop uses a single snapshot for all of its swaps. The temporal part is comparing the answers as snapshots change. A journey that buys using yesterday’s reserves and sells using today’s would answer a different question.

The project already has the RICH-inspired colour search, ORDER-inspired index, PRIME-inspired shortcuts and a bounded integer trade sizer. The methods below were explored in independent research scripts. The timings and counts below are Raven measurements. The linked papers supply the ideas. Each measured profit is before gas and reflects the saved reserves.

Blocks 26,553,531 and 26,553,595 contained the same 300 pools and 254 tokens, supporting 736 eligible oriented loops. Of the 300 pools, 43 changed reserves. Those pools appeared in 698 loops. The experiment covers **one transition across 64 blocks**. The intermediate blocks were not observed.

| Status at the first and second endpoints | Routes |
| --- | ---: |
| Profitable at both | 32 |
| Became profitable by the second endpoint | 27 |
| Ceased to be profitable by the second endpoint | 5 |
| Profitable at neither | 672 |

The totals went from 37 to 59. The first block’s winning loop was fourth on the second block. The second block’s winner had been fourth on the first. We cannot tell whether any of the 32 routes stayed profitable for the whole interval. Here the reference sizer settled every profitability sign. On another snapshot the proper output for a route with no positive witness and a positive remaining upper bound is **unresolved**.

## 1. Distributed monitoring and statistical feature selection

**Keep evidence for each answer.** Babcock and Olston monitor changing top-K answers using local constraints. Sharfman, Schuster and Keren ask when local changes can certify that a global threshold has not been crossed. Fercoq, Gramfort and Salmon rule out statistical features safely as related optimisation problems are solved. These papers suggest two different proofs for Raven. [Distributed Top-K Monitoring](https://citeseerx.ist.psu.edu/document?doi=cb4ba41fd39bfbb7a4704869fd953a8b3cc3e1c5&repid=rep1&type=pdf) · [Geometric monitoring](https://cs.haifa.ac.il/~dkeren/mypapers/Sharfman-Schuster-Keren-Sigmod06.pdf) · [Safe screening for the Lasso, §3.3](https://proceedings.mlr.press/v37/fercoq15.html)

For **all profitable routes**, store a successful input size. At the next snapshot, re-quote that size. A positive outcome settles the route’s status. A failed quote triggers further checks because a different size might still work. For a negative result, an upper bound of zero suffices. In the 0.10% reserve-band experiment, the 736 cases split into 38 unchanged, 28 proved positive by their old inputs, 127 ruled out by saved bounds, 515 ruled out by current marginal rates, and 28 sent for full evaluation. The reference scanner sent 59 marginal-positive routes for sizing. Both produced exactly the same 59 positive identities, with zero unresolved signs. One previously profitable route failed at its old size and succeeded at a new size. This shortcut finds status changes. An exact new ranking of all 59 verified profits needs additional sizing.

For **the best route**, quote the previous winner to establish an achievable threshold. Its old input earned 10,255,847,721,942 wei on the second block, or 88.73% of the best verified profit of 11,558,056,192,441 wei. Trying the previous top three at their old sizes reached 96.98%. Trying the previous top four reached 97.81%, including the new winning route.

The screening pilot bounds how much each directed swap could have improved after reserves changed. For an old unrounded swap and a new one, their output ratio is a ratio of two linear functions of input. The larger endpoint ratio, rounded upwards and at least one, is a safe multiplier. The swap functions are increasing and concave from zero, so the product of the multipliers safely inflates the old composed route curve. Check whether that optimistic curve can yield as much as the new verified threshold at any allowed size. The test reduces to a quadratic inequality. Preserve ties and re-quote survivors at current reserves.

The test visited **all 736 routes and retained four**, exactly the same four as recomputing all fresh continuous ceilings against that threshold. All four were checked with the existing sizer, recovering the reference winner. The median filtering stage took **0.83 ms** with old curves versus **2.07 ms** when composing fresh curves and applying the same threshold test. This was a 151-repeat, interleaved microbenchmark on prepared data. It excludes topology construction, prior curve preparation and survivor sizing. A simpler conservative drift allowance retained 613 routes. The shape of the bound matters.

## 2. Vehicle routing and robot planning

**Reject a whole set of itineraries after inspecting their common first leg.** Righini and Salani bound elementary vehicle routes by solving a relaxed path problem. Lazy robot planners evaluate an expensive check only when it might change the answer. A common prefix in Raven can represent many legal loops. [Righini and Salani, Networks](https://expertise.unimi.it/resource/item/73317?language=en_US) · [Dellin and Srinivasa, ICAPS](https://personalrobotics.cs.washington.edu/publications/dellin2016lazysp/) · [Tolpin et al., IJCAI](https://www.ijcai.org/Proceedings/13/Abstracts/106.html)

Suppose a route’s first swaps can deliver at most F(x) tokens from x WETH base units. Let M bound the remaining exchange rate back to WETH within the hop limit. Every completion earns at most M × F(x) − x. Maximising that expression over the input cap bounds the entire branch. Allowing repeated vertices to calculate M makes the ceiling optimistic. The search still enforces distinct pools and intermediate tokens when constructing a real route.

On the second block the existing cold top-one index took **5.29 ms** median. Screening individual routes by marginal rate first took **3.62 ms**. The best-first prefix search took **1.53 ms**. The prefix version expanded six partial paths beyond the root, calculated 17 nonlinear bounds after the inexpensive sign test and sized one complete trade. It also paid for building the return-rate table and inspecting edges. These costs are included in the elapsed time. All methods returned the same route, input and output. Results use 11 rotated repetitions after a warm-up. The prefix and staged methods also matched exhaustive search on 180 small graph and hop-limit cases with exhaustive integer sizing. The outcome depends on how tight the relaxed return rates are.

## 3. Web search and animated graphics

**Share the cost of ruling out the ways home.** Block-Max retrieval skips groups of documents whose highest possible score is below the current threshold. In ray tracing, a hierarchy lets a renderer discard groups of surfaces. After objects move, bounds can be repaired locally. [Ding and Suel, SIGIR](https://research.engineering.nyu.edu/~suel/papers/bmw.pdf) · [Yoon, Curtis and Manocha, Eurographics](https://gamma-web.iacs.umd.edu/SR/)

For Raven, group continuations by their current token and remaining hop count. Every unrounded V2 suffix with common endpoints can be written as x/(u + v × x). Taking the smallest u and smallest v from the group gives a single optimistic curve, even if those coefficients belong to different routes. A curve that combines two routes' strengths is safe but can be too generous. The search expands real edges and verifies a real integer trade before reporting profit.

A cold prototype checked **four complete-route ceilings versus 736** on each real block. It still did 288 prefix checks and 928 edge/curve compositions on each, and sized one winning route. On the second block its paired median was **2.65 ms versus 5.30 ms** for the cold index, across ten alternating runs. A separate update experiment used **276 curve compositions versus 928** for rebuilding the table. It recalculated 134 of 747 non-anchor entries and reproduced every bound and the new winning quote. The update figure measures work. The two cold search experiments were timed separately.

## 4. Molecular dynamics

**Give each pool a buffer around its reserves.** Molecular simulations reuse neighbour lists while particles move within a permitted range. For Raven, prepare each directed swap’s most generous price for the allowed buffer by lowering the input-side reserve and raising the output-side reserve. If subsequent reserves still satisfy those directional inequalities and fees match, the old ceiling remains valid. Any breach forces a fresh check. [Chialvo and Debenedetti, Computer Physics Communications](https://doi.org/10.1016/0010-4655(90)90007-N)

In the second snapshot the pilot re-sized the old winner to establish an attainable threshold. A buffer of **0.25%** then let 242 of 736 routes skip a fresh bound calculation. A **0.10%** buffer skipped 190. A **1%** buffer skipped zero. Narrow buffers frequently break, while generous buffers promise so much potential profit that few rivals can be excluded. The pilot paid to build 736 ceilings at the first block for each tested width. Width selection needs a separate calibration period and overhead-inclusive timing.

## 5. SQL query optimisation

**Calculate a shared two-swap segment once.** Multi-query database optimisers identify expressions used by several query plans and decide which intermediate results to retain. In Raven, different round trips often contain exactly the same directed swaps. [Sellis, Multiple-Query Optimization](https://www.cs.cmu.edu/~natassa/courses/15-721/papers/sellis88.pdf) · [Roy et al., SIGMOD](https://arxiv.org/abs/cs/9910021)

The pilot split each route near the middle and indexed identical two-swap halves by pool ID and direction. The 736 routes contained only 161 distinct two-swap halves. When reserves changed, reusing those halves reduced curve compositions from **1,940 to 829** versus already limiting recomputation to affected routes. All 736 resulting curves matched a fresh calculation exactly. Integer trade execution still rounds at each original hop. Key construction, lookups and memory can outweigh the arithmetic saved in a sparse graph.

## 6. Road traffic and parametric query planning

**Keep multiple plausible routes when their ranking depends on a quantity.** In time-dependent road routing the fastest path can change with departure time. In database planning the best plan can change with resources. Raven’s analogous parameter is starting amount. A shallow pool can have the best advertised exchange rate and lose badly at larger sizes. [Delling, Time-Dependent SHARC-Routing](https://i11www.iti.kit.edu/extra/publications/d-tdsr-08.pdf) · [Ioannidis et al., Parametric Query Optimization](https://vldb.org/conf/1992/P103.PDF) · [Strasser et al., exact time-dependent routing](https://doi.org/10.4230/LIPIcs.ESA.2020.81)

Alongside the marginal-rate winner for a colour-search state, retain the prefixes delivering the greatest rounded output at 0.1%, 1%, 10% and 100% of the input cap. Search their union, then size candidates with the usual solver. In the shallow/deep-pool regression example, the original sample verified zero profit and the augmented sample recovered the full reference’s **828 raw units**. On the dense synthetic graph it found **250 versus 195 of 1,095** positive routes with seed 2026, and **239 versus 201 of 872** with seed 2027. Both variants found the same best profit on these dense graphs. The four-size version found **zero additional positives on either Ethereum snapshot**. It trades additional search work for better candidate coverage and still samples colours and sizes.

## Further ideas that answer different questions

| Field | Transfer | What would establish value |
| --- | --- | --- |
| Graphics and computational geometry | For parallel one-hop pools in the same direction, compare the intercept and slope of x/output(x). A pool dominated on both coefficients can be replaced at every input size. Keep two-swap loops separate because the proposed substitute can be the return pool. [Edelsbrunner, Guibas and Sharir](https://pub.ista.ac.at/~edels/Papers/1989-05-EnvelopeAlgorithms.pdf) | On each real block 287 of 736 eligible loops contained a dominated leg and both observed winners survived. This preserves the best attainable value under the stated substitution rule. Full listings require the dominated routes. For parity with a bounded sizing heuristic, verify the substitute at the original input as well. |
| Incremental robot navigation | Propagate a changed return-rate bound one layer backwards only when its numerical value changes. [Koenig, Likhachev and Furcy](https://www.cs.cmu.edu/~maxim/files/aij04.pdf) | 125 of 750 nontrivial marginal return-rate entries differed across the two blocks. This counts changed answers. An efficient repair implementation must also measure the work of discovering which entries changed. |
| Anytime AI search | By a deadline report both the best verified trade and how much the remaining search could possibly improve it. [Hansen and Zhou](https://doi.org/10.1613/jair.2096) | A valid global gap must cover unexplored branches **and** unresolved sizing bounds on already visited routes. Measure the gap at 1, 5, 10 and 50 ms. Raven’s existing deadline traces report achieved profit. A live certified gap remains a proposal. |
| Epidemic sensor placement | Use earlier blocks to choose a short list of complementary routes. A route gains a slot if it adds profit on blocks where the other shortlisted routes were weak. [Leskovec et al., KDD](https://www-cs.stanford.edu/~jure/pubs/detect-kdd07.pdf) | Compare against the previous winner and the previous top three on held-out, consecutive blocks. Model success would require higher early verified profit after charging scheduling time. Two snapshots cannot establish predictive accuracy. |

## The benchmark I would put in the submission

1. Prespecify a contiguous block range for the same pool catalogue. Use an earlier chronological prefix to choose any buffer width, shortlist or threshold, then lock those choices. Include losing, zero-profit and unchanged blocks.
2. Compare a fresh full scan, the current indexed top-one mode, grouped prefix search, and previous-leader screening. For all-route status, compare against the full scan’s positive set at each block. Keep the fee model, capital cap, hops, integer sizer and tie rules fixed. Exclude RPC from solver timings and report end-to-end ingestion separately if measured.
3. Record **missed entries, false exits and unresolved signs** for the monitor. For top-one record achieved profit at each deadline, winning-route agreement, time to first positive quote, p50/p95 update-plus-query latency, memory, cold preparation and total time across the replay. Preserve ties. When the reference has no positive quote, mark profit share undefined.
4. Stress the cases most likely to overturn the result: changed hub pools, abrupt reserve or fee changes, added/removed pools, near-tied routes, a changed starting cap and small amounts with coarse rounding. Rebuild or fall back when the assumptions behind a bound fail.

The immediate claim supported by these pilots is that the second snapshot can often be answered with less work and the same verified answer. Consecutive-block latency, sustained memory costs, opportunity lifetimes, predictive accuracy and realised trading profit remain open.
