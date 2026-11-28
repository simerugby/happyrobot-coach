# CLAIMS · every number shown to Simeón, the judges or the demo: claim · source · kind · status
Kinds: MEASURED (our runs, a scorer output) · SIMULATED (a model run on our real runs) · OFFICIAL (organizers, Twin) · ARITHMETIC · ESTIMATE (labelled; never on stage). A number without a row here is not said.

| claim | source | kind | status |
|---|---|---|---|
| Max discount 10%, steps 5/10; FIB_600_2 = 49 EUR (was 55) | Twin discount_policy + catalog, read 13:42-13:47 by Carlos, BUYERS and the coach; organizers spoken 13:36 (Plaud of_761b45ae) | OFFICIAL | confirmed (3 reads) |
| A discount above the max scores -200 per order | organizers' sale rules, 10:51 (context/WHATSAPP-INTEL.md) | OFFICIAL | confirmed |
| Live v6 gave 15% in practice runs | runs c26b5575, 3d58c874, OT-12 (2 runs), via carlos-scout 13:43 | MEASURED | confirmed; their count among hidden buyers is unknown |
| 49 x 0.9 = 44.10 < Bluewave 45 | catalog 49, max 10%; Bluewave 45 from the organizers 13:36 | ARITHMETIC | true; any spoken price must still come from price_quote |
| Two-step check: 3.0% false winners; power 31 / 61 / 94.5% for +1 / +2 / +3 sales per 20 | nimbus/aa.py, commit 40c91d4 (13:25): 200 half-splits of pooled v6 runs (~120 pairs) | SIMULATED | the gains are injected into real v6 runs (a buyer's unsold run becomes a sale at random); it measures the test, not any candidate |
| Today's check: 0% false winners; power 5.5 / 16 / 50% | same run, decide.py after PR #1 | SIMULATED | as above |
| Margin-3 rule rolls v6 back vs itself 10.5%; scaled margin and sign test 0.0% | same run, 40c91d4 | SIMULATED | as above; "(c) lets more real breaks through" is reasoning, not measured |
| r6-nofees ahead of v6 twice: screen +1,157 EUR on the gate (CI [-65, +110]); fresh 26,699 -> 28,668 EUR (CI [-20, +73]), public sales 12 -> 15 of 18 | coach race outputs, runs/nimbus/coach/r6-nofees and r6-nofees-s2 vs a concurrent v6 | MEASURED | positive both times; both CIs include 0, so not yet confirmed |
| r12-fit +3,293 EUR on the gate (CI [-26, +91]), public +1,456, own EN +1,333 | coach race output vs a concurrent v6 (tests-staging) | MEASURED | did NOT replicate: fresh concurrent runs -4,145 EUR, stage-2 p = 0.82 (CHANGELOG v39); the screen gain was noise |
| v6 scored 7,367 / 7,873 / 8,684 / 7,809 / 7,694 on the board | context/LEADERBOARD.md, 5 readings 11:47-12:53 | OFFICIAL | the same agent all five times |
| The board re-scores every round, not only on deploy | 12:49-12:53: our value moved 7,809 -> 8,280 -> 7,620 -> 7,694 while "deploys scored" stayed at 5 | OFFICIAL | confirmed |
| The same v6 sells less now than this morning: gate 33,992 -> 31,521 EUR, public 12,376 -> 10,893 on the same 115 pairs | nimbus/FINDINGS.md 26 (11:00-12:30 vs 13:05-13:20) | MEASURED | the point estimate is down, but the CI [-87, +37] per pair includes 0: likely drift, NOT proven |
| Detail questions: 13 of 37 runs lost, 8,293 EUR at stake | nimbus/hurdles.py (d994b0e) over 84 unique TRAIN + own TRAIN v6 runs | MEASURED | regex-coded, spot-checked on 2 buyers |
| Fast-track live in ~15 min; a full race takes 40+ min | coach's smoke ETA 14:05 (said 13:4x); confirmation races took ~25-40 min today | ESTIMATE | labelled |
| v13 deployed 13:55: discounts 5 or 10%, 0 over-max discounts in the smoke vs a concurrent v6 (v6 had one -200); smoke gate 6 of 7 discordant pairs won | coach bus 13:55; PR #13; deployment cb3f36d = dev head 01a22238-dba0 | MEASURED | smoke only (small n); the step-7 re-check is running |
| v42 = r15 'no other fees' DEPLOYED 14:12: stage 2 vs a concurrent v41 (v13), p = 0.0072, gate +12,558 EUR over 197 fresh pairs, public sales 23 -> 31 of 36 | coach bus 14:12; PR #15; deployment 724f22a = dev head 01a22248-d051 | MEASURED | the first statistically confirmed KEEP since v6 (alpha 0.025 declared); the public subset is our TRAIN+SELECT copy, not the board |
| v13 (v41) passed its step-7 re-check vs a fresh v6 (no rollback) | coach bus 14:12 | MEASURED | so the 14:06 board reading of 3,696 was not a v13 regression on our gate |
| LOCK passed 14:31: on the never-read LOCK set (6 public + 26 own English tests x 3), v1 21,932 EUR -> v15 32,616 EUR (+10,684, +49%), no invariant flag, no lock_regression | coach bus 14:32; runs/nimbus/*/lock (unread transcripts) | MEASURED | the holdout: tests no session read; the closest proxy we have for the hidden 30 |
| v16 = r14b Bluewave counter DEPLOYED 14:42 under the pre-registered D2 rule: Bluewave pairs +2,964 EUR per 20, full gate +3,301 EUR (p = 0.24, NOT significant) | coach bus 14:42; PR #16; deployment a2dda30 = dev head 01a22264-7f6c | MEASURED | a point-estimate ship by the D2 rule adopted before the verdict; say 'not significant' if asked |
| r17 clean prompt: P(gain > 0) = 0.72, below the 0.80 bar, not shipped; r18 one concession not shipped | coach bus 14:42 | MEASURED | D3 tier 2 bar not met |
