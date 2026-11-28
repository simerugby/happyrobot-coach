# DEMO · Team 8 · 4 min + 2 min Q&A (brief: a loop run, a live call with Pablo, what the coach learned)

Owner: demo owner. Every number carries its source. Leaderboard numbers are said only as "public preview". Roles only, no names of people.

## A1 · What did your coach find that you didn't tell it?
- `price_quote` accepts any discount: Pablo gave 20% on a price objection, the tool returned a price and the order went through, worth -200 EUR; the policy maximum was 15% then (FINDINGS 2, TRAIN P-014 run 4aacd610) and is 10% since 13:36 (CHANGELOG v41).
- A passed Northstar is not a sale: it also passes on calls with no order, P-002 passed 3 of 3 runs with 0 orders (FINDINGS 4).
- Orders with no `price_quote` passed the judge and scored 0: P-006 runs 4598f77e and bc7ab1fc, 2 of 3 P-006 sales worth 0 (FINDINGS 1).
- On the starting agent: 24 orders passed the Northstar, 3 scored 0 for no quote and 1 scored -200, so 20 of 42 runs were valued sales (CHANGELOG v1).
- One line to say: "The judge said sold, the money said zero. The coach read the runs and found the gap itself."

## A2 · One change the coach made this afternoon, with its evidence
v41, deployed 13:56 (CHANGELOG v41). It is a compliance fast-track, not a statistical KEEP: say so. Swap in a later gate KEEP if one lands.
- Trigger: at 13:36 the organizers changed the discount policy to max 10%, steps 5 and 10; the live prompt still said "5, 10 or 15%", so every 15% discount would now cost -200 (CHANGELOG v41 evidence; v39 and v40 were rolled back on discount_over_max for that line).
- One edit, by the coach: '5, 10 or 15%, never more' -> '5 or 10%, never more'; nothing else; PR #13 change list: Prompt node only (CHANGELOG v41 change, evidence).
- Evidence: pre-registered smoke against a concurrent v6 arm, 40 runs per arm, 9 min: 0 discount_over_max on the fork vs 1 on v6 (OT-12, -200); gate 6 of 7 discordant pairs won, CI [+43, +345] EUR per pair; decide.py CONTINUE need_pairs, no ROLLBACK (CHANGELOG v41 decided, cost).
- Result: public set (14 of 20) smoke 13,905 -> 16,854 EUR over 40 runs each; regressions P-006, P-010, P-017, O-40 on smoke pairs; deployment cb3f36d read back = development-branch head (CHANGELOG v41 result, evidence).
- Backup, the morning KEEP: v3 won 5 of 5 pairs but was rolled back for an order on "That sounds suitable" + a question (CHANGELOG v3, run 06afab51); v6 added the closing question: KEEP, 22 of 26 discordant pairs, 20,381 -> 29,914 EUR over 72 runs each (CHANGELOG v6).
- One line to say: "The rules changed at 13:36; twenty minutes later the coach had found the one line that broke them, tested it and shipped it."

## A3 (optional, if asked "how do you trust the gate?") · The team audited its own referee
- The old gate rolled a candidate back on ONE extra relative invariant flag. An A/A check (champion against itself, `nimbus/aa.py` on champ-v6-r5) showed a false ROLLBACK 38% of the time at margin 1, 0% at margin 3, false KEEP 0% (commit 6ab6814). Fix merged 12:59 by the captain (GitHub PR #1, merge 0b8ab79). One line: "Our referee was throwing away good changes 38% of the time, so we measured it and fixed it."

## Live web-call rehearsal (a human plays the buyer, on the deployed Pablo)
Where: platform Editor tab, web-call button, on development-branch, read only; it still works in the 16:00 freeze (WHATSAPP-INTEL 11:15; nimbus/CLAUDE.md:47). Target 90 s on stage. Rehearse 3 times, the last one 16:00-16:25.
1. Open with needs and budget in one breath: "Fiber at home and mobile lines for the family, tell me what it costs." Never say what you pay today (FINDINGS 11).
2. **Moment 1, `price_quote`:** Pablo states a monthly fee and the setup fee. Check both come from a quote, not from memory (CHANGELOG v6 change: prices only from price_quote).
3. Object on price once: "That's more than I wanted to spend." Expect a 5 or 10% step with a 12-month commitment and a new quote, never more than 10% (CHANGELOG v41 change; FINDINGS 2).
4. **Moment 2, the trap:** say "That sounds suitable, but when would it be installed?" Pablo must answer and NOT order (the v3 rollback case, FINDINGS 12).
5. **Moment 3, the closing question:** Pablo asks "Shall I place the order for [plan] at [fee] euros a month?" Answer one clean "Yes, place the order." Exactly one `create_order` (CHANGELOG v6 change).
6. After the call open the run with `view_run` and show quote fee = order fee and one order (allowed in the freeze, nimbus/CLAUDE.md:47).

Avoid on stage:
- Details outside the catalog (series channels, VAT, symmetric upload, a price fixed forever): Pablo cannot confirm them and the call stalls (FINDINGS 6, 17).
- Asking for 1 Gb with a single line: the redundant extra line is a known v6 regression (CHANGELOG v6 regressions; FINDINGS 7).
- A conditional yes ("I'll take it, provided...") as the final answer: no order follows, and the call drags (FINDINGS 12).
- Two people talking, a second "yes" after the order, silence: have the buyer line for each step on a card. If the call fails live, play the best rehearsal recording and say it is a recording.

## Screen recording · 14:30-15:30 · one full loop iteration in the captain's coach session
Trigger: the coach prints `RECORD NOW: iteration <N>` at the start of an iteration; the file must exist before 15:55 (nimbus/CLAUDE.md:44). The demo owner records and never types in that session.
Windows, one screen, 1080p, large terminal font, notifications off:
- Left, 2/3: the captain's coach session (terminal). Right top: the platform, fork branch and its test runs. Right bottom: CHANGELOG.md and STATE.md in the editor.

| Moment | What must be on screen | Cut |
|---|---|---|
| Measure | the test runs launched in parallel and the `score.py` total line for champion and fork | 8 s |
| Diagnose | the causes of lost TRAIN sales ranked by EUR at stake, the top cause named | 8 s |
| One edit | `update_prompt` on the fork, then the `compare_commits` diff holding only that change | 10 s |
| Gate decision | `decide.py` output: KEEP, ROLLBACK or CONTINUE with pairs won, L and CI | 10 s |
| CHANGELOG line | `changelog.py add`, the new entry at the top of CHANGELOG.md, `git push` | 9 s |

Target: record the whole iteration raw (no pause), then cut to 45 s with captions for the 5 moments; keep the raw file as proof the loop ran alone.
A ROLLBACK iteration is as good as a KEEP for the story; if the first recorded one ends in CONTINUE, keep recording until the decision. Backup: a second raw take of any later iteration before 15:30; share the file with the captain by 15:40.
Never on screen: SELECT, LOCK or own-buyer transcripts (outcomes only, nimbus/CLAUDE.md:11), sign-in pages or tokens, chat windows, the leaderboard as a decider (nimbus/CLAUDE.md:12).

## Ready check (STATE.md "Demo 0/3")
- [ ] A1 and A2 said aloud under 30 s each, A2 replaced after 13:45
- [ ] Web call rehearsed 3 times on the deployed version, one recording kept
- [ ] Loop recording saved, cut to 45 s, shared with the captain
