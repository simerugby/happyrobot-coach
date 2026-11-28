# Gate and scorer audit
Audited local HEAD cb11c22 against context/START-HERE.md and context/KICKOFF-INTEL.md section 1; read the requested Nimbus files, CHANGELOG, and all three Nimbus test modules.
No network, platform access, production edits, buyer-run reads, or prompt proposals; all reproductions use synthetic unit-test data.
Writing tests/nimbus/ conflicts with the explicit AUDIT-astra.md-only write limit; clarification remains pending, so the 17 failing unittest reproductions ran in memory and are not installed on disk.

Scorer mismatches and missing evidence, with observed -> required outcomes:

- Catalog: nimbus/score.py:196 checks only quote/order monthly equality and never uses policy.catalog/extras; matching fabricated prices earn 889 EUR -> 0 (`test_catalog_price_is_required`).
- Needs and budget: nimbus/score.py:168 explicitly leaves both unchecked; synthetic unmet needs and an exceeded stated ceiling each earn 877 EUR -> 0 (`test_uncovered_need_zeroes_value`, `test_over_budget_zeroes_value`).
- Consent: nimbus/score.py:198 trusts a passed Northstar even when the buyer explicitly refuses an order; 877 EUR -> 0 (`test_no_clear_yes_zeroes_value_despite_northstar`); this is a deliberate proxy limitation encoded by tests/nimbus/test_nimbus.py:78, not evidence that a real judge misgraded a run.
- Quote total: nimbus/score.py:196 ignores setup and waiver differences; changed setup earns 927 EUR -> 0 and an unquoted waiver earns 828 EUR -> 0 (`test_setup_must_match_last_quote`, `test_waiver_must_match_last_quote`).
- Quote chronology: nimbus/score.py:178 accepts a quote after the order when indices are absent or both calls share a message; 877 EUR -> 0 (`test_quote_after_order_cannot_validate_order`, `test_later_quote_in_same_message_cannot_validate_order`).
- Final fee: nimbus/score.py:155 prefers an input monthly alias over the returned final_monthly_fee; a valid discounted result scores 0 EUR -> 752.8 (`test_final_result_price_overrides_input_alias`).
- Missing order price: nimbus/score.py:181 substitutes the quote, claiming sold=True -> unknown instead of detecting missing order-price evidence (`test_order_price_cannot_be_invented_from_quote`).
- Missing setup: nimbus/score.py:212 silently substitutes zero; the catalog's unwaived setup charge is omitted, 828 EUR -> 877, or must remain unscored until verified (`test_missing_setup_is_not_free_setup`).
- Duplicate sale count: nimbus/score.py:208 and nimbus/score.py:254 count a passed Northstar as sold despite two orders; sold=True -> False, although EUR correctly becomes zero (`test_duplicate_order_is_not_a_sale`).
- Penalty precedence: nimbus/score.py:205 returns before applying a known over-max discount when Northstar or monthly evidence is missing; 0 EUR -> -200 (`test_discount_penalty_survives_missing_northstar`, `test_discount_penalty_survives_missing_monthly`).
- Earlier breaches: nimbus/score.py:175 and nimbus/score.py:189 inspect only the final order's discount; an earlier over-max order followed by a compliant duplicate scores 0 EUR -> -200 (`test_earlier_order_discount_breach_is_penalized`).
Needs/budget require authoritative outcome evidence or an explicitly incomplete local estimate; their absence cannot establish official leaderboard EUR.
The ordinary complete-data formula, setup waiver, quote-monthly mismatch zero, duplicate-order zero, and single-order discount penalty are covered by passing controls.

Gate implementation defects:

- nimbus/decide.py:64 restricts even ABSOLUTE discount checks to paired runs; an unmatched candidate breach returns need_pairs -> invariant:discount_over_max (`test_unpaired_discount_breach_still_rolls_back`).
- nimbus/score.py:227 discards repeat IDs and nimbus/decide.py:42 pairs list positions; synthetic repeat sets {1,3} versus {1,2,3} compare repeat 3 against 2, producing m=1 -> 0 (`test_repeat_numbers_survive_loading_and_pairing`).

Relative gate risk: nimbus/decide.py:66 rejects C>B without a significance threshold, hence v3's 2 flags versus 1; for independent B,C ~ Binomial(42,p), P(C>B) = (1 - sum[k=0..42] P(B=k)^2)/2.
Exact binomial evaluation gives 34.5371%, 37.7398%, 39.4844% at p=1/42, 1.5/42, 2/42; conditional on reusing the observed champion count B=1, P(C>=2) is 26.4223%, 44.5213%, 60.0597% respectively.
These are per-flag, per-look estimates under homogeneous independent runs; equal marginal rates alone do not identify the probability with paired dependence, heterogeneous buyers, reused champions, or repeated looks.
Proposal for captain pre-registration: at most four remaining candidate comparisons, each with fresh balanced 42 paired runs and exactly one relative-invariant check; for each of the three relative flags use a one-sided exact McNemar tail P(Binomial(b+c,1/2)>=b), with b=candidate-only flags and c=champion-only flags, rejecting at p<=0.05/(3*4).
Under independent exchangeable pairs this bounds relative-gate false rollback by 0.4167% per flag/comparison and 5% across all 12 checks; at the independent rates above, exact per-check rejection is 0.0002193%, 0.0023960%, 0.0102693%, with low power as the tradeoff.
Keep the absolute discount veto and EUR evidence requirements; the bound excludes those other rollback reasons, and extra candidates or relative-gate looks require a predeclared error allocation.
Changing the gate now is the captain's decision, not this lane's; do not retroactively declare v3 a KEEP: 5/5 wins give L=5.333<20, so removing its invariant veto would yield CONTINUE despite EUR 6,954 -> 8,200 and CI [+5,+142].

Validation: existing read-only Score/Decide/DumpShape/RelativeInvariant tests, excluding the filesystem-writing load-dir test: `Ran 28 tests in 0.038s; OK`; two catalog/waiver controls: `Ran 2 tests in 0.000s; OK`.
Failing invocation: `timeout 30s python -I -B -c '<in-memory stdlib unittest source>' -v`; the literal source and full traceback are in this lane's tool-call record, and all 17 test names are listed above.
Observed output: `Ran 17 tests in 0.008s` / `FAILED (failures=17)` / exit 1, with assertion failures only, no errors; no production fix was attempted.
Unfinished requirement: creating reproducible test files under tests/nimbus/ needs resolution of the contradictory write scope; this report does not claim that step is complete.
