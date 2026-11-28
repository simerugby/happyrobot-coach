# DEMO SCRIPT · Team 8 · 4:00 run-of-show (frozen 15:20, numbers re-checked 16:00)

Seats: SPEAKER = captain (talks). SCREEN = demo owner (drives the screen). BUYER = buyers owner (plays the customer in the live call, keeps time, shows a card at 2:00 and 3:20).
Rules: every number is a CLAIMS.md row or a CHANGELOG version. `{{FILL at 16:00}}` = read from the file at the freeze. Final board (16:21, public + never-seen buyers): 5th of 11, 7,099 EUR.
Before going up: Mission Control tab open, film C and D loaded and paused, the cut loop recording loaded, CHANGELOG.md open at v42, the web call one click from starting, the best rehearsal call ready as fallback.

| # | Time | SCREEN shows | SPEAKER says |
|---|---|---|---|
| 1 | 0:00-0:20 | Mission Control tab, scoreboard | "Pablo sells telecom plans for Nimbus. We did not write his prompt today. Claude coached him, one edit at a time, and code decided what went live. On tests no session ever read, the starting agent earned 21,932 euros and the coached one 32,616: plus 49 percent." |
| 2 | 0:20-1:00 | The recorded loop iteration (14:50-15:00, cut to 40 s); film C "loop" if the recording fails | "This is one iteration, recorded this afternoon, untouched. Measure: the same buyers run against the champion and the candidate at the same minute. Diagnose: lost sales ranked by euros at stake. One edit on its own branch. Then the gate decides: keep, or roll back. And it writes its own changelog line." |
| 3 | 1:00-1:30 | CHANGELOG.md, entry v1; then FINDINGS hurdle table, top row | A1, below |
| 4 | 1:30-2:05 | CHANGELOG.md, v40 "rolled back" then v42 "deployed", the `decided:` line highlighted; film D "before/after" as backdrop if time | A2, below |
| 5 | 2:05-3:25 | The live web call with Pablo, full screen, sound on | One line in, then silent: "Now the real thing. A customer with a cheaper offer from a competitor." |
| 6 | 3:25-3:45 | The call's run: quoted fee = ordered fee, one order | "One quote, one closing question, one order, at the quoted price. Every rule you just heard is a line the coach wrote and the gate kept." |
| 7 | 3:45-4:00 | CHANGELOG.md scrolled top to bottom, then Mission Control | "Fifty changes today, forty-five rolled back before any customer saw them. The coach is not clever because it wins. It is safe because it loses in private." |

## A1 as spoken · what the coach found that we did not tell it (row 3, 30 s)
"Two things. First, the judge and the money disagree. On the starting agent 24 orders passed the judge, but 3 were worth zero because Pablo never called price_quote, and one cost us 200 euros for a 20 percent discount the tool accepted. Second, sales die on a doubt. Same customer, two answers: when Pablo said 'I can't confirm that', the buyer bought 0 of 45 times; when he stated the fact, 48 of 57. Nobody told the coach either one. It read the runs."
- Sources: 24 orders, 3 at zero, 1 at -200: CHANGELOG v1. The -200 rule: CLAIMS "A discount above the max scores -200". 0 of 45 vs 48 of 57: CLAIMS "Same buyer, two answers" (public TRAIN buyer P-010, all saved TRAIN runs, observational).

## A2 as spoken · one change this afternoon, with its evidence (row 4, 35 s)
"One sentence: 'That monthly price is final: Nimbus has no other fees.' It is a fact from the company documents. At 13:50 the gate rolled it back: not significant, and the branch broke the new discount limit. The coach fixed the limit, put the sentence back on top, and ran one pre-registered test on fresh runs: p equals 0.0072, plus 12,558 euros over 197 pairs, public sales from 23 to 31 of 36. Then it shipped."
- Sources: rollback p = 0.27 and discount_over_max: CHANGELOG v40. Limit fix: CHANGELOG v41, CLAIMS "v13 deployed 13:55". p = 0.0072, +12,558 EUR, 197 pairs, 23 -> 31 of 36: CHANGELOG v42, CLAIMS "v42 = r15".
- No later KEEP passed stage 2: v49 shipped on the pre-registered expected-value rule (P(gain > 0) = 0.919, 182 pairs), so v42 stays the example.

## The live call · BUYER's beats (row 5, 80 s, English, short sentences, wait for Pablo to finish)
1. "Hi. I need fiber at home and two mobile lines. BlueWave offers me 45 euros a month." (the competitor counter, CHANGELOG v43 change)
2. Pablo asks what you pay and need, then quotes a plan. Answer in one line: "600 megabits and two lines is enough."
3. Pablo states a monthly fee from `price_quote`. Say: "BlueWave is still cheaper." Expect 10% off with a 12-month commitment and a new quote (CHANGELOG v43, v41 change; CLAIMS "49 x 0.9 = 44.10 < Bluewave 45": never say this number first, let Pablo quote it).
4. "Is there a commitment, and any other fees?" Expect: 12 months with the discount, list price from month 13, no other fees (CHANGELOG v42 and v49 changes).
5. Pablo asks "Shall I place the order for [plan] at [fee] euros a month?" Only now: "Yes, place the order." Nothing after it.
- Never: a yes before the closing question, a conditional yes, questions outside the catalog (TV channels, VAT, upload speed), two people talking.
- Timekeeping: card at 3:20. If the closing question has not come, SPEAKER says "we will let them finish" and SCREEN cuts to the rehearsal recording, named as a recording.

## Limits we say ourselves (Q&A, 2 min)
- "Most changes lost": 45 of 50 rolled back (CHANGELOG.md counts at the 15:50 freeze).
- "The gate was too strict": measured by self-comparison (CLAIMS "Margin-3 rule" and "Two-step check", SIMULATED on real v6 runs), then fixed.
- "The last two ships are not significance KEEPs": the BlueWave counter went live on a pre-registered point-estimate rule, +2,964 EUR on 20 Bluewave pairs, full gate +3,301 EUR, p = 0.24 (CHANGELOG v43; CLAIMS "v16 = r14b"); the 15:20 line "from month 13 the plan returns to its list price" shipped on a pre-registered probability rule, P(gain > 0) = 0.919 against a 0.80 bar, gate +5,626 EUR over 182 pairs, CI [0, 67] EUR per pair (CHANGELOG v49).
- "The holdout": 6 public + 26 own English tests x 3, never read, measured 14:31 on the 14:12 agent, no rule break (CLAIMS "LOCK passed 14:31"). No second LOCK ran; the 15:54 health check on v49: 12 of 20 sold, 7,220 EUR, 0 rule breaks (one run per test). Final board 16:21: 5th of 11, 7,099 EUR, 45 orders.
- Board numbers: "public preview" only (CLAIMS "v6 scored ... on the board": the same agent moved between readings).

## Rehearsal log (two full runs under 4:00, 16:00-16:25)
- [ ] Run 1: total ___ · call ___ s · closing question heard: yes / no
- [ ] Run 2: total ___ · call ___ s · closing question heard: yes / no
