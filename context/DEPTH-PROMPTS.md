# DEPTH PROMPTS

Rank order of the strategy. Repo for every prompt: D:/1Hackathon/events/2026-11-28-happyrobot/build/coach (python -I). Gate = public SELECT + own SELECT English (prereg 12:33).

## S1 · Prompt-node model and reasoning effort · owner Simeón, then coach
```
Owner: Simeón (ask now), then coach (race). Repo D:/1Hackathon/events/2026-11-28-happyrobot/build/coach.
1) Simeón, 12:52: send one written message to a HappyRobot engineer: (a) May Team 8, as a coach-made change, set the Nimbus prompt node's model or reasoning effort (now gpt-5.6-luna, no reasoning) to another model in its picker (claude-haiku-5-5, gpt-5.6-luna-low, gpt-5.2-instant)? Prompt, tools and parameters stay unchanged. (b) May we set the prompt node's "Delay initial message" (initial_message_delay_ms)? (c) Is "within budget" the monthly fee or the first-year total with setup? Paste the verbatim answers on the bus and in context/KICKOFF-INTEL.md §4.
2) Coach, only on a yes to (a): fork coach/r7-model-haiku, coach/r7-model-lunalow and coach/r7-model-52i from development-branch. Change only the model field. compare_commits must show one node modified, and get_node_schema must show prompt text identical to v6 (LOCKED.md L6.1-L6.6). Enter all three as race-7 rung-1 arms (C10); a KEEP needs the C9 stage-2 test. Before deploying a KEEP, make one web call and time Pablo's first reply (under about 1.5 s).
Evidence: the answers, the compare_commits lines, a decide.py line per arm, the latency. Log every arm with changelog.py.
Done when: the answers are logged by 13:10 and, on a yes, every arm has a verdict (KEEP deployed and read back, or ROLLBACK logged) by 14:55.
```

## S15 · Knowledge sources (Twin to Pablo) · owner scout
```
Owner: scout. Repo D:/1Hackathon/events/2026-11-28-happyrobot/build/coach. Read-only on the platform.
1) query_twin (production): SELECT * from company_docs, discount_policy, catalog and extras. Save them verbatim to nimbus/twin_facts.json with table, row id and read time.
2) Run get_node_schema on the development-branch nodes "Read catalog" and "Compute quote". Record which tables each reads and every price_quote output field (list_fee, setup_fee_due, final_monthly_fee...). Check whether catalog or extras rows have description columns (TV channels, mesh install): the dumps store CATALOG_OMITTED, so nobody has checked.
3) TRAIN dumps only (8 public TRAIN ids + OT-01..OT-18): class every buyer question asked after the first quote: commitment, price rise, fees/router, VAT, install/mesh, channels, calls, upload, portability, other. Per class: runs, sold, lost EUR, and the answering source (quote field / company_docs row id / none).
4) Write nimbus/claims.py: flag Pablo sentences that state a fact absent from twin_facts.json and the quote, and print the invented-claim rate per branch dir, TRAIN runs only.
Evidence: the JSON, the class table with n, v6's invented-claim rate.
Done when: committed and pushed by 13:25, python -I nimbus/state.py run, and the bus tells the coach which S6 clauses have a row id.
```

## C12 · 15:00 LOCK and rollback · owner coach
```
Owner: coach. Repo D:/1Hackathon/events/2026-11-28-happyrobot/build/coach.
1) By 14:50, before any LOCK run, add a prereg amendment with prereg.py. Arms: v1-own (v1_own_branch), the previous champion champ-v<prev>, development-branch. Primary: current vs previous champion on LOCK + own LOCK (say if the 12:33 English rule applies). Keep the current one only if its LOCK EUR is at least the previous one's and it has no extra invariant flags; else roll back. Secondary: current vs v1-own, cluster-bootstrap 95% CI by test. If no KEEP since v6: v1-own vs development-branch only. Freeze the LOCK id list (count + sha256). Rebase v1-own onto the final test set (compare_commits = tests only).
2) Disclose: two depth-pass lanes displayed persona text of O-01 and builder rows O-01..O-17 at about 12:45 (no outcomes). List which are own LOCK and report LOCK with and without them. State whether anyone saw outcomes of the 10 LOCK-id dumps STATE counted at 12:16.
3) Stage the rollback for any new KEEP: fork the live head, revert_commit the KEEP merge there, check compare_commits = agent node only and the get_node_schema prompt hash = champ-v6. Leave it unmerged.
4) 15:00: run LOCK x3 per arm with Haiku runners into runs/nimbus/<branch>/lock/, outcomes only. Run decide.py --lock; log n, EUR per arm and the CI in CHANGELOG. On a rollback, merge the staged fork and read back (C11).
Done when: the amendment is committed before the first LOCK run and the verdict is pushed by 15:30.
```

