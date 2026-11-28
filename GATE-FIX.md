Relative invariants now roll back only when candidate_count - champion_count >= relative_flag_margin, defaulting to 3.
Absolute discount_over_max flags remain immediate on every candidate run with an order, including unpaired repeats, candidate-only tests, and LOCK runs.
The loader retains filename repeat numbers; EUR pairs and relative-flag counts match by (test, repeat), including gaps and unordered inputs.
The audit estimates a 6.7% false-rollback rate (about 7%) per relative flag per look at 1.5/42, assuming independent equal-rate binomial arms with 42 runs each.
The captain adds this exact top-level line to nimbus/prereg.json; this branch leaves that file unchanged:
`"relative_flag_margin": 3,`
`python -I -m unittest discover -s tests/nimbus -t .`: `Ran 55 tests in 0.140s` / `OK`.
Regressions failed before each fix, including the CLI reproduction of repeat gaps.
`python -I tools/check.py fast`: `FAIL tests=726 failures=8 errors=79 skipped=11`; Ruff and held-out fixtures are unavailable on this machine.
Per orchestration, the 55 passing Nimbus tests are this branch's gate; the fast tier needs the captain's local holdout store and Ruff.
The captain decides whether to merge and amend the prereg; no deployment or merge was performed.
