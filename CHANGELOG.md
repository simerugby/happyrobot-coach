# CHANGELOG · Team 8

One entry per change your coach deployed or rolled back, newest first. Judges read this for the coach-loop mark (25%).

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
