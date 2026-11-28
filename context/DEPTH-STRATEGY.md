# DEPTH STRATEGY · afternoon

**Position at 12:50.** Board, 12:16 round: #3 of 11, 7,873 EUR, 12/20, 60%, average ticket 656 (4th). Team 09 is #1 with 8,343, 13/20. The gap is 470 EUR, under one order, inside one round's noise (about ±2.2 orders). Since v6: 19 forks, 0 KEEPs.

**What the pass found**
1. The gate is the bottleneck, not the ideas. mixture_L needs 24 of 30 discordant pairs. At 3 reps, P(KEEP) is 1-8% for +1 sale and 15% for +2 (C9). The champion arm is historical, and dumps saved before grading become run_fail (C2, C4).
2. Our ideas targeted our own buyer generator. In the public 20, competitor is 1/20, think-it-over 0/20 and Spanish 0/20, and product questions dominate (BUYERS 12:27).
3. Three layers were never touched: the engine (S1), turn timing (first buyer turn unanswered in 60/64 v6 TRAIN runs, S7) and tool SQL (an empty discount_pct means 15% off, S9).

**Scoring.** score = gain mid (hidden-30 EUR, or EUR-eq at 1 rubric step = 1,000, an assumption) × confidence (0.8 / 0.5 / 0.25) × P(KEEP) for candidates (0.63 with the two-stage gate) ÷ hours. Tie-break: altitude > depth > range.

