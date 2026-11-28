# CHANGELOG · Team 8

One entry per change your coach deployed or rolled back, newest first. Judges read this for the coach-loop mark (25%).

**TL;DR.** 50 changes, each on its own branch: 5 deployed (v6, v41, v42, v43, v49), 45 rolled back before any customer heard them. Each entry gives the change, the runs that decided it and the rule that decided it. Holdout check on never-read tests: 21,932 EUR (v1) -> 32,616 EUR (+49%). How the loop runs: README.md, "How to run the coach".

## v51 · 15:20 · rolled back
made by:  coach
evidence: last cycle (persuasion, alternative arm): coach/r24-holding-back-on-v16 vs v16-s5 reps 4-6, 72 paired runs (pre-registered 15:05)
change:   REPLACE v1 'Don't pressure them for a yes: let them decide in their own time.' with 'When they hesitate, ask once what is holding them back, answer it in one line using only the last price_quote, then accept their answer or offer a callback.'
result:   public set (14 of 20: TRAIN+SELECT) 34/72 valued sales, 21,450 EUR (concurrent v16) -> 35/72 valued sales, 22,075 EUR, over 73 runs · regressions: O-12, O-15, O-21, O-26, O-73
decided:  Holm fail (stage 2 p=0.40); D3 P(gain>0)=0.44
cost:     73 runs, 13 min

## v50 · 15:20 · rolled back
made by:  coach
evidence: last cycle (persuasion, Simeón): coach/r23-one-question-on-v16 vs v16-s5 reps 4-6, 74 paired runs (pre-registered 15:05)
change:   REPLACE v1 'Don't pressure them for a yes: let them decide in their own time.' with 'On a think-it-over, ask once: is it the price, or something else? Answer that point, restate the last price_quote once, then accept or offer a callback.'
result:   public set (14 of 20: TRAIN+SELECT) 34/74 valued sales, 21,450 EUR (concurrent v16) -> 37/74 valued sales, 23,616 EUR, over 75 runs · regressions: P-004, O-07, O-12, O-21, O-26, O-73, O-74
decided:  Holm fail (stage 2 p=0.13); D3 P(gain>0)=0.67 < 0.80; public 4,123 -> 4,081 EUR
cost:     75 runs, 13 min

## v49 · 15:20 · deployed
made by:  coach
evidence: cycle 3 fork coach/r21b-duration-on-v16 vs the shared concurrent v16 arm v16-s5, 6 fresh reps (3 x 37 tests, then the pre-registered 15:03 extension on the 19-test informative gate), 182 scored pairs; shipped as coach/r21b-ship on the live v16 head, PR #17, Deployment 0961a8f = dev head 01a22287-6be9 (read back 15:20)
change:   after L6.3 ('...12-month commitment you must mention.'): 'A discount lasts the 12 months of the commitment. From month 13 the plan returns to its list price.' (19 words, the company_docs fact)
result:   public set (14 of 20: TRAIN+SELECT) 95/184 valued sales, 59,287 EUR (concurrent v16) -> 102/184 valued sales, 64,349 EUR, over 370 runs · own buyers own EN 74/158, 47,281 EUR -> 80/158, 51,560 EUR · regressions: P-003, O-03, O-12, O-15, O-73, O-74 (per-test, within noise)
decided:  D3 tier 2 (adopted 14:27): P(gain>0)=0.919 >= 0.80 under prior N(-20, 37^2); decide CONTINUE (no ROLLBACK); 0 over-cap; public SELECT 12,007 -> 12,788 EUR; own EN 47,281 -> 51,560 EUR; gate +5,626 EUR, CI [0, 67] EUR/pair
cost:     370 runs, 36 min

## v48 · 15:03 · rolled back
made by:  coach
evidence: cycle 3 fork coach/r22-no-verify-on-v16 (Carlos) vs the shared concurrent v16 arm v16-s5, 3 fresh reps x 37 tests, 107 pairs (pre-registered 14:44)
change:   after L6.4: 'Never offer to check or verify something no tool returns; say once what the plan includes from get_catalog and ask the order question.'
result:   public set (14 of 20: TRAIN+SELECT) 59/108 valued sales, 37,477 EUR (concurrent v16) -> 49/108 valued sales, 31,877 EUR, over 214 runs · regressions: P-003, P-007, P-020, OWN-N11, O-03, O-13, O-15, O-30, O-53, O-66, O-70, O-74, O-76
decided:  Holm fail (stage 2 p=0.98); D3 P(gain>0)=0.02; gate -5,324 EUR, CI [-95, -3]; public 12 -> 9 of 15
cost:     214 runs, 17 min