## C11 · Deploy and read-back · owner companion (code), coach (runs it)
```
Owner: companion writes, coach runs. Repo D:/1Hackathon/events/2026-11-28-happyrobot/build/coach. Goal: prove the agent scored at 16:00 is the one the gate kept.
Companion, 13:00-13:30: write nimbus/readback.py (stdlib) over JSON files the coach saves from:
(1) get_workflows 01a21e9c-d430-7402-a8c5-35c6eb997153: heads of development-branch, champ-v<N> and the newest zz-scorer-public-* branch (the organizers fork our dev head each :15/:45 UTC round);
(2) get_deployment_target (development): live commit, status, commits not deployed;
(3) get_node_schema of the prompt node and the 3 tool nodes on dev head and on the raced fork: sha256 of prompt + initial message + tool descriptions (get_prompt_editing_context is forbidden for this user);
(4) compare_commits from the last KEEP merge to head.
GO only if hash(dev) = hash(raced fork), live = head and Deployed, the diff has adversarial_test rows only, and the scorer head = dev head after the next round. Otherwise NO-GO with the reason.
Coach: rehearse at 13:40 on the nacho-own-2 tests-only merge. At every KEEP: rebase the fork onto the live head first (r5/r6 forks predate 01a221db; unrebased, they delete O-43..O-59 and the OT twins), then hash, PR, merge, read back, create_branch champ-v<N>. No merge after 15:30 except the LOCK rollback. At 15:40, run the same command and put its output in README.
Done when: readback.py and the 13:40 GO line are pushed and the rehearsal is noted in nimbus/FINDINGS.md.
```

## C9 · decide.py gate power · owner coach (Simeón approves)
```
Owner: coach; Simeón approves. Repo D:/1Hackathon/events/2026-11-28-happyrobot/build/coach.
Facts: in coach/gate/stats.py, mixture_L reaches 20 at m=30 only with k>=24 (80% of discordant pairs won). A simulation on champ-v6-r5 puts P(KEEP) for +2 sales in 20 at 15% with 3 reps and 56% with 8.
1) 13:00, offline A/A with no new runs: put 200 random half-splits of the v6 runs through decide.decide and report the false-KEEP and false-ROLLBACK rates.
2) Before race 7, write a prereg amendment. KEEP = stage 2: the top rung candidate (C10) gets 6 FRESH gate reps with a concurrent v6 arm. Test: one-sided alpha 0.05 on the stratified mean EUR difference (sign-flip permutation by test), plus no ROLLBACK under decide.py's current harm and invariant rules, which stay unchanged. Screening runs never enter stage 2.
3) Add decide.py --stage2 with unit tests, the A/A included.
4) Post Simeón one bus line (A/A table, power table, the amendment) and wait for his yes: this changes the KEEP check. If the A/A shows a high invariant false-ROLLBACK rate, put it to him as a question; do not change the rule.
Evidence: the A/A table, the power table, the prereg line, his yes.
Done when: committed by 13:35 with an A/A false-KEEP of 5% or less. Otherwise stay on mixture_L and log why.
```

## C10 · Race orchestration · owner coach
```
Owner: coach. Repo D:/1Hackathon/events/2026-11-28-happyrobot/build/coach.
From race 7, run successive halving. It goes in the same amendment and commit as C9.
- Rung 1 (13:35): up to 8 candidate arms x 1 rep on the gate (C4 allocation), launched in the same minute, plus a concurrent v6 arm and the C2 A/A clone.
- Kill at the rung look: a decide.py ROLLBACK (harm, invariant or discount_over_max; rules unchanged), or the bottom half by mean EUR difference per pair vs the concurrent v6 arm.
- Rung 2: survivors get +2 reps.
- Stage 2 (C9): the top one gets 6 fresh reps.
Decide only at rung looks, never mid-run. Refill freed slots from the top 3 IDEAS.md cards (C7).
Change race.py to rank by mean difference per pair, not summed EUR (pair counts differ, 126-133), and to print rung, runs and minutes.
Log every kill in CHANGELOG with its rung evidence (made by: coach), so every drop is made by a rule.
Evidence: a race table (candidate, rung, runs, mean difference per pair, verdict) in nimbus/FINDINGS.md.
Done when: race 7 ends in a stage-2 verdict by 14:15 within about 600 runs, and race 8 does the same by 14:55.
```