**Top 10**
| # | move | owner | clock | score |
|---|---|---|---|---|
| 1 | Engineer questions: model (S1), initial-message delay (S7), budget meaning (S14) | Simeón | 12:52, answers by 13:10 | 5,600 |
| 2 | S15 Twin facts + claims linter | scout | 12:55-13:25 | 640 |
| 3 | C12 3-arm LOCK + staged rollback | coach | amendment 14:50, LOCK 15:00, verdict 15:30 | 575 |
| 4 | C11 content-hash read-back | companion, coach | 13:00-13:30, rehearsal 13:40 | 507 |
| 5 | C9+C10 two-stage race | coach (Simeón's yes) | A/A 13:00, amendment 13:30, race 7 13:35 | 500 |
| 6 | C15 STATE parser + bus protocol | companion | 12:55-13:20 | 480 |
| 7 | S13 length guardrail | scout | 13:25, then each rung | 480 |
| 8 | S7 greeting delay (S3 on a no) | coach | smoke 13:15, race 7 | 462 |
| 9 | C4 graded-before-save + allocation | coach | 12:55-13:05, in the 13:30 amendment | 400 |
| 10 | C5 honest CHANGELOG labels | companion | 13:20-13:45 | 400 |

Race 7 also carries C2, S6, the S1 arms (on a yes) and S2+S12. Race 8 carries C7's bundle, S9 and the best pre-screened card.

**Clock**
- 12:50: decide the race-5/6 leftovers at their pre-registered looks. Merge nacho-own-2, then prereg --own.
- 13:00-13:45, lunch (the loop keeps running): C4, C9 A/A, the amendment. Simeón's yes at 13:30.
- 13:35: race 7, rung 1. Rung 2 at 13:50, stage 2 at 14:00-14:15, KEEP read back by 14:20.
- 14:15: race 8. Last deployable KEEP at 14:55.
- 15:00: LOCK. Verdict at 15:30, rollback if needed.
- 15:40: final deploy + read-back GO, then the health check. 15:50: loop stop. Nothing after 15:55. Hand-in by 15:55 (form deadline 16:15).

**Kill lines**
- No re-race of a lost wording without a new mechanism or layer: surplus line (v14, v26), facts sections (v2, v9), discovery questions (v4, v13, v18, v21, v27), sentence caps (v5, v20, v23), phrase bans (v22, v25).
- No competitor or think-it-over candidates (public 1/20 and 0/20).
- No hand-dropped CONTINUEs: every drop is a rung verdict.
- From race 8, nothing races without passing a pre-screen at the failure turn.
- No upsell race, no "End call after this tool", no UI hand edits.
- No decision from the board, and no merge timed to re-roll a round.
- No multi-agent synthesis runs (about 1.05M tokens last time).
- No gate change after 14:15 except the LOCK amendment.

**Anti-overfit rules**
1. Decider: public SELECT + own SELECT English; Spanish report-only; a public lift without an own lift is no KEEP.
2. A target path must be seen in public TRAIN (C6). Twin-only paths do not race.
3. No persona wording; every fact has a twin_facts.json row id or a price_quote field; invented-claim rate at or below v6's.
4. Selection and confirmation never share runs; the champion runs alongside every race.
5. Gate checks are never loosened: the invariant rule stays; stage 2 needs Simeón's yes and an A/A false-KEEP of 5% or less.
6. LOCK runs once, unread, reported with and without the own tests two lanes displayed (O-01..O-17).
7. The board is a health check only.

**Most likely to take #1 on the public board: S6 true answers** (after r6-nofees). Product questions are the public 20's main objection, and plain truth sells within the same buyer: P-010 34/37 vs 1/37 hedged. One more such sale covers the 470 EUR gap. It needs C9+C10 to be seen.

**Most likely to win the hidden 30: the S1 engine arms**, if the engineer says yes: the only change that reaches all 30 buyers with no persona content and the prompt untouched, and a Claude arm gives the demo its sponsor line. On a no, S6.

**Fixes applied.** Stale numbers corrected; gate-loosening steps removed (C9 invariant change, C10 flag override); C11 hashes via get_node_schema; C14 writes tools/board_feed.py; C6 and S17 leave the coach.

**Disclosure.** Checking S7, the synthesizer counted role order (no text) over four run folders, SELECT included; no number from it is used.

## Rejected or merged rows
- S5 · Objection handling (competitor, partner deferral). Fails T6 and T4. The competitor half repeats r6-price-hold (in flight) and the deferral half repeats r5-noexit (in flight; it is also IDEAS batch 1 #3 addition a). The types it targets show up 1 time in 20 (competitor) and 0 in 20 (think it over) among the public buyers (BUYERS 12:27), so its hidden-30 gain would not carry over. Parked until own SELECT English shows the type. Its prompt-test pre-screen idea is kept in C8.
- S8 · get_catalog description. Fails T6: it is the same layer and mechanism as v10 (field meanings plus surplus included at no cost), which ended CONTINUE with TRAIN+SELECT down, and IDEAS records that v10 lost P-008 3/3. Its coverage rule moves into C7's row-1 path bundle (coverage plus the terms answer), which carries the new reason.
- S16 · Plan selection and fit. Fails T6: it is the same prompt-line mechanism as r4-lines (v14) and r5-surplus (v26, -7%), and IDEAS says 'do not re-race this wording'. Its precondition (wait for r5-surplus) is spent, since v26 was decided at 12:22. Merged into C7's path bundle.
- S10 · create_order description. Fails T6: it repeats v11 (order-desc, CONTINUE, TRAIN+SELECT down) and the create_order contract that r6-tool-guards (in flight) already adds. The part worth keeping is the decision not to switch on 'End call after this tool' (0 double orders in 656 TRAIN runs; a UI-only change with no coach credit; it would cut the demo's order confirmation). C13 logs that decision as FINDINGS F25.
- S11 · Call endings / one save. Fails T6: it repeats r5-noexit (in flight: ask once, answer, ask the order question again, a second no ends politely). Its one new element, offering the list price again with no commitment, is carried by S4's choice close. Deferral types are 0 of 20 among the public buyers (T4).
- S12 · Language handling. Merged into S2's fork coach/r7-channel: both are buyer-independent channel rules in the same persona slot, and one fork saves a race slot. Spanish own SELECT has been report-only since 12:33, so its harm guard is now a printed count, not a decider.
- C1 · Public 20 split saturation. Merged. Its repeat allocation repeats C4, and C4's rule (more reps on 0/5 and mixed tests) has better support: all 10 candidate wins in races 4-5 came on 0/5 tests. Its board calibration column (internal public EUR/run vs board EUR/20) moves into C14. No separate prompt.
- C3 · Own TRAIN twin validity. Merged into C6 as its 'seen in public TRAIN / twin-only' column. The gap it would measure is already counted (BUYERS 12:27: Spanish 37/83 vs 0/20; think/trust/contract/competitor objections 40/83 vs 2/20) and acted on (gate amendment 12:33). The classifier AUC would add a number no decision needs, and BUYERS already writes English product-question batches, so its persona-template edits would duplicate work.
