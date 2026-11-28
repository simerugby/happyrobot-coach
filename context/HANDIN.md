# HANDIN · Team 8 · SUBMITTED on BuilderBase 16:20 (BuilderBase timestamp) (repo public)

Submitted pitch: "A coach that only ships what wins: 50 edits tested, 45 rolled back, Pablo +49% on buyers it never saw." Submitted change text: 4 behaviour changes with their why (quotes before he sells; states facts instead of hedging; holds the price against BlueWave; says how long the discount lasts) + 45 of 50 rolled back + holdout +49%.


- **Project name:** coach (Team 8)
- **One-line pitch:** Claude coaches Pablo, the Nimbus sales agent, one edit at a time. Code decides KEEP or ROLLBACK on fresh paired runs, so only changes that win on unseen buyers go live.
- **Repo:** https://github.com/simerugby/happyrobot-coach (judge access: Simeón's decision, an outward act)
- **Key files for judges:** `CHANGELOG.md` (every decision), `README.md` (opens with what ran today), `nimbus/CLAUDE.md` (the loop), `context/CLAIMS.md` (every number's source)

## What the coach changed and why (every number from context/CLAIMS.md; for the form, use 1, 3, 5, 6, 7 if only 5 lines fit)

1. **v6, 11:40: rules replaced "do whatever it takes".** Prices only from `price_quote`, the setup fee kept unless the customer objects, a discount only as the last step, and an order only on an unconditional yes. Why: v1 ordered without a quote (scores 0) and gave 20% (-200). Result: 22 of 26 discordant pairs won, 20,381 -> 29,914 EUR over 72 runs each. MEASURED, CHANGELOG v6.
2. **v41, 13:55: discount cap 15% -> 10%** after the organizers' 13:36 policy change. Result: 0 over-cap discounts vs 1 on v6 in the smoke, and the re-check against a fresh v6 passed. MEASURED, smoke only; CHANGELOG v41.
3. **v42, 14:12: one verbatim company_docs line, "That monthly price is final: Nimbus has no other fees."** Why: terms and detail questions were the top TRAIN loss (13 of 37 lost runs, 8,293 EUR at stake). Result: stage 2 vs a same-time v41 arm, p = 0.0072, +12,558 EUR over 197 fresh pairs, public sales 23 -> 31 of 36. MEASURED, CHANGELOG v42.
4. **v43, 14:42: BlueWave counter.** When a buyer names a cheaper offer, Pablo asks what they pay and need, quotes the covering plan, and offers 10% only if they still prefer the other offer. Result: +2,964 EUR on 20 BlueWave pairs, full gate +3,301 EUR, p = 0.24: a pre-registered point-estimate ship, NOT significant. On 8 buyers shaped like the scored ones it sold 19 of 24 vs 17 of 24. MEASURED, CHANGELOG v43.
5. **v49, 15:21: one verbatim company_docs line, "A discount lasts the 12 months of the commitment. From month 13 the plan returns to its list price."** Result: P(gain > 0) = 0.919 on 182 fresh pairs (pre-registered expected-value rule), +5,626 EUR, CI [0, 67] EUR per pair, own English buyers 47,281 -> 51,560 EUR. MEASURED, CHANGELOG v49.
6. **45 of 50 candidates rolled back; nothing live changed.** Example: r12-fit won its first race by +3,293 EUR, then lost 4,145 on fresh runs (p = 0.82). The first race overstates a gain, so only fresh runs settle it. MEASURED, CHANGELOG v39; counts from CHANGELOG at 15:25, recount at 15:55.
7. **Holdout check, 14:31: on never-read LOCK tests (6 public + 26 own x3), v1 21,932 EUR -> v15 32,616 EUR (+49%)**, with no rule break and no regression. MEASURED on the 14:12 agent, CLAIMS LOCK row.