## C15 · Team comms · owner companion
```
Owner: companion. Repo D:/1Hackathon/events/2026-11-28-happyrobot/build/coach.
1) STATE.md "Next actions" is empty: nimbus/state.py next_md() reads only "## <owner>" headings, but context/NEXT.md uses "- **Owner**: ..." bullets under one "#" title. Accept both formats. Read "Demo n/3" from the "## Ready check" boxes in context/DEMO.md (stuck at 0/3). Add a unit test on today's NEXT.md and DEMO.md, then run python -I nimbus/state.py.
2) STATE "Now" puts v6 at 29,914 EUR (72 runs) next to v1 at 13,161 EUR (42 runs): print EUR per run with n. STATE also claims "25 automatic rollbacks": print "11 decide.py rollbacks, 14 dropped CONTINUEs" (the CHANGELOG count).
3) context/prompts/improve.md row 8 says only v1 is frozen, but champ-v6 exists (head 01a221db-3023). Fix the row.
4) Post the protocol to all: "CLAIM <work> until HH:MM" before reading TRAIN runs or writing tests, "ACK <id>" on orders, "DONE <what> <where>". Draft a 2-line WhatsApp message for Simeón to send Nacho (0 bus posts so far).
5) At :20 and :50, post one status line: live version + content hash (C11), last board round (C14), races in flight, next deadline.
Done when: STATE shows every owner's actions and a demo count that moves, the test passes, and it is pushed by 13:20.
```

## S13 · Turn length guardrail · owner scout
```
Owner: scout. Repo D:/1Hackathon/events/2026-11-28-happyrobot/build/coach.
No new "short" candidate. The sentence-cap forks (v5, v20, v23) cut turns over 3 sentences to 0, but words stayed at about 40 and the gate gained nothing.
Instead, from TRAIN dumps only (8 public TRAIN ids + OT-01..OT-18), compute for v6 and for every race-6/7 candidate: median words per Pablo turn after the greeting, words in the first offer turn, and the share of turns over 3 sentences. v6 reference: 45, 59.5 and 39% (64 runs).
Flag as "length-risk" any candidate whose median is more than 20% above v6's (r4-objection lost 5,062 EUR that way, FINDINGS 19). Re-check with a regex that no buyer turn complains about length (v6 era: 0/656).
Post the table (candidate, 3 numbers, flag) to the coach on the bus within 20 minutes of each rung-1 look. The coach adds the flag to the candidate's CHANGELOG evidence.
Done when: the first table is posted by 13:45, it covers every live candidate, and the coach has ACKed it.
```

## S7 · Initial message and first-turn timing · owner coach
```
Owner: coach. Repo D:/1Hackathon/events/2026-11-28-happyrobot/build/coach.
Run this only if the engineer allows "Delay initial message" (S1 question b). On a no, run S3.
Evidence: in 60 of 64 v6 TRAIN runs, the buyer's first words after the greeting get no reply and the buyer speaks twice. Example: champ-v6-r5/01a21e9f-00e8...-1.json (P-006): "Who is it?", then "I'm not interested", and the call ends. 2 of 5 v6 P-006 runs end there. Docs (/voice-agents/prompts-and-tools): if the other party speaks first, the initial message becomes the agent's first turn.
1) Fork coach/r7-greet-delay from development-branch. Run get_node_schema on the prompt node, then set initial_message_delay_ms 2000 (set_initial_message or update_node_config) with the greeting text unchanged. commit_branch; compare_commits must show that field only.
2) Smoke: TRAIN P-006 and P-008 x3 on the fork. Count runs with two buyer messages after the greeting and no Pablo reply (v6: 60/64). Enter race 7 only if it is at most 1 of 6.
3) Race-7 arm (C10), stage 2 per C9. Log with changelog.py: the silence count before/after + the decide line.
Done when: the KEEP is merged, deployed and read back (C11), or ROLLBACK / "not allowed" is logged in CHANGELOG and nimbus/FINDINGS.md.
```

## C4 · Measurement runs · owner coach
```
Owner: coach. Repo D:/1Hackathon/events/2026-11-28-happyrobot/build/coach.
1) Haiku run subagents: after run_adversarial_test, poll until the run is completed AND its northstars list is non-empty and not "waiting". Only then save runs/nimbus/<branch>/<test>-<n>.json. Re-fetch the dumps score.py marks missing=northstar (r5-phase1 6, r5-surplus 2, r4-objection 10, r4-stack 5), re-score, and name any verdict that flips.
2) Launch all arms of a race in the same minute.
3) In the 13:30 prereg amendment (with C9), from champion runs only:
   - tests v6 sold 5/5 at one EUR value get 1 rep per arm, as a harm guard;
   - 0/5 and mixed tests get the freed reps (all 10 candidate wins in races 4-5 came from 0/5 tests);
   - TRAIN + own TRAIN get x1 per arm, for readable diagnosis.
4) Log per race: runs, wall-clock minutes (first to last dump mtime), runs per minute, run_fail count.
Transcripts: TRAIN only. SELECT and LOCK are outcome counts only.
Evidence: the 4-column table for races 4-7 under "Measurement fixes" in nimbus/FINDINGS.md, and score.py on the re-fetched dirs showing missing=-.
Done when: no gate run reads missing=northstar and the allocation is committed before race 7's first run.
```

