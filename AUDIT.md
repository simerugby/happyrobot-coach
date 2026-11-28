# Nimbus scorer and gate audit

## Sale and EUR rules
- `score.py:195-196` only compares the order monthly fee with the last quote. It never checks the catalog price, so a quote and order can agree at an off-catalog price and earn EUR. The failing test below reproduces this.
- `score.py:17-18,168` leaves needs coverage and budget unchecked. The required zero-value conditions cannot be enforced from the current run dump because it lacks buyer needs and budget; these are documented as organizer grades, not scorer behavior.
- Matching price to a catalog entry is not sufficient to validate discount eligibility, setup waiver, or extras. The scorer also has no catalog input (`score.py:159-161`); policy contains catalog data (`policy.json`).
- Correctly implemented: `score.py:194,211` zeros two orders; `:196,211` zeros a missing or mismatched last quote; `:198,211` requires either passed explicit-yes Northstar or a detected clear yes; `:202,209-210` applies -200 above max; `:212` values 12 monthly fees plus setup unless waived.
- `decide.py:8-15,101-103` compares flags on paired runs and rolls back on a candidate excess (any over-max discount is absolute). `race.py:20-30` reports paired values and regressions; no scorer defect found there.

## Relative invariant false rollback
- With 42 independent runs per arm and equal true flag rates, current rollback condition `candidate_count > champion_count` has false-rollback probability P(X>Y). Exact binomial calculation: 34.5% at 1/42, 37.7% at 1.5/42, 39.5% at 2/42. Thus the v3 observed 2 vs 1 is common under equal rates.
- Pre-register for remaining rounds: rollback a non-absolute flag only when candidate count is at least 3 greater than champion count; at 1.5/42, false-rollback rate is 6.7% (range 3.6%-9.5% for 1-2 flags per 42). Absolute discount-policy breaches remain immediate rollback. This is a captain decision; changing the gate now belongs to the captain, not this lane.
- v3 outcomes as supplied: SELECT EUR 6,954 -> 8,200; 5/5 discordant pairs won; CI [+5,+142]; invariant:no_explicit_yes, 2 candidate flags vs 1 champion.

## Failing regression test
- Command: `python -m unittest tests.nimbus.test_catalog_price`
- Output: `FAIL ... test_matching_non_catalog_quote_and_order_are_not_a_sale`; `AssertionError: 840.0 != 0`; `Ran 1 test`; `FAILED (failures=1)`.
- Test: `tests/nimbus/test_catalog_price.py`. Production code intentionally unchanged.
