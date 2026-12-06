# ai usage

i used codex to draft the python solver, write tests and benchmarks, compare approaches from the papers, and run the checks on saved ethereum data. i also used it to edit the write-up and draft this disclosure. one decision i made was to keep a single pool collector in rust. codex moved the remaining capture features over from python and checked that the rust export matched both saved 300-pool catalogs.

one mistake was how the cli described the difference between two routes. the early output called it the profit gained by switching routes. that wording assumed the solver had found the best possible input for each route. with a larger input budget, the sizing search can stop while there are still amounts worth checking. the cli now reports the difference between the two profits it actually verified and shows the highest profit still possible under its bound. a regression test covers a case where that gap stays open.