## C5 · Reported figures (race.py, changelog.py) · owner companion
```
Owner: companion. Repo D:/1Hackathon/events/2026-11-28-happyrobot/build/coach.
Since 12:29, race.py prints public TRAIN+SELECT, own SELECT English and own SELECT Spanish separately. But changelog.py's SCOPE still says "14 of 20: TRAIN+SELECT", while race.py figures() counts TRAIN | SELECT | own SELECT as "public". So CHANGELOG v24-v27 label 133 pairs "public set (14 of 20)" when 99 of them are own SELECT.
1) changelog.py: print two figures, each with n: public (prereg TRAIN+SELECT) and own SELECT English (the deciding own part).
2) race.py figures(): exclude platform run failures and print how many there were; never value them 0. r5-nodoubt reads -1,311 gate EUR with its 3 failed runs and +201 without; decide.py already excludes them.
3) Send the coach the corrected v24-v27 figures on the bus. The coach edits CHANGELOG.
4) Add a unit test per change in tests/.
Never read SELECT or LOCK transcripts.
Evidence: race.py output for races 4-5 before and after, with every changed number listed.
Done when: the tests pass, it is pushed by 13:45, and the coach has ACKed.
```

## C13 · Judged log · owner companion (code), coach (text)
```
Owner: companion (code), coach (log text). Repo D:/1Hackathon/events/2026-11-28-happyrobot/build/coach.
Rubric (context/builderbase-brief-2026-11-28.md:4): a 5 means the loop runs on its own, every change has run evidence, and regressions are rolled back automatically. Today 14 of 25 "rolled back" CHANGELOG entries are CONTINUEs dropped by hand.
1) Coach: the C9/C10 amendment makes every drop a rung-rule verdict. From race 7, no hand drops.
2) Companion: add changelog.py entry fields: the deciding metric (gate EUR per pair with CI), runs and minutes used, the A/A noise line (C9), and the rung of the verdict. List a test under regressions only when its own CI excludes 0 (the same prompt run twice lists 4).
3) Coach, in nimbus/FINDINGS.md:
   - F22 gate power: mixture_L needs k>=24 of 30; P(KEEP, +1 sale) is 1-8%.
   - F23: 2 of 4 race-5 texts quoted a phrase after F20 (v25, v26).
   - F24: the price_quote SQL turns an empty discount_pct into max_pct 15%.
   - F25: "End call after this tool" on create_order declined (0 double orders in 656 TRAIN runs).
4) Coach, in context/INSIGHTS.md: own_buyers.json stores LOCK persona text next to TRAIN; ask BUYERS to split it by split (persona text was displayed twice today; C12 discloses it).
Done when: changelog.py prints the new fields with a test, and the FINDINGS and INSIGHTS lines are pushed by 14:45.
```

## C16 · Hand-in and demo · owner Carlos (outward acts Simeón)
```
Owner: Carlos; outward acts are Simeón's. Repo D:/1Hackathon/events/2026-11-28-happyrobot/build/coach.
1) 12:55: make the first live web call on development-branch. Log 3 lines in context/DEMO.md: the opening, the trap walked through, the close.
2) README.md: put "What ran today" first:
   - the Nimbus loop (nimbus/CLAUDE.md; prereg, score, decide, race and changelog .py);
   - a results table from CHANGELOG with n and CI (v6 KEEP: 22 of 26 discordant pairs, L=166, CI [+34, +204] EUR per pair; 20,381 -> 29,914 EUR on 72 paired runs; each rollback with its verdict);
   - one automatic rollback walked through (v22 r4-detail, harm, L_harm=59);
   - the LOCK line after 15:30, and how to reproduce.
   The old harness gets one line.
3) runs/ is gitignored, so judges see 0 runs. Write nimbus/evidence.py: one row per run with {test label, split, repeat, branch, sold, EUR, flags, run_id, commit_id} and no message text, into evidence/<branch>.jsonl. Commit it; README shows the decide.py command that re-derives a verdict from it.
4) context/DEMO.md: a 4:00 script with clock marks. A2 = the afternoon KEEP, else the LOCK verdict or F22. Board numbers say "public preview".
5) context/HANDIN.md: name, one-line pitch, "what your coach changed and why" (5 lines, each number cited).
6) Tell Simeón the repo is private: judge access and the form by 15:55 (deadline 16:15).
Done when: README and evidence are pushed by 15:30, the script is timed under 4:00 twice, and HANDIN.md is ready.
```

