# ai usage

i used codex to draft the python solver, write tests and benchmarks, compare approaches from the papers, and run the checks on saved ethereum data. i also used it to edit the write-up and draft this disclosure. one decision i made was to keep a single pool collector in rust. codex moved the remaining capture features over from python and checked that the rust export matched both saved 300-pool catalogs.

one mistake was how the cli described the difference between two routes. the early output called it the profit gained by switching routes. that wording assumed the solver had found the best possible input for each route. with a larger input budget, the sizing search can stop while there are still amounts worth checking. the cli now reports the difference between the two profits it actually verified and shows the highest profit still possible under its bound. a regression test covers a case where that gap stays open.

i asked codex to measure reliability of the value of 300 pools by scanning the same block with all 1,752 priceable pools. its report said the bigger set "exposed a higher modeled gross-profit route excluded by the 300-pool cutoff": 0.0153 weth in, 0.6148 weth out, ~40x return, and suggested write-up wording treating it as evidence that the 300 cutoff misses real opportunities.

40x return was suspicious + free money that size wouldn't sit in a finalised block every bot can see, the route went through a pool ranked 775th with almost no liquidity, and a quarter of all routes showed a profit. it matched mclaughlin et al.: most big-looking arbitrage fails on execution, often because of non-standard tokens. the solver math wasn't wrong; the model assumes normal tokens, and codex's framing treated a model result as a real opportunity.

what i did in regard to this finding: i tried to simulate the route on a mainnet fork, but free public endpoints blocked the historical state access it needed. so i didn't use the number as profit, and listed token filtering as my top next step.
