# Development record

Codex drafted the Python implementation, test suite, documentation, and benchmark harness in this working copy. It ran the tests and benchmarks locally, consulted the Uniswap V2 quote implementation, and compared the marble fixture against an independent exhaustive replay of every allowed trade size. Codex also assembled the six-pool historical example from the cited Ethereum receipt and checked every recorded swap output.

An early CLI label described the gap between two quoted profits as profit gained by changing routes. Review caught that the bounded sizing search can leave an unresolved gap on other inputs. The CLI now describes the difference between the two verified profits and prints an upper bound. A coarse-unit regression case checks that an unresolved sizing gap remains visible.

This records the assistance used in the working copy. The applicant can add their personal implementation decisions, checks and modifications after working through the project.

Codex developed the research comparison, including the colour-coded search, incremental path index, core-token shortcuts, top-K queries, deadline experiment, tests and benchmark tools. It consulted the original RICH, ORDER and PRIME papers to identify techniques suitable for a single-token round trip. The comparison also draws on published research on updating routes after reserve changes and measuring revenue under a time budget. The project guide links the sources and explains which ideas were adapted. [Research sources](docs/research-cycles.md#research-sources)

The checks include comparison with direct cycle enumeration, replaying every integer size on small test fixtures, and comparison against a fresh scan after state changes. Codex also documented how a sampled search can miss a route and how the integer sizing budget can leave a gap even after a complete route search.

Codex implemented the cache update experiment and the resulting replay policy. During review it found that the existing full-index counter included routes rejected before sizing. It separated those counts and checked each timed ranking against a fresh unpruned search. The experiment uses two saved market snapshots and distinguishes the observed change from controlled combinations of their reserve updates. [Experiment and measurements](results/cache-updates.md)

The applicant chose Rust as the sole pool snapshot CLI. Codex removed the former Python reader, moved its fixed-catalog refresh and route filter to Rust, and added an offline JSON export for the Python solver. The export was checked against both recorded 300-pool catalogs. The original Rust and Python capture timings remain available as historical results.

Codex ran the Rust collector against two consecutive mainnet blocks, recorded the router calls for the winning route, and benchmarked the cached and fresh solvers on the captured reserves. The report distinguishes router-verified quotes from estimated gas costs. [Live run and reproduction](results/live-mainnet-2026-12-04/README.md)