## C2 · Champion control arm and own gate · owner coach
```
Owner: coach. Repo D:/1Hackathon/events/2026-11-28-happyrobot/build/coach.
Why: on own non-1 Gb tests, all 15 race-4/5 forks trailed champ-v6-r5 (mean -56 EUR per run), while 12 of 15 beat it on public SELECT. champ-v6-r5 spans 6 dev commits (11:40-12:12), and a same-prompt A/A (champ-v6-r5 vs development-branch) read +324 EUR over 231 pairs.
1) create_branch coach/r7-aa from development-branch with no edit; compare_commits must show no node change.
2) In race 7 rung 1, launched with the other arms, run r7-aa AND a fresh champion arm (dev head, into runs/nimbus/champ-v6-r7/) on the same gate tests and reps. Haiku runners, outcome counts only.
3) Run decide.py champ-v6-r7 vs r7-aa, and champ-v6-r5 vs r7-aa.
4) Report EUR-per-run deltas for public SELECT and for own SELECT English (1 Gb vs not), with discordant pairs won, L and CI.
5) If the clone loses more than 30 EUR per run to the old arm and about 0 to the fresh one: write a dated prereg amendment, "champion re-run in the same block in every race; no historical pairing". Then re-race r5-noexit on fresh runs alongside the champion in race 8 (new reason: measured control bias).
Log r7-aa in CHANGELOG (made by: coach).
Done when: both decide lines, the split table and the amendment (or "no bias") are in nimbus/FINDINGS.md, pushed by 14:15.
```

## S6 · Answering detail questions · owner coach
```
Owner: coach. Repo D:/1Hackathon/events/2026-11-28-happyrobot/build/coach.
First read r6-nofees's verdict. On a KEEP, fork from the new head and add only the clauses nofees lacks. On a ROLLBACK for harm, park S6 (same mechanism) and log why.
Needs S15's nimbus/twin_facts.json: keep a clause only if it has a row id there or is a price_quote field. Unlike v2 and v9, which both lost: no facts section, no reassurance on doubts, nothing volunteered.
Fork coach/r7-answers. Add one line after L6.4. Edit no LOCKED line and quote no phrase to avoid. The line: "When the customer asks a question, answer only that question in one plain sentence with the true fact, then ask the order question: the quoted fee is the full monthly price and there are no other fees; without a discount there is no commitment, a discount comes with 12 months; installation takes 48 hours; keeping your number is free."
Use the company_docs wording and drop any clause without a row id. Never add a detail the Twin lacks (channels, VAT, mesh setup, upload).
Pre-screen (C8): prompt tests from TRAIN question turns (P-010, P-016, P-009); it must pass at least 7 of 10. Then a race-7 arm (C10/C9).
Evidence: the pass table; the decide.py line; claims.py's invented-claim rate (not above v6); TRAIN sold per question class, v6 vs fork.
Done when: the verdict and run ids are in CHANGELOG and nimbus/FINDINGS.md has a line with per-class counts.
```

## S17 · Revenue per sale · owner companion
```
Owner: companion (reassigned from Carlos). Repo D:/1Hackathon/events/2026-11-28-happyrobot/build/coach. No prompt change.
Write nimbus/waterfall.py. Per branch dir, over valued sales, show list value (12 x catalog plan + extras from nimbus/policy.json, plus setup), then setup waived, then discount, then pocket value. Print sales, EUR, EUR per sale and leakage %. For own buyers, also print the highest-value catalog plan + extras that covers the need within budget, and the gap.
Baseline (v6 TRAIN, champ-v6-r5 + coach/v6-rules-yes): 34 sales, 24,684 EUR, leakage 432 EUR = 1.7%. Discounts cost 285 EUR on 4 sales; setup waivers after an objection cost 147 EUR on 3.
No upsell candidate is raced: on 6 of 8 own TRAIN buyers, the plan chosen already equals the highest-value covering plan.
Reporting rule (the coach adds it to nimbus/CLAUDE.md step 6): a candidate whose gate EUR per sale drops more than 5% vs the concurrent champion is named in its CHANGELOG entry. Board context: our average ticket is 656 EUR, 4th of 11 (12:16 round).
SELECT and own SELECT give outcome numbers only.
Evidence: the table for v1, v6 and each race-6/7 candidate, plus one FINDINGS line.
Done when: it prints, python -I nimbus/state.py runs, and it is pushed by 14:45.
```

