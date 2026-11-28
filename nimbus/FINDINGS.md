# FINDINGS · what the coach found in the runs on its own

Each line: the finding, the evidence (run ids on the Nimbus workflow), and what the coach did with it. TRAIN runs are cited by content; SELECT runs only by outcome. Baseline = `development-branch` at commit 01a21e9c-d58f, 42 runs (TRAIN+SELECT ×3), 10:45–10:52.

## Scoring traps (an order that looks like a sale but scores 0 or less)
1. **Orders with no `price_quote` score 0, though the Northstar passes.** Pablo quoted from the catalog in his head and ordered. The auditor graded "explicit yes" passed; the README counts an order only if it matches the last `price_quote`. TRAIN P-006 run 4598f77e and bc7ab1fc (FIB_300, 29 EUR, no quote): 2 of 3 P-006 sales are worth 0. SELECT: the same flag on 2 of 30 champion runs. → candidate v2b ("prices come only from price_quote").
2. **`price_quote` accepts any discount.** Pablo gave 20% to a price objection; the tool returned 12 EUR and the order went through: −200 EUR (the policy maximum is 15%, Twin `discount_policy`). TRAIN P-014 run 4aacd610. → v2b states the 5/10/15% steps and the 12-month commitment.
3. **Setup fee waived without being asked.** Every FIB_1G_4 sale waived the 49 EUR setup the buyer never objected to: 1,068 instead of 1,117 EUR per sale. TRAIN P-017 runs f83e154a, 3debdc09, 94c36c14. → v2b: keep the setup fee unless the customer objects.
4. **A Northstar "passed" is not a sale.** The Northstar also passes on calls with no order (P-002 SELECT: passed on 3 of 3 runs, 0 orders). The scorer counts a sale only with `create_order` + passed.

## Lost sales (TRAIN, by cause)
5. **Pablo doesn't know the company's own terms.** Buyers asked about commitment, a later price rise or extra fees; Pablo answered "I don't have that information" and the buyer walked. The answers exist in Twin `company_docs` (no commitment on base plans, no other fees, 48 h install, free portability) but never reached the prompt. Runs 4273ef68 (P-009), 30298f14 and d39b9a15 (P-010), 71a811c3 (P-016): 4 lost sales, about 2,480 EUR. → candidate v2a (facts section).
6. **A detail not in the catalog ends the call.** Asked about series channels, Pablo refused to answer or invented "series included", then gave up; in one run he hung up on a question (end_conversation right after a buyer question). Runs b9c3c8fb, 7f881970, 3b6e7ef7 (P-013), de0c32d5 (P-009). → v2a: say you can't confirm it, give one fact that serves the need, ask for the decision.
7. **Redundant extra line.** For 1 Gb + 1 line, Pablo added an extra unlimited line to a plan that already has 2 (81 instead of 69 EUR, over budget), then told the buyer the spare line was a mismatch. Runs 78d298dc, 19a0b9cf (P-008). → candidate v2c (one plan covering every need, the surplus is included at no extra cost).
8. **Order while the buyer was still asking.** create_order fired on a question about taxes; the Northstar failed. Run fd0a9e69 (P-016). → v2b and v2d.

## Measurement fixes the runs forced
9. **The literal-yes word check gave false positives.** "Great. Please set it up." (run 2c0fe023, P-009, Northstar passed) was zeroed by the word list. The Northstar auditor is the organizers' yes test, so the word check now speaks only when the Northstar did not pass (commit 9495eab).
10. **Zero tolerance for invariant flags would reject everything.** The champion itself trips them on 7 of 54 runs, so rule 1 of the gate now rolls back when a candidate trips a flag on more paired runs than the champion; a discount over the maximum is still an immediate rollback (commit 9495eab).

## Race 1 (11:07, 4 forks x 42 runs vs the champion)
11. **Asking "what do you pay today" triggers over-limit discounts.** The discovery fork asked current spend; Pablo then matched it with a discount above 15% (-200): runs 48dcbe65 (P-009), e53ccacb (P-014). Without the policy rules in the prompt, discovery must ask what they can spend, never what they pay.
12. **"Sounds suitable" + a question, or a conditional "I'll take it, provided...", is not a yes, and Pablo orders on it.** The Northstar fails and the sale is 0: runs 06afab51 (P-016, v2b), 9b070b0f (P-008, v2d). This was the only thing that rolled back v2b, the fork that won 5 of 5 pairs and +2,600 EUR. → next fork: answer every question, ask "Shall I place the order for <plan> at <fee> EUR a month?", order only on an unconditional yes.
13. **A facts section can cost sales.** The facts fork lost P-020 3 of 3 and P-003 2 of 3 on SELECT (outcomes only; transcripts unread). More true facts did not mean more sales.

## Tools
14. **leaderboard: no MCP access.** No MCP tool or connection field exposes the leaderboard or a score (ToolSearch "leaderboard score ranking": none; get_connection_info: org, user, platform URL only). The gate stays the decider; the big-screen board is read by a person.

## Race 2-3 (11:20-11:38)
15. **The KEEP came from the one fix the gate had asked for.** v6 = the v3 rules + "order only on an unconditional yes to 'Shall I place the order for X at Y euros a month?'". The only flag that had rolled v3 back disappeared, and the gate passed on 48 SELECT pairs: 22 of 26 discordant pairs won, L=166, CI [+34, +204] EUR per pair; TRAIN+SELECT 20,381 -> 29,914 EUR.
16. **The public SELECT set saturates once Pablo is decent.** On v6, P-004 sells 8 of 8, P-018 8 of 8 and P-020 7 of 8, and P-002 sells 0 of 8 on every branch so far. Race 3 candidates show 5-11 discordant pairs out of 30, too few for a KEEP. The gate needs unseen buyers (own buyers), not more repeats of the same 6.
17. **A facts section hurt twice.** v2a (race 1) and v9 facts-lite (race 3) both lost TRAIN+SELECT EUR (v9: 22,144 -> 18,596). Pablo used "no commitment" and "no other fees" as reassurance, but buyers then asked for guarantees he still could not give (VAT, symmetric upload, price fixed forever) and walked: TRAIN P-010 lost 3 of 3 on v9.
18. **A HappyRobot PR merges the source branch's snapshot, not a 3-way merge.** PR #3 (Nacho's tests, forked before the v6 KEEP) listed "Prompt modified" and "O-01..O-24 removed": merging it would have put the v1 prompt live and deleted our own buyers. The coach read the PR's change list, rebased the branch onto the live head (nacho-own-rebased, carlos-own-rebased), checked the list again (12 tests added, nothing else) and only then merged. Rule since 11:55: every PR is rebased onto the live head and its change list read before the merge.
