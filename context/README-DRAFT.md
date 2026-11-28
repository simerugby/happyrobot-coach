# What ran today

Claude coached Pablo, the Nimbus sales agent, through a gated loop from 10:50 onward. It tried 41 changes, one per branch. 38 never went live: the gate rolled them back or they could not show a gain. 3 were deployed (CHANGELOG.md, v2 to v42). The check that matters most ran at 14:31 on tests no session had ever read: v1 earned 21,932 EUR and the live v15 earned 32,616 EUR (+49%), with 32 of 47 discordant pairs won, CI [+13, +228] EUR per pair, no rule breaks and no regression (nimbus/FINDINGS.md 29).

## How the loop works

1. **Split before reading.** `nimbus/prereg.py` splits the 20 public tests into TRAIN 8, SELECT 6 and LOCK 6 by a hash of seed 20261128 and the test id, committed before any transcript was opened. Our own buyers (`nimbus/own_buyers.json`) are split the same way: 55 own SELECT, 53 own LOCK (`nimbus/prereg.json`).
2. **Diagnose on TRAIN only.** The coach reads TRAIN transcripts, never SELECT or LOCK, and ranks loss causes by EUR at stake (`nimbus/hurdles.py`).
3. **Change one thing.** Each candidate is one prompt or tool-description edit on its own HappyRobot branch. `compare_commits` must show only that edit, and lines a past KEEP proved (`nimbus/LOCKED.md`) change only with a written unlock.
4. **Confirm on fresh runs.** `nimbus/score.py` scores each run (sale, EUR, invariant flags) and `nimbus/decide.py` compares paired runs. Since 13:46 (prereg) a candidate is confirmed on fresh runs launched next to a same-time champion arm (`decide.py --stage2`, a permutation test).
5. **Ship or roll back.** A KEEP goes PR, merge, deploy, then a read-back that the deployed commit is the branch head. Anything else never reaches the live agent. `nimbus/changelog.py` writes the entry, including the rule that decided it and the runs it cost.
6. **Holdout.** LOCK runs on tests nobody read, as the last word on the deployed agent.

```mermaid
flowchart LR
  A[prereg.py split] --> B[read TRAIN losses]
  B --> C[one change on a fork]
  C --> D[fresh paired runs vs same-time champion]
  D -->|KEEP| E[PR, merge, deploy, read-back]
  D -->|no gain| F[rollback: nothing live changes]
  E --> G[changelog.py entry]
  F --> G
  G --> B
  E --> H[LOCK on never-read tests]
```

## What shipped

| version | time | change | evidence (CHANGELOG.md) |
|---|---|---|---|
| v6 | 11:40 | Replaced "do whatever it takes... best possible price" with rules: prices only from `price_quote`, keep the setup fee unless the customer objects, discount as the last step, order only on an unconditional yes | 22 of 26 discordant pairs won, CI [+34, +204] EUR per pair; 20,381 to 29,914 EUR over 72 runs each |
| v41 | 13:55 | Discount cap 15% to 10% after the organizers' 13:36 policy change | Fast-track: 0 over-cap discounts against 1 on v6; the step-7 re-check against a fresh v6 passed (FINDINGS 27) |
| v42 | 14:12 | One verbatim company_docs line: "That monthly price is final: Nimbus has no other fees." | Fresh stage 2, p = 0.0072 (bar 0.025), +12,558 EUR over 197 pairs, CI [+22, +129] per pair; public sales 23 to 31 of 36 |

## One rollback, start to finish

r12-fit looked like the best idea of the day: +3,293 EUR on its first race. The fresh confirmation, launched next to a fresh v6 arm, came back at -4,145 EUR, p = 0.82, plus a discount over the new 10% cap. The gate rolled it back and nothing live changed (CHANGELOG v39).

## Keeping the gate honest

- **We tested the gate on v6 against itself** (`nimbus/aa.py`, commit 40c91d4). The old flag rule rolled v6 back against itself 10.5% of the time at about 120 pairs. The scaled margin we adopted does it 0% of the time, and the fresh-run test picks a false winner 3.0% of the time.
- **We stopped comparing against stale runs.** The same v6 scored lower in the afternoon (FINDINGS 26; CI includes 0), so from then on every candidate ran against a same-time champion arm.
- **We gated on buyers like the public 20.** Those are all English, and our own set was not (FINDINGS 21). Spanish and off-simulator tests became report-only (FINDINGS 21, 22).
- **Every rule change was written** into `nimbus/prereg.json` before the verdict it governs.

## Check our numbers

`evidence/<branch>.jsonl` holds one row per saved run (5,595 rows): test, split, repeat, branch, run id, commit id, sold, EUR, flags. It holds no transcript text. Rebuild it with `python -I nimbus/evidence.py`, and replay the gate test with `python -I nimbus/aa.py <champion run folder>`. The raw run dumps stay local because they contain the conversations.

## What we learned

- One verbatim company fact, placed where the buyer asks, won (v42). Whole facts sections lost twice (FINDINGS 13, 17).
- Naming the phrase you want gone makes Pablo say it more (FINDINGS 20).
- A first race overstates a gain; only fresh runs settle it (CHANGELOG v39).