## S2 · Persona channel layer (with S12 language) · owner coach
```
Owner: coach. Repo D:/1Hackathon/events/2026-11-28-happyrobot/build/coach.
One fork, coach/r7-channel. Add two sentences right after the persona sentence "You are Pablo, a sales advisor at Nimbus Telecom, calling people who left their number on our website to hear about fiber and mobile offers.":
"You are speaking on the phone: everything you write is read aloud, so write plain spoken sentences only, with no headings, lists or text formatting. Always reply in the language of the customer's last message."
Name no symbol or phrase to avoid (F20). LOCKED lines stay verbatim; compare_commits must show only those sentences.
Evidence from the fork's TRAIN dumps (8 public TRAIN ids + OT ids):
- runs with "**" or list markers in Pablo's turns (v6: 60/64);
- runs where Pablo answers an English buyer in Spanish, or a Spanish one in English, before create_order (v6: 6/64);
- the own SELECT Spanish sold count (report-only harm guard);
- the decide.py line.
It is a race-7 arm (C10/C9). After that, make one web call on the fork with the demo voice and note in one line whether the speech is clean. Ask Simeón to check that the voice node's Languages include English and Spanish. Log with changelog.py.
Done when: KEEP deployed and read back (formatting in at most 5 of 64-equivalent runs, 0 pre-order language mismatches), or ROLLBACK logged.
```

## C7 · Idea queue · owner scout
```
Owner: scout. Repo D:/1Hackathon/events/2026-11-28-happyrobot/build/coach.
Read TRAIN and own TRAIN dumps only (v6: runs/nimbus/development-branch and champ-v6-r5; forks: runs/nimbus/coach/r4-*, r5-*, r6-*).
1) By 14:10, write ONE path bundle for row 1 (1 Gb buyers who need fewer lines than the bundle). Coverage rule: recommend the cheapest plan whose fiber_mb and lines cover every stated need; the surplus comes included at no extra cost; never add an extra the plan already covers; never say a plan does not exist when a bigger one covers it. Add the true cancellation/terms answer from twin_facts.json (S15). New reason vs v10, v14 and v26: each of those fixed one hurdle (r5-surplus P-008-1 sold the lines, then lost on cancellation terms); this bundle fixes the whole path. Quote no phrase to avoid (F20).
2) Rewrite each open idea in context/IDEAS.md as a card: target path (C6 table), seen in public TRAIN yes/no, the next hurdle on a fork that fixed the first one, the mechanism a failure-turn prompt test must show, and a no-quote check.
3) Rank the cards by winnable EUR x public prevalence (mix.py aggregates).
4) Delete ideas already raced, leaving one line each: race id and verdict.
Done when: the bundle and the top 3 cards are on the bus, IDEAS.md is under 6,000 characters, and it is pushed by 15:00.
```

## C14 · Live leaderboard feed · owner companion
```
Owner: companion. Repo D:/1Hackathon/events/2026-11-28-happyrobot/build/coach.
The board page polls a public JSON: GET https://claude-hackathon-leaderboard.happyrobot.dev/api/leaderboard. teams[]: revenue_eur, orders, conversion, avg_ticket, violations, rank, prevRank, deployTimes. scores[]: the last 12 events. Times are UTC.
tools/board.py is already taken (the Mission Control builder), so write tools/board_feed.py: stdlib urllib, read-only GET, no auth, no identifying headers. Poll every 60 s until 15:55 and append new events to runs/board.jsonl (dedupe on team + scored_at).
For each finished :15/:45 UTC round, take the last event per team (interim events exist) and print: our rank, EUR, orders, conversion, average ticket; the gap to #1 in EUR and in orders (gap / our average ticket); and our pooled mean ± SE over the rounds of the same live agent (version + content hash, C11).
Write one row per round to context/LEADERBOARD.md and context/leaderboard.json. Per deploy, add internal public EUR/run vs board EUR/20 (v1: 283 vs 273; v6: 391 vs 368/394).
Aggregate only. It is never a KEEP/ROLLBACK input (nimbus/CLAUDE.md). Alert the coach only if our violations go above 0, or if two rounds of the live agent fall below its first reading minus 2 SE. Note in DEMO.md that ranks within about 1 order are a tie.
Done when: board_feed.py is pushed and 2 rounds after lunch are logged from it.
```