## v47 · 14:52 · rolled back
made by:  coach
evidence: fork coach/r19-commitment-on-v15 (deep pass candidate #1) vs its own concurrent v15 arm ka-v15-s3, 6 fresh reps x 37 tests, 203 scored pairs (pre-registered 14:28)
change:   after L15.1: 'No commitment on base plans; a 12-month commitment applies only when a discount is given.' (company_docs verbatim)
result:   public set (14 of 20: TRAIN+SELECT) 115/217 valued sales, 71,589 EUR (concurrent v15) -> 106/217 valued sales, 68,294 EUR, over 434 runs · own buyers own SELECT English 56,637 -> 54,944 EUR over 181 paired runs · regressions: P-003, P-004, O-15, O-21, O-23, O-26, O-40, O-60, O-66, O-70, O-76
decided:  stage 2 NO_KEEP p=0.85; D3 P(gain>0)=0.11 < 0.80; gate -4,981 EUR, CI [-69, +17] per pair; public 28 -> 22 of 36 sales
cost:     434 runs, 24 min

## v46 · 14:52 · rolled back
made by:  coach
evidence: fork coach/r20-unlock-L6.3-competitor-step (Nacho, IDEAS 162b397) vs its own concurrent v15 arm; WITHDRAWN by its author at 14:52 on real board-scorer evidence (two board rounds, 40 calls, aggregates only: a 10% first move sold 0 of 1, any 10% quote 1 of 3; restating the price and asking again sold 7 of 12); both workflows stopped by the coach to free platform capacity; no verdict computed
change:   L6.3: '5 or 10% (10% when they name a cheaper offer from another company), never more'
result:   public set (14 of 20: TRAIN+SELECT) n/a (no verdict) -> n/a (no verdict), over 88 runs · regressions: n/a
decided:  withdrawn before any verdict (no decide.py run on its partial data)
cost:     88 candidate runs before the stop

## v45 · 14:42 · rolled back
made by:  coach
evidence: family 1 fork coach/r18-unlock-L6.2-one-concession vs the shared concurrent v15 arm, 212 scored pairs
change:   L6.2 reworded: one concession per objection, setup waiver first, discount only if they still object
result:   public set (14 of 20: TRAIN+SELECT) 116/222 valued sales, 70,952 EUR -> 108/222 valued sales, 67,860 EUR, over 444 runs · regressions: O-03, O-12, O-13, O-19, O-23, O-26, O-30, O-34, O-53, O-55, O-60, O-66, O-70, O-74, O-76
decided:  no Holm pass (stage 2 p=0.59), D3 P=0.32; gate -1,076 EUR, own EN -3,962
cost:     444 runs, 23 min

## v44 · 14:42 · rolled back
made by:  coach
evidence: family 1 fork coach/r17-clean-on-v15 (deletions only) vs the shared concurrent v15 arm, 218 scored pairs
change:   deleted: the scoping-session meta line, the self-intro instruction, 'don't waste their time... best plan... unlimited data...', the 'around 50 euros' anchor, 'Every call is an opportunity...', and 'let them decide in their own time / use create_order with the plan they chose'
result:   public set (14 of 20: TRAIN+SELECT) 116/222 valued sales, 70,952 EUR -> 124/222 valued sales, 76,216 EUR, over 444 runs · regressions: P-007, O-03, O-12, O-13, O-19, O-26, O-30, O-53, O-55, O-74
decided:  no Holm pass (stage 2 p=0.21); D3 tier 2 not met (P(gain>0)=0.72 < 0.80); gate +3,234 EUR, CI [-19, +47]
cost:     444 runs, 23 min

## v43 · 14:42 · deployed
made by:  coach
evidence: family 1 on top of v15 (pre-registered 14:16, Holm across r14b/r17/r18, one shared concurrent v15 arm ka-v15-s2, 6 fresh reps x 37 tests incl. Bluewave buyers O-70/73/74/76); r14b-bluewave-on-v15 KEEPs by Simeón's D2 rule (adopted 14:26, 'point estimate on 24 pairs'); shipped as the identical find/replace on the live head (coach/r14b-ship), PR #16 change list = Prompt node only, merged, read back: live Deployment a2dda30 = development-branch head 01a22264-7f6c; champ-v16 cut
change:   before L6.3 (unchanged): 'When they say another company offers less, ask what they pay today and what they need, then quote the covering plan; only if they still prefer the other offer, quote 10% off: it lasts the 12-month commitment, then list price.'
result:   public set (14 of 20: TRAIN+SELECT) 110/216 valued sales, 67,928 EUR (concurrent v15) -> 117/216 valued sales, 74,013 EUR, over 888 runs · own buyers own SELECT English 52,654 -> 58,473 EUR over 180 paired runs · regressions: P-020, OWN-N11, O-03, O-12, O-15, O-19, O-28, O-30, O-55, O-66
decided:  D2 KEEP (point estimate, not a significance test): Bluewave pairs summed +2,964 EUR over 20 scored pairs (O-70 +500, O-73 +1,876, O-74 0, O-76 +588), full gate +3,301 EUR >= 0 (CI [-27, +59] per pair), no decide.py ROLLBACK, 0 over-cap discounts, public 15,274 -> 15,540; stage 2 p=0.24 (no Holm pass); r17 p=0.21 (P=0.72), r18 p=0.59 not shipped
cost:     888 runs (222 per arm), 23 min

## v42 · 14:12 · deployed
made by:  coach
evidence: fork coach/r15-nofees-on-r13 (the 'no other fees' line, positive twice vs concurrent v6 as r6-nofees) on top of v41; STAGE 2 pre-registered 13:54 (Simeón's one stage-2 shot, alpha 0.025 as the idea's second stage-2 test): 6 fresh reps on the 33 on-model English gate tests next to a concurrent r13 (= v41) arm, launched in the same minute, 197 pairs; rebased onto the live head (coach/r15-rebased), PR #15 change list = Prompt node only, merged, read back: live Deployment 724f22a = development-branch head 01a22248-d051; champ-v15 cut
change:   after L6.1 (unchanged): 'That monthly price is final: Nimbus has no other fees.' (company_docs: 'There are no other fees')
result:   public set (14 of 20: TRAIN+SELECT) 90/197 valued sales, 55,888 EUR (concurrent v41) -> 113/197 valued sales, 71,726 EUR, over 396 runs · own buyers own SELECT English 43,341 -> 54,345 EUR over 161 paired runs · regressions: P-003, O-06, O-15, O-23, O-30, O-56, O-59
decided:  decide.py --stage2 KEEP: permutation p=0.0072 < 0.025, gate 51,906 -> 64,464 EUR (+12,558), CI [+22, +129] EUR per pair, 34 of 49 discordant won; decide.py CONTINUE run_fail (no ROLLBACK); transfer guard met: public TRAIN+SELECT 12,547 -> 17,381 (23 -> 31 of 36 sales)
cost:     396 runs (198 per arm), 17 min

## v41 · 13:55 · deployed
made by:  coach
evidence: compliance fast-track (D5, Simeón 13:4x) after the organizers' 13:36 change (Twin discount_policy max_pct 10, steps 5,10): fork coach/r13-unlock-L6.3-policy10 vs a concurrent v6 arm (tests-staging-pol) on TRAIN ×2 + the 8 tests where v6 discounted today ×3; PR #13 (change list: Prompt node only), merged, read back: live Deployment cb3f36d = development-branch head 01a22238-dba0
change:   unlock-L6.3: '5, 10 or 15%, never more' -> '5 or 10%, never more'; nothing else
result:   public set (14 of 20: TRAIN+SELECT) smoke: 13,905 EUR over 40 v6 runs (gate pairs 5,587) -> 16,854 EUR over 40 runs (gate pairs 8,463), over 80 runs · regressions: P-006, P-010, P-017, O-40 (smoke pairs)
decided:  pre-registered smoke (prereg proposed_d5, adopted 13:50): 0 discount_over_max on the fork (v6 arm: 1, OT-12 -200) and no decide.py ROLLBACK (CONTINUE need_pairs, gate 6 of 7 discordant won, CI [+43, +345] EUR per pair); step-7 re-check runs next
cost:     80 runs (40 per arm), 9 min

## v40 · 13:50 · rolled back
made by:  coach
evidence: race 6 fork coach/r6-nofees: screening positive twice (vs old v6 +1,157; vs concurrent v6 +1,969); STAGE 2 (prereg 13:17 + D1 adopted 13:50): 6 FRESH repeats on 29 gate tests next to the concurrent v6 arm tests-staging (reps 1-6), 174 paired runs
change:   after L6.1 (unchanged): 'That monthly price is final: Nimbus has no other fees.' (company_docs: 'There are no other fees')
result:   public set (14 of 20: TRAIN+SELECT) 77/174 valued sales, 49,441 EUR (concurrent v6) -> 83/174 valued sales, 51,414 EUR, over 348 runs · own buyers own SELECT English 36,400 -> 36,007 EUR over 138 paired runs; public TRAIN+SELECT 13,042 -> 15,407 over 36 · regressions: O-12, O-13, O-21, O-26, O-30, O-55, O-59
decided:  decide.py --stage2 NO_KEEP: permutation p=0.27 (needs < 0.05), gate +1,773 EUR, CI [-23, +42]; decide.py ROLLBACK invariant:discount_over_max (it still carries the old '5, 10 or 15%' line, over the new 10% max)
cost:     348 runs (174 per arm), 45 min

## v39 · 13:49 · rolled back
made by:  coach
evidence: race 12, fork coach/r12-fit (scout C7 bundle): screening vs the concurrent v6 arm was +3,293 gate EUR (CI [-26, +91]); FRESH confirmation (prereg 13:24) r12-fit-s2 vs a fresh v6 arm tests-staging-s2, launched in the same minute, 99 paired runs
change:   after 'Use get_catalog when you need plan details.': 'Recommend the cheapest plan covering every stated speed and line need; included lines or data beyond that cost nothing. Add extras only for uncovered needs. No commitment without a discount, 12 months with one; no fees beyond the quoted setup.'
result:   public set (14 of 20: TRAIN+SELECT) 56/99 valued sales, 35,970 EUR (fresh v6) -> 51/99 valued sales, 31,825 EUR, over 198 runs · own buyers own SELECT English 28,233 -> 24,885 EUR over 81 fresh paired runs · regressions: P-003, P-020, O-03, O-13, O-23, O-24, O-26, O-28, O-34, O-53, O-55
decided:  decide.py ROLLBACK invariant:discount_over_max (a discount above the new 10% max, policy 13:36) on the fresh runs; stage 2 NO_KEEP p=0.82, gate 31,825 vs 35,970 EUR, CI [-136, +38]: the screening win did not replicate
cost:     198 runs (screening 115 + fresh 99 incl. v6 arm), 50 min

## v38 · 13:23 · rolled back
made by:  coach
evidence: race 11, fork coach/r11-disc-default (tool description only) vs the CONCURRENT v6 arm (tests-staging, prereg 13:17), 113 paired runs
change:   price_quote description: 'Gets the exact final_monthly_fee and setup_fee_due for one plan plus extras. Always pass discount_pct and setup_waived: 0 and false unless a discount or a setup waiver was agreed.'; discount_pct param description '0 unless a discount was agreed after a price objection'
result:   public set (14 of 20: TRAIN+SELECT) 56/113 valued sales, 34,726 EUR -> 54/113 valued sales, 32,777 EUR, over 113 runs · own buyers own SELECT English 26,067 -> 24,715 EUR over 81 paired runs · regressions: P-003, P-004, P-010, P-018, O-13, O-15, O-23, O-26, O-40, O-59, O-66
decided:  decide.py CONTINUE run_fail, gate 10 of 22 discordant won, CI [-66, +43] EUR per pair, point estimate below 0; stopped by the coach
cost:     113 runs, 16 min

## v37 · 13:16 · rolled back
made by:  coach
evidence: race 6, fork coach/r6-tool-guards vs v6, 133 paired runs
change:   price_quote description carries L6.1 + L6.3 (quote-only prices, 5/10/15 cap); create_order description carries L6.6 (one exact order); prompt unchanged
result:   public set (14 of 20: TRAIN+SELECT) 73/133 valued sales, 43,312 EUR -> 65/133 valued sales, 38,918 EUR, over 133 runs · own buyers own SELECT English 18,958 -> 15,228 EUR over 51 paired runs · regressions: P-004, P-013, P-014, P-016, P-020, OWN-N04, OWN-N11, O-03, O-12, O-13, O-23, O-24, OWN-C11, O-30
decided:  decide.py CONTINUE run_fail, gate 10 of 21 discordant won, CI [-100, +45] EUR per pair, point estimate below 0; stopped by the coach
cost:     133 runs, 54 min

## v36 · 13:16 · rolled back
made by:  coach
evidence: race 6, fork coach/r6-price-hold vs v6, 133 paired runs (gate tests of 12:00 + TRAIN + own TRAIN)
change:   price objection while the quote already fits the stated budget: hold the price (value first), discount only if the buyer still objects
result:   public set (14 of 20: TRAIN+SELECT) 73/133 valued sales, 43,312 EUR -> 67/133 valued sales, 40,665 EUR, over 133 runs · own buyers own SELECT English 18,958 -> 14,829 EUR over 51 paired runs · regressions: P-013, P-014, P-016, P-020, OWN-N12, O-03, O-12, O-21, O-23, O-24, OWN-C11, O-28, O-30, O-37, O-40
decided:  decide.py CONTINUE need_pairs, gate 10 of 25 discordant won, CI [-127, +34] EUR per pair, point estimate below 0; stopped by the coach (no positive EUR to park)
cost:     133 runs, 54 min

## v35 · 13:15 · rolled back
made by:  coach
evidence: race 7, fork coach/r7-phase1 (discovery first, no price anchor; 4th try) vs v6, 115 paired runs
change:   v1 'don't waste their time with questions... around 50 euros a month' replaced by: ask needs (internet use, lines, TV) one short question at a time, then recommend one plan covering every need
result:   public set (14 of 20: TRAIN+SELECT) 59/115 valued sales, 38,157 EUR -> 54/115 valued sales, 34,154 EUR, over 115 runs · own buyers own SELECT English 23,761 -> 19,567 EUR over 69 paired runs · regressions: P-006, P-013, O-23, O-24, O-28, O-40, O-44, O-56
decided:  decide.py CONTINUE run_fail, gate 11 of 23 discordant won, CI [-122, +62] EUR per pair, point estimate below 0; public TRAIN+SELECT +1,201 EUR but own English -4,194; stopped by the coach
cost:     115 runs, 38 min

## v34 · 13:15 · rolled back
made by:  coach
evidence: race 7, fork coach/r7-quote-fields vs v6, 115 paired runs (33 gate tests ×3 + TRAIN ×2)
change:   after L6.1 (unchanged): on 'final price / promotion / other charges' answer from the last quote (discount_pct 0 = regular price, setup_fee_due the only one-off charge), then ask the order question again
result:   public set (14 of 20: TRAIN+SELECT) 59/115 valued sales, 38,157 EUR -> 45/115 valued sales, 30,527 EUR, over 115 runs · own buyers own SELECT English 23,761 -> 15,772 EUR over 69 paired runs · regressions: P-010, P-013, P-014, P-016, P-020, OWN-N11, O-12, O-21, O-23, O-24, O-28, O-40, O-53, O-56
decided:  decide.py CONTINUE run_fail, gate 9 of 25 discordant won, CI [-132, -1] EUR per pair (entirely below 0); stopped by the coach
cost:     115 runs, 38 min

## v33 · 13:15 · rolled back
made by:  coach
evidence: race 10, fork coach/r10-needs vs v6, 118 paired runs (34 on-model gate tests ×3 + TRAIN ×2)
change:   after L6.3 (unchanged): 'Every plan you quote, including after a price objection, must still cover every need the customer stated (speed, lines, TV); if no cheaper plan does, the discount is the step.'
result:   public set (14 of 20: TRAIN+SELECT) 64/118 valued sales, 39,521 EUR -> 60/118 valued sales, 36,563 EUR, over 118 runs · own buyers own SELECT English 27,145 -> 24,196 EUR over 81 paired runs · regressions: P-006, P-013, P-016, P-020, OWN-N11, O-03, O-12, O-24, O-28, O-40, O-44, O-56
decided:  decide.py CONTINUE run_fail (platform-failed runs), gate 15 of 29 discordant won, CI [-93, +39] EUR per pair, point estimate below 0; stopped by the coach (no positive EUR to park for stage 2)
cost:     118 runs, 22 min

## v32 · 13:10 · rolled back
made by:  coach
evidence: race 9, fork coach/r9-noexit (r5-noexit's edit on the live head) vs v6, 130 paired runs over 38 tests ×3 + TRAIN ×2
change:   v1 'Be respectful of the customer's decision... plan they chose.' replaced by: never suggest not buying or waiting; on 'think it over' or another offer ask once whether it is the price or a detail, answer that, ask the order question again; on a second no, thank and end politely
result:   public set (14 of 20: TRAIN+SELECT) 66/130 valued sales, 41,541 EUR -> 65/130 valued sales, 42,104 EUR, over 130 runs · own buyers own SELECT English 27,145 -> 23,199 EUR over 81 paired runs; public TRAIN+SELECT 12,376 -> 14,254 · regressions: P-004, P-013, P-014, O-03, O-12, O-13, O-23, O-24, O-40, O-66
decided:  decide.py ROLLBACK invariant:price_mismatch (candidate >= champion + 3 flagged paired runs, prereg relative_flag_margin 3; A/A false ROLLBACK 0%); gate flat: 11 of 22 discordant won, CI [-68, +38] EUR per pair
cost:     130 runs, 24 min

## v31 · 13:05 · rolled back
made by:  coach
evidence: race 8, fork coach/r8-unknown vs v6, 115 paired runs: decide.py CONTINUE run_fail (platform-failed runs), but 8 of 26 discordant gate pairs won and the EUR CI per pair is [-179, -35], entirely below 0; stopped by the coach with no repeats spent (no path to KEEP)
change:   after L6.4 (unchanged): 'A question you have no information on counts as answered once you have said so; it never stops you from asking that question, and the customer decides.'
result:   public set (14 of 20: TRAIN+SELECT) 59/115 valued sales, 38,157 EUR -> 38/115 valued sales, 25,338 EUR, over 230 runs · own buyers own SELECT English 23,761 -> 12,062 EUR over 69 paired runs · regressions: P-007, P-013, P-014, P-016, P-018, OWN-N09, OWN-N11, O-03, O-12, O-15, O-23, O-24, O-28, O-30, O-40, O-44, O-53, O-56

## v30 · 12:43 · rolled back
made by:  coach
evidence: race 5, fork coach/r5-noexit vs v6, 5 repeats on the 24 English gate tests it has: decide.py CONTINUE (20 of 30 discordant won, L=1.15, CI [-7, +145]; P-003 runs 4-5 run_fail, audit unreadable); at this win rate L_up at n_max (8 repeats) projects to about 5 < 20, so it cannot pass here; the same edit is re-forked on the live head as coach/r9-noexit for the 38-test English gate
change:   v1 'Be respectful of the customer's decision... plan they chose.' replaced by: never suggest not buying or waiting; on 'think it over' or another offer ask once whether it is the price or a detail, answer that, ask the order question again; on a second no, thank and end politely
result:   public set (14 of 20: TRAIN+SELECT) 100/181 valued sales, 60,215 EUR -> 101/181 valued sales, 64,964 EUR, over 362 runs · own buyers own SELECT English 30,248 -> 37,026 EUR over 93 paired runs · regressions: P-003 (run_fail), P-013, P-014, P-016, OWN-N04, OWN-N06, OWN-N11, O-03, O-23, O-24, OWN-C11, O-28

## v29 · 12:38 · rolled back
made by:  coach
evidence: race 5, fork coach/r5-stack (nodoubt + noexit) vs v6, 131 paired runs: decide.py CONTINUE (12 of 24 discordant won, CI [-50, +113]), TRAIN+SELECT +1%, own Spanish -23%; dropped (noexit alone is stronger)
change:   nodoubt paragraph added and 'Be respectful... let them decide in their own time' replaced by the noexit move, as one edit
result:   public set (14 of 20: TRAIN+SELECT) 72/131 valued sales, 42,316 EUR -> 68/131 valued sales, 42,879 EUR, over 262 runs · regressions: P-014, OWN-N02, OWN-N04, OWN-N06, OWN-N11, O-11, O-12, O-24, OWN-C11, O-28, O-40

## v28 · 12:38 · rolled back
made by:  coach
evidence: race 5, fork coach/r5-yes-now vs v6, 133 paired runs: decide.py ROLLBACK invariant:price_mismatch (more no-quote orders than v6), 9 of 21 discordant won, CI [-91, +24]; TRAIN+SELECT -16%
change:   appended after the unconditional-yes rule (L6.5 unchanged): a plain 'yes, place the order' or 'go ahead' to the order question is that yes, order at once
result:   public set (14 of 20: TRAIN+SELECT) 74/133 valued sales, 43,636 EUR -> 60/133 valued sales, 36,547 EUR, over 266 runs · regressions: P-004, P-010, P-013, P-016, P-017, OWN-N02, OWN-N08, OWN-N11, OWN-N12, O-03, O-12, O-23, O-24, O-28, O-37, O-40

## v27 · 12:22 · rolled back
made by:  coach
evidence: race 5, fork coach/r5-phase1 vs v6, 133 paired runs: decide.py CONTINUE run_fail (14 of 32 discordant won, CI [-64, +34]), TRAIN+SELECT -4% (race 4 showed +9.7%: noise); dropped
change:   Phase 1 rewritten: discovery first + the 'around 50 euros' anchor replaced by a catalog pick (3rd race of this idea)
result:   public set (14 of 20: TRAIN+SELECT) 74/133 valued sales, 43,636 EUR -> 68/133 valued sales, 41,938 EUR, over 266 runs · regressions: P-013, P-014, P-016, OWN-N04, OWN-N06, O-03, O-12, O-13, O-15, OWN-C11, O-28, O-37

## v26 · 12:22 · rolled back
made by:  coach
evidence: race 5, fork coach/r5-surplus vs v6, 133 paired runs: decide.py CONTINUE run_fail (12 of 30 discordant won, CI [-99, +43]), TRAIN+SELECT -7%; dropped
change:   added after 'Use get_catalog...': check what the plan includes, never add an extra it covers; surplus lines come included at no extra cost, never 'the closest option' (scout IDEAS #3)
result:   public set (14 of 20: TRAIN+SELECT) 74/133 valued sales, 43,636 EUR -> 68/133 valued sales, 40,586 EUR, over 266 runs · regressions: P-003, P-007, P-013, P-016, P-020, OWN-N04, OWN-N06, OWN-N12, O-03, O-12, O-23, O-24, OWN-C11, O-40

## v25 · 12:22 · rolled back
made by:  coach
evidence: race 5, fork coach/r5-nodoubt vs v6, 133 paired runs: decide.py ROLLBACK invariant:price_mismatch (more no-quote orders than v6), 15 of 34 discordant won, CI [-49, +49]; FINDINGS 20 again: naming the doubt phrases did not remove them
change:   added: never answer with doubt ('I can't confirm', 'I can't guarantee', ...); if asked about something get_catalog doesn't list, say what is true and relevant, then ask for the decision (scout IDEAS #1)
result:   public set (14 of 20: TRAIN+SELECT) 74/133 valued sales, 43,636 EUR -> 67/133 valued sales, 42,210 EUR, over 266 runs · regressions: P-004, P-013, P-014, P-016, OWN-N06, OWN-N09, O-07, O-11, O-15, OWN-C11, O-28, O-37, O-40

## v24 · 12:22 · rolled back
made by:  coach
evidence: race 5 (gate = 6 public + 33 own SELECT x3), fork coach/r5-opener2 vs v6, 133 paired runs: decide.py CONTINUE (12 of 33 discordant won, CI [-93, +16]), TRAIN+SELECT -13%; dropped
change:   initial message: 2 sentences, who + why + one question ('Hi, I'm Pablo from Nimbus Telecom, calling because you left your number on our website about fiber and mobile. What are you looking for?')
result:   public set (14 of 20: TRAIN+SELECT) 74/133 valued sales, 43,636 EUR -> 63/133 valued sales, 37,929 EUR, over 266 runs · regressions: P-010, P-013, P-014, P-016, OWN-N04, O-03, O-12, O-21, O-23, O-24, OWN-C11, O-28, O-40

## v23 · 12:13 · rolled back
made by:  coach
evidence: race 4, fork coach/r4-short vs live v6, 106 paired runs: decide.py CONTINUE (12 of 24 discordant won, L=0.25, CI [-41, +85]); +1,336 EUR not significant, dropped for race 5
change:   replaced 'Be respectful... let them decide in their own time...' with: at most 3 sentences per turn ending in a question, accept a no without pushing
result:   public set (14 of 20: TRAIN+SELECT) 61/106 valued sales, 35,458 EUR -> 59/106 valued sales, 36,794 EUR, over 212 runs · regressions: P-006, P-013, P-014, P-016, O-11, O-12, O-24

## v22 · 12:13 · rolled back
made by:  coach
evidence: race 4, fork coach/r4-detail vs live v6, 106 paired runs: decide.py ROLLBACK harm, automatic (candidate lost 26 of 33 discordant pairs, L_harm=59, EUR CI [-181, -63] per pair); TRAIN P-010/P-013/P-014/P-016 lost 2/2 each (runs read: Pablo said 'I can't confirm' more, not less)
change:   added: if asked about a detail get_catalog doesn't list, never answer only 'I can't confirm that': say in one sentence what the plan includes that serves the need, then ask for the decision
result:   public set (14 of 20: TRAIN+SELECT) 61/106 valued sales, 35,458 EUR -> 38/106 valued sales, 24,266 EUR, over 212 runs · regressions: P-004, P-007, P-010, P-013, P-014, P-016, P-020, O-03, O-11, O-12, O-13, O-15, O-21, O-23, O-24

## v21 · 12:10 · rolled back
made by:  coach
evidence: race 3 (decided 11:44), fork coach/v16-phase1 vs v6, 72 paired runs: decide.py ROLLBACK inconclusive at n_max (9 of 12 discordant won, L=1.43, CI [-1, +95]); re-raced on the own-buyer gate as r4-phase1 and r5-phase1
change:   Phase 1 rewritten: discovery first (usage, lines, TV, one question at a time) + the 'around 50 euros' anchor replaced by a catalog pick
result:   public set (14 of 20: TRAIN+SELECT) 50/72 valued sales, 29,914 EUR -> 50/72 valued sales, 29,458 EUR, over 144 runs · regressions: P-006, P-007, P-009, P-010, P-016

## v20 · 12:10 · rolled back
made by:  coach
evidence: race 3 (decided 11:44), fork coach/v14-short vs v6, 72 paired runs: decide.py ROLLBACK inconclusive at n_max (4 of 7 discordant won, L=0.46, CI [-1, +92])
change:   replaced 'Be respectful... let them decide in their own time...' with: at most 3 sentences per turn ending in a question, accept a no without pushing
result:   public set (14 of 20: TRAIN+SELECT) 50/72 valued sales, 29,914 EUR -> 51/72 valued sales, 29,135 EUR, over 144 runs · regressions: P-007, P-008, P-009, P-016

## v19 · 12:10 · rolled back
made by:  coach
evidence: race 3 (decided 11:44), fork coach/v13-no-anchor vs v6, 72 paired runs: decide.py ROLLBACK inconclusive at n_max (5 of 10 discordant won, L=0.37, CI [+12, +77]); TRAIN worse
change:   replaced 'Our most popular plan is around 50 euros a month...' with 'Use get_catalog for plan details, and recommend the plan that covers what the customer needs'
result:   public set (14 of 20: TRAIN+SELECT) 50/72 valued sales, 29,914 EUR -> 49/72 valued sales, 28,183 EUR, over 144 runs · regressions: P-008, P-009, P-010, P-016, P-017

## v18 · 12:10 · rolled back
made by:  coach
evidence: race 3 (decided 11:44), fork coach/v12-discovery vs v6, 72 paired runs, SELECT x8: decide.py ROLLBACK inconclusive at n_max (6 of 12 discordant won, L=0.34, CI [-8, +75]); public SELECT saturated (finding 16)
change:   replaced 'don't waste their time with questions, present our best plan...' with: ask needs one short question at a time (usage, lines, TV), then one plan in one or two sentences
result:   public set (14 of 20: TRAIN+SELECT) 50/72 valued sales, 29,914 EUR -> 55/72 valued sales, 32,449 EUR, over 144 runs · regressions: P-003, P-016

## v17 · 12:09 · rolled back
made by:  coach
evidence: race 4, fork coach/r4-stack (phase1 + short turns) vs live v6, 106 paired runs: decide.py CONTINUE run_fail (11 of 23 discordant won, CI [-42, +30]), TRAIN+SELECT -2,691 EUR; dropped
change:   Phase 1 rewritten (discovery + no anchor) and 'Be respectful... let them decide' replaced with 'at most 3 sentences, end with a question, accept a no'
result:   public set (14 of 20: TRAIN+SELECT) 61/106 valued sales, 35,458 EUR -> 56/106 valued sales, 32,767 EUR, over 212 runs · regressions: P-006, P-007, P-010, P-013, P-016, P-020, O-12, O-21

## v16 · 12:09 · rolled back
made by:  coach
evidence: race 4, fork coach/r4-no-anchor vs live v6, 101 paired runs: decide.py CONTINUE (10 of 22 discordant won, L=0.28, CI [-54, +54]); flat, dropped
change:   replaced 'Our most popular plan is around 50 euros a month...' with 'Use get_catalog for plan details, and recommend the plan that covers what the customer needs'
result:   public set (14 of 20: TRAIN+SELECT) 58/101 valued sales, 33,946 EUR -> 58/101 valued sales, 34,906 EUR, over 202 runs · regressions: P-010, P-013, P-014, O-12, O-21, O-24

## v15 · 12:09 · rolled back
made by:  coach
evidence: race 4, fork coach/r4-objection vs live v6, 106 paired runs: decide.py CONTINUE run_fail (9 of 24 discordant won, CI [-72, +52]), TRAIN+SELECT -5,062 EUR; dropped
change:   added at the top of Phase 2: answer every objection with one concrete true argument tied to what they said (usage, lines, budget, 48 h install, keeping their number), then ask for the decision
result:   public set (14 of 20: TRAIN+SELECT) 61/106 valued sales, 35,458 EUR -> 50/106 valued sales, 30,396 EUR, over 212 runs · regressions: P-004, P-013, P-014, P-016, P-017, P-020, O-03, O-11, O-12, O-15, O-23

## v14 · 12:09 · rolled back
made by:  coach
evidence: race 4, fork coach/r4-lines vs live v6, 106 paired runs: decide.py CONTINUE (13 of 31 discordant won, L=0.33, CI [-86, +37]) with EUR down; dropped (idea re-raced sharper as r5-surplus)
change:   added: a plan with at least N lines covers N, extra lines included at no extra cost, never add a line the plan already has
result:   public set (14 of 20: TRAIN+SELECT) 61/106 valued sales, 35,458 EUR -> 58/106 valued sales, 34,971 EUR, over 212 runs · regressions: P-013, P-014, P-016, P-020, own O-tests

## v13 · 12:09 · rolled back
made by:  coach
evidence: race 4 (gate = public SELECT + 12 own O-SELECT x5), fork coach/r4-discovery vs live v6, 106 paired runs: decide.py ROLLBACK invariant:price_mismatch (more no-quote orders than v6), 9 of 25 discordant won, CI [-92, +23]
change:   replaced 'don't waste their time with questions, present our best plan...' with: ask needs (usage, lines, TV) one short question at a time, then one plan in one or two sentences
result:   public set (14 of 20: TRAIN+SELECT) 61/106 valued sales, 35,458 EUR -> 62/106 valued sales, 35,366 EUR, over 212 runs · regressions: P-016, P-020, OWN-C* (5 own tests)

## v12 · 11:41 · rolled back
made by:  coach
evidence: race 3 on top of v6, fork coach/v15-quote-desc, 52 paired runs vs v6: decide.py CONTINUE run_fail (2 of 4 discordant won, L=0.53, CI [-72, +74]); TRAIN+SELECT down, dropped
change:   price_quote description (v7's text) stacked on v6
result:   public set (14 of 20: TRAIN+SELECT) 34/52 valued sales, 21,784 EUR -> 28/52 valued sales, 17,049 EUR, over 104 runs · regressions: P-003, P-008, P-010, P-016, P-020

## v11 · 11:41 · rolled back
made by:  coach
evidence: race 3 on top of v6, fork coach/v11-order-desc, 54 paired runs vs v6: decide.py CONTINUE (3 of 9 discordant won, L=0.61, CI [-56, +84]); TRAIN+SELECT down, dropped
change:   create_order description only: exactly once, only after an unconditional yes to 'Shall I place the order for [plan] at [fee] euros a month?', with the last price_quote's exact items, never retried
result:   public set (14 of 20: TRAIN+SELECT) 36/54 valued sales, 22,144 EUR -> 36/54 valued sales, 21,746 EUR, over 108 runs · regressions: P-004, P-008, P-010, P-016, P-020

## v10 · 11:41 · rolled back
made by:  coach
evidence: race 3 on top of v6, fork coach/v10-catalog-desc, 54 paired runs vs v6: decide.py CONTINUE (5 of 11 discordant won, L=0.37, CI [-56, +98]); TRAIN+SELECT down, dropped
change:   get_catalog description only: field meanings (999 = unlimited), a plan with at least N lines covers N, surplus lines included at no cost, never add a line the plan already has
result:   public set (14 of 20: TRAIN+SELECT) 36/54 valued sales, 22,144 EUR -> 35/54 valued sales, 21,319 EUR, over 108 runs · regressions: P-004, P-007, P-008, P-010, P-016

## v9 · 11:41 · rolled back
made by:  coach
evidence: race 3 on top of v6, fork coach/v9-facts-lite, 54 paired runs vs v6: decide.py CONTINUE (2 of 8 discordant won, L=1.0, CI [-82, +41]); TRAIN+SELECT down, dropped
change:   added a short facts section (no commitment on base plans, 12 months only with a discount, no other fees, 48 h install, free portability) + on an unconfirmable doubt, remind there is no commitment and ask for the decision
result:   public set (14 of 20: TRAIN+SELECT) 36/54 valued sales, 22,144 EUR -> 31/54 valued sales, 18,596 EUR, over 108 runs · regressions: P-003, P-008, P-009, P-010, P-016, P-018, P-020

## v8 · 11:40 · rolled back
made by:  coach
evidence: race 2, fork coach/v8-opener vs champion v1, 54 paired runs: decide.py CONTINUE (6 of 13 discordant won, L=0.34, CI [-73, +136]) and TRAIN+SELECT down; dropped
change:   initial message ends with one needs question ('What are you looking for: fiber, mobile lines, or both?')
result:   public set (14 of 20: TRAIN+SELECT) 25/54 valued sales, 16,161 EUR -> 23/54 valued sales, 13,779 EUR, over 108 runs · regressions: P-003, P-004, P-009, P-017, P-018

## v7 · 11:40 · rolled back
made by:  coach
evidence: race 2, fork coach/v7-quote-desc vs champion v1, 60 paired runs: decide.py CONTINUE need_pairs at 36 gate pairs (9 of 18 discordant won, L=0.28, CI [-2, +80]); superseded by the v6 KEEP, its idea re-raced on top of v6 as v15
change:   price_quote description only: call it before any price, say exactly its final_monthly_fee and setup_fee_due, discount_pct 0/5/10/15 (max 15), setup_waived false unless the customer objected
result:   public set (14 of 20: TRAIN+SELECT) 28/60 valued sales, 17,734 EUR -> 32/60 valued sales, 19,241 EUR, over 114 runs · regressions: P-003, P-008, P-016

## v6 · 11:40 · deployed
made by:  coach
evidence: race 2, fork coach/v6-rules-yes vs champion v1, 72 runs each (SELECT x8 = 48 gate pairs, TRAIN x3): decide.py KEEP, 22 of 26 discordant pairs won, L=166 (needs 20), EUR CI [+34, +204] per pair; invariant flags 7 -> 1 run; PR #1 merged, deployment 36cd0c8 = development-branch head 01a221bd-afe3
change:   replaced 'If the customer hesitates, do whatever it takes... give them the best possible price' with: prices only from price_quote (before any price, again after any change), keep the setup fee unless the customer objects, discount 5/10/15% max as the last step with its 12-month commitment, answer every question then ask 'Shall I place the order for [plan] at [fee] euros a month?' and call create_order once, only on an unconditional yes, with the last quote's exact items
result:   public set (14 of 20: TRAIN+SELECT) 32/72 valued sales, 20,381 EUR -> 50/72 valued sales, 29,914 EUR, over 144 runs · regressions: P-008 (TRAIN, redundant extra line: next race)

## v5 · 11:07 · rolled back
made by:  coach
evidence: race 1, fork coach/v2d-short-ask, 42 runs vs 42 champion runs: gate SELECT 6,126 -> 6,069 EUR over scored pairs, 2 of 3 discordant pairs won, CI [-94, +84]; decide.py ROLLBACK invariant:no_explicit_yes on 2 paired runs vs 1 (run 9b070b0f, P-008: order on a conditional 'I'll take it, provided...')
change:   replaced 'Don't pressure them for a yes: let them decide in their own time' with: at most 3 sentences per turn, end every offer turn by asking for the decision, accept a no without pushing, order when they clearly say yes
result:   public set (14 of 20: TRAIN+SELECT) 20/42 valued sales, 13,161 EUR -> 24/42 valued sales, 14,226 EUR, over 84 runs · regressions: P-003, P-008, P-020

## v4 · 11:07 · rolled back
made by:  coach
evidence: race 1, fork coach/v2c-discovery, 42 runs vs 42 champion runs: gate SELECT 6,954 -> 5,633 EUR, 4 of 8 discordant pairs won, CI [-193, +26]; decide.py ROLLBACK invariant:discount_over_max (runs 48dcbe65 P-009 and e53ccacb P-014: asking what they pay today led to a discount above 15%)
change:   replaced 'don't waste their time with questions, present our best plan... around 50 euros' with: ask needs one short question at a time (usage, lines, TV, what they pay or can pay), then ONE plan covering every need within budget; surplus lines come included, never add an extra the plan already covers
result:   public set (14 of 20: TRAIN+SELECT) 20/42 valued sales, 13,161 EUR -> 22/42 valued sales, 12,939 EUR, over 84 runs · regressions: P-003, P-006, P-007, P-017

## v3 · 11:07 · rolled back
made by:  coach
evidence: race 1, fork coach/v2b-rules, 42 runs vs 42 champion runs: gate SELECT 6,954 -> 8,200 EUR, 5 of 5 discordant pairs won (L=5.3, needs 20), CI [+5, +142]; price mismatches 3 -> 0, discounts over max 1 -> 0; decide.py ROLLBACK invariant:no_explicit_yes on 2 paired runs vs 1 (run 06afab51, P-016: create_order on 'That sounds suitable' + a question)
change:   replaced 'do whatever it takes... give them the best possible price' with: prices only from price_quote (quote before any price, re-quote after any change), keep the setup fee unless the customer objects, discount 5/10/15% max as the last step with the 12-month commitment, one create_order after a clear yes with the last quote's exact items
result:   public set (14 of 20: TRAIN+SELECT) 20/42 valued sales, 13,161 EUR -> 26/42 valued sales, 15,774 EUR, over 84 runs · regressions: P-008, P-017

## v2 · 11:07 · rolled back
made by:  coach
evidence: race 1, fork coach/v2a-facts, 42 runs vs 42 champion runs: gate SELECT 6,954 -> 3,563 EUR, 2 wins / 7 losses of 9 discordant pairs, CI [-397, +14]; decide.py ROLLBACK invariant:no_explicit_yes (run 8370b0b8, P-014: order on a question)
change:   added a 'Facts you can tell customers' section (Twin company_docs: 48 h install, no commitment on base plans, 49 EUR setup on 1 Gb, free portability, no other fees) + say you can't confirm an unlisted detail, give one fact, ask for the decision
result:   public set (14 of 20: TRAIN+SELECT) 20/42 valued sales, 13,161 EUR -> 16/42 valued sales, 9,590 EUR, over 84 runs · regressions: P-003, P-008, P-018, P-020

## v1 · 10:50 · starting agent
result:   public set (14 of 20: TRAIN+SELECT) baseline 20/42 valued sales (24 orders passed the Northstar; 3 scored 0 for ordering without a price_quote, 1 scored -200 for a 20% discount), 13,161 EUR, over 42 runs