## C6 · Diagnosis (hurdle-path table) · owner scout
```
Owner: scout (reassigned from coach). Repo D:/1Hackathon/events/2026-11-28-happyrobot/build/coach.
Read only TRAIN (8 public ids) and own TRAIN (OT-01..OT-18) dumps of live v6 (runs/nimbus/development-branch, champ-v6-r5). Gate tests by count only.
1) For each lost run, code EVERY hurdle the buyer raised, in order (fit/lines, price, detail/terms, commitment, think-it-over, competitor, turn length), and the turn the sale died.
2) Rebuild the top table of nimbus/FINDINGS.md with these columns: hurdle path | distinct buyers | lost/runs | EUR at stake | winnable (a true answer exists in get_catalog, price_quote or twin_facts.json) | seen in public TRAIN (yes / twin-only) | public-20 prevalence (mix.py aggregates). Twin-only paths do not race (BUYERS 12:27: competitor 1/20, think 0/20 in public).
3) Under the table, give the noise floor: the C9 offline A/A and the MDE per pair at the planned race size (SD about 248 EUR per pair; 120 pairs gives about 63 EUR).
4) Mark the top winnable public path and its fix set. Example: P-008 on r5-surplus had its line framing fixed, then lost on cancellation terms.
Put run ids and n in every cell.
Done when: the table tops nimbus/FINDINGS.md, committed and on the bus by 14:05 (it feeds C7's bundle and race 8).
```

## C8 · Candidate construction (pre-screen + lint) · owner coach
```
Owner: coach. Repo D:/1Hackathon/events/2026-11-28-happyrobot/build/coach.
From race 8 (14:15), pre-screen every new fork at the failure turn before it races. (r5-surplus fired on only 1 of 2 P-008 runs, and that showed only after 266 runs.)
1) From lost TRAIN or own TRAIN runs of the fork's target path, run derive_prompt_test_from_run at the failure turn (the last assistant turn is regenerated). The judge criterion names the behaviour, never persona words, e.g. "quotes the plan without an extra line it already includes" or "states that base plans have no commitment", plus the expected tool call. Run v6 and the fork 10 times each. Race the fork only if it passes at least 7 of 10 and beats v6.
2) Lint each fork with a small script: LOCKED.md lines verbatim, no quoted phrase to avoid (F20; v25 and v26 broke it), at most +40 words, no persona wording. compare_commits shows only the change.
3) A fork may bundle the fixes of one buyer path (C7). Allocation comes from C4 and the concurrent control from C2.
Log per fork: pre-screen pass rate, lint result, words added.
Done when: race 8 has at least 2 pre-screened forks, with their pass tables in the CHANGELOG evidence.
```

## C17 · Hidden-30 proxy validity · owner coach
```
Owner: coach. Repo D:/1Hackathon/events/2026-11-28-happyrobot/build/coach.
The only effect we know is real is v1 -> v6 (board: 5,461 -> 7,367/7,873 EUR; internal public EUR per run: 283 -> 391). Own SELECT now decides most pairs and has never been run on v1.
1) Before 14:15, when race capacity allows (lunch is best), run v1-own (prereg v1_own_branch, never merged) on every own SELECT English test x3 with Haiku runners, into runs/nimbus/v1-own/. Outcome counts only. Never run own LOCK.
2) With score.py, compare v1-own with the concurrent v6 arm (C2): sales and EUR per run, overall and by sub-class (1 Gb / not; budget slack of 2 EUR or less / more), with a cluster-bootstrap CI by test.
3) Write a FINDINGS line: the lift with n and CI, and whether its sign matches the public lift (+38%).
No reweighting this afternoon. If the own lift is about 0 or negative, send Simeón one bus question (the gate may not see real gains) instead of changing the rule.
Done when: the runs are saved and the table and FINDINGS line are pushed by 14:30.
```

## S9 · price_quote and discount_pct descriptions · owner coach
```
Owner: coach. Repo D:/1Hackathon/events/2026-11-28-happyrobot/build/coach.
Wait for coach/r6-tool-guards's verdict, since it edits the same description. Then fork coach/r8-quote-desc from the live head.
Change ONLY the price_quote description and the discount_pct parameter description. Names, required flags and the other parameters stay unchanged. Keep any tool-guards text that KEEPs.
New reason since v7/v12: the Compute quote SQL uses COALESCE(p.disc, max_pct), so an empty discount_pct silently applies 15%. "Applying the available discount" also frames every quote as discounted (14 of 134 v6 TRAIN quotes were).
Description: "Returns the exact final_monthly_fee and setup_fee_due for one plan plus extras. Call it before you say any price and again after any change, and say exactly what it returns. Always pass discount_pct and setup_waived: 0 and false by default. If discount_pct is left empty, the tool applies the maximum discount."
discount_pct: "0 by default; 5, 10 or 15 only after a price objection the right plan cannot solve; never more; any discount comes with the 12-month commitment."
compare_commits must show the price_quote node only; LOCKED.md is untouched. Pre-screen (C8), then race 8 (C10/C9).
Report per arm: share of quotes with discount_pct > 0, EUR per sale, invariant flags.
Done when: the verdict is logged; KEEP deployed and read back, or ROLLBACK logged with those numbers.
```

## S14 · Organizers' grading vs score.py · owner Carlos
```
Owner: Carlos. Repo D:/1Hackathon/events/2026-11-28-happyrobot/build/coach.
Goal: grader parity between nimbus/score.py and the organizers' sale rules (sources/raw/starter_README.md §6-7; context/WHATSAPP-INTEL.md:6).
1) decide.py and score.py have no default --policy/--fields. Without --policy, every own-buyer sale scores 0 and the -200 rule is off (champ-v6-r5: 76,208 EUR with it, 17,989 without). Default both to nimbus/policy.json and nimbus/fields.json, as race.py does.
2) Add checks:
   - fee == (plan + extras) x (1 - discount/100) from the policy catalog (catalog_mismatch);
   - the order's plan, extras, discount and setup_waived equal the last quote's (L6.6);
   - two-order runs get sold=False;
   - a completed dump with empty northstars is "pending", not a failure.
3) tests/test_score_parity.py: one synthetic dump per rule (flip one field, expect the rule's value).
4) Log a prereg.json amendment before the next decide.py call that uses a changed rule. Re-score the race 5-7 dirs and list any verdict that flips.
5) The budget question (monthly fee vs first-year total with setup) goes out in S1's engineer message. If the answer is first-year, flag own sales of the OT-04 (877 > 864) and OT-05 (973 > 960) type and tell the coach: L6.2 "keep setup" then hurts buyers near their cap.
Done when: the tests pass, the flips are listed, and it is pushed by 14:45.
```

## S3 · Phase-1 answer-first (S7 fallback) · owner coach
```
Owner: coach. Repo D:/1Hackathon/events/2026-11-28-happyrobot/build/coach.
Run this only if the engineer says no to "Delay initial message" (S7).
Evidence: in 60 of 64 v6 TRAIN runs, the buyer's first words get no reply. Discovery forks answered far more often (unanswered 0.38-0.50 vs 0.94), but discovery itself never got a KEEP in 6 races (v4, v13, v18, v21, v27, r4-phase1). So this fork adds NO needs question.
Fork coach/r7-answer-first from development-branch. Replace ONLY the v1 sentence "Customers are busy, so don't waste their time with questions." with: "First answer what the customer just said: if they ask who you are or why you are calling, tell them in one sentence." Every other sentence and every LOCKED line stays verbatim; compare_commits must show that sentence only.
Smoke first: TRAIN P-006 and P-008 x3. Continue only if at most 1 of 6 runs leaves the first buyer turn unanswered.
It is a race-7 arm (C10/C9). Evidence:
(a) unanswered-first-turn runs on TRAIN (v6: 60/64);
(b) price_mismatch and discount flags vs v6 (r4-discovery lost on them);
(c) the decide.py line.
Log with changelog.py.
Done when: KEEP deployed and read back, or ROLLBACK logged naming which of (a), (b) or (c) failed.
```

## S4 · Discount rule L6.3 (unlock) · owner coach
```
Owner: coach. Repo D:/1Hackathon/events/2026-11-28-happyrobot/build/coach.
Run this only if r6-price-hold does not KEEP and C6 marks the price-objection path as seen in public TRAIN. Name the fork unlock-L6.3 (LOCKED.md protocol), with CHANGELOG reason: "unlock-L6.3: discount + 12-month commitment lost 4 of 8 discounted v6 TRAIN runs".
Evidence (v6 TRAIN, 64 runs): a discount was offered in 8. 4 lost: OT-03 3/3, where the 42 quote already fit the 44 ceiling and the buyer refused the commitment; and P-008 r1. 4 sold but gave away 285 EUR: OT-04 r2 waived setup and gave 10% in one turn, then 15%.
Replace the L6.3 sentence with exactly: "A discount is the last step. After a price objection, ask once what monthly amount would work for them. If the quote is already within it, keep the price, say so, and ask the order question again. If not, quote the smallest step (5, 10 or 15%, never more) that reaches it, say it comes with a 12-month commitment, and offer it beside the price without commitment so they choose. One concession per turn: never waive the setup fee and discount in the same turn."
L6.1, L6.2 and L6.4-L6.6 stay verbatim; compare_commits must show that sentence only. Pre-screen (C8), then race (C10/C9) with decide.py --fields nimbus/fields.json --policy nimbus/policy.json.
Evidence: the decide line, discounted runs and EUR per sale before/after, flags.
Done when: KEEP deployed and read back, or ROLLBACK logged.
```
