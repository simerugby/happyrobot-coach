# Team 8 · Claude coaches Pablo (HappyRobot x Claude hackathon, 2026-11-28)

## TL;DR

- **Approach:** Claude is the coach. It reads lost sales on training tests only, changes ONE thing in Pablo's prompt on its own HappyRobot branch, and code (`nimbus/decide.py`) decides KEEP or ROLLBACK on fresh paired runs against a same-time copy of the live agent. Only a KEEP is merged and deployed.
- **Today:** 50 changes, 5 deployed, 45 rolled back before any customer heard them (`CHANGELOG.md`). Final agent: v49, deployment 0961a8f.
- **Proof:** on holdout tests no session ever read, the starting agent earned 21,932 EUR and the coached one 32,616 EUR (+49%).

## How to run the coach

Python 3.11, standard library only. Secrets stay in environment variables.

1. Open Claude Code in this folder with the HappyRobot MCP signed in to the team org.
2. Tell it: "Read `nimbus/CLAUDE.md` and run the loop." That file is the full procedure; the session then runs:
   - `python -I nimbus/prereg.py runs/nimbus/tests.json`: splits the tests into TRAIN / SELECT / LOCK before any transcript is read;
   - per change, over MCP: `create_branch` -> `update_prompt` -> `commit_branch` -> `compare_commits` (the diff must hold only that change);
   - runs the fork and a fresh champion arm in the same minute, then `python -I nimbus/decide.py <champion runs> <fork runs> --stage2 --fields nimbus/fields.json --policy nimbus/policy.json` -> KEEP / ROLLBACK;
   - on KEEP: pull request, merge, deploy, read back the deployed commit; every decision: `python -I nimbus/changelog.py add ...` into `CHANGELOG.md`.
3. Check our numbers without the platform: `python -I nimbus/evidence.py` (one outcome row per saved run, in `evidence/`) and `python -I nimbus/aa.py <run folder>` (the gate tested against itself).

## What ran today

Claude coached Pablo, the Nimbus sales agent, through a gated loop from 10:50 onward. Of 50 changes, one per branch, 45 were rolled back before any customer saw them and 5 were deployed (CHANGELOG.md, v2 to v51). The check that matters most ran at 14:31 on tests no session had ever read: v1 earned 21,932 EUR and the then-live v15 earned 32,616 EUR (+49%), with 32 of 47 discordant pairs won, CI [+13, +228] EUR per pair, no rule breaks and no regression (nimbus/FINDINGS.md 29).

## How the loop works

1. **Split before reading.** `nimbus/prereg.py` splits the 20 public tests into TRAIN 8, SELECT 6 and LOCK 6 by a hash of seed 20261128 and the test id, before any transcript was read. Our own buyers split the same way: 55 own SELECT, 53 own LOCK (`nimbus/prereg.json`).
2. **Diagnose on TRAIN only.** Only TRAIN transcripts are read; loss causes are ranked by EUR at stake (`nimbus/hurdles.py`).
3. **Change one thing.** Each candidate is one prompt or tool-description edit on its own HappyRobot branch. `compare_commits` must show only that edit, and lines a past KEEP proved (`nimbus/LOCKED.md`) change only with a written unlock.
4. **Confirm on fresh runs.** `nimbus/score.py` scores each run (sale, EUR, invariant flags) and `nimbus/decide.py` compares paired runs. Since 13:46 (prereg) a candidate is confirmed on fresh runs launched next to a same-time champion arm (`decide.py --stage2`, a permutation test).
5. **Ship or roll back.** A KEEP goes PR, merge, deploy and a read-back of the deployed commit; anything else never goes live. `nimbus/changelog.py` logs each entry with the rule that decided it and its run cost.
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
| v42 | 14:12 | One verbatim company_docs line: "That monthly price is final: Nimbus has no other fees." | Fresh stage 2, p = 0.0072 (bar 0.025), +12,558 EUR over 197 pairs, CI [+22, +129] per pair; public sales 23 to 31 of 36. PR #15, deployment 724f22a read back = dev head 01a22248-d051 |
| v43 | 14:42 | Bluewave answer: ask what they pay and need, quote the covering plan, 10% only if they still prefer the other offer | Pre-registered Bluewave rule: +2,964 EUR per 20 Bluewave pairs, full gate +3,301 EUR, p = 0.24 (a point estimate, said as such); on 8 buyers shaped like the scored ones it sold 19 of 24 vs 17 of 24 |
| v49 | 15:21 | One verbatim company_docs line: "A discount lasts the 12 months of the commitment. From month 13 the plan returns to its list price." | Pre-registered expected-value rule: P(gain > 0) = 0.919 on 182 fresh pairs, +5,626 EUR, CI [0, 67] per pair; public 12,007 to 12,788 EUR. PR #17, deployment 0961a8f read back = dev head 01a22287-6be9 |

## One rollback, start to finish

r12-fit won its first race by +3,293 EUR. Its fresh confirmation, next to a fresh v6 arm, came back at -4,145 EUR, p = 0.82, with a discount over the new 10% cap. The gate rolled it back; nothing live changed (CHANGELOG v39). A second one: the commitment fact r19 lost 4,981 EUR over 203 fresh pairs and public sales fell from 28 to 22 of 36; it never went live (CHANGELOG v47).

## Keeping the gate honest

- **We tested the gate on v6 against itself** (`nimbus/aa.py`, commit 40c91d4). The old flag rule rolled v6 back against itself 10.5% of the time at about 120 pairs; the scaled margin we adopted, 0%. The fresh-run test picks a false winner 3.0% of the time.
- **We stopped comparing against stale runs.** The same v6 scored lower in the afternoon (FINDINGS 26; CI includes 0), so from then on every candidate ran against a same-time champion arm.
- **We gated on buyers like the public 20**, all English: our Spanish and off-simulator tests became report-only (FINDINGS 21, 22).
- **Every rule change was written** into `nimbus/prereg.json` before the verdict it governs.
- **Pablo stays inside the organizers' rules:** the same three tools with unchanged names and parameters, one create_order, prices only from price_quote. In the scored board runs we checked, 0 invalid orders and 0 discounts above 10% (CLAIMS).

## Check our numbers

`evidence/<branch>.jsonl` holds one row per saved run (regenerated at 15:55): test, split, repeat, branch, run id, commit id, sold, EUR, flags. It holds no transcript text. Rebuild: `python -I nimbus/evidence.py`. Replay the gate test: `python -I nimbus/aa.py <champion run folder>`. Raw dumps stay local because they hold the conversations.

## What we learned

- One verbatim company fact, placed where the buyer asks, won (v42). Whole facts sections lost twice (FINDINGS 13, 17).
- Naming the phrase you want gone makes Pablo say it more (FINDINGS 20).
- A first race overstates a gain; only fresh runs settle it (CHANGELOG v39).

---

## The coach harness (built before the event)

A gated prompt-improvement loop for a HappyRobot sales agent: Claude proposes one atomic edit at a time, code decides KEEP or ROLLBACK on paired runs, and every decision lands in a hash-chained ledger.

### Quick start
Python 3.11, standard library only, nothing to install. From this folder:
```
python -I tools/holdout.py regen               # runner + standby only: held-out buyers/worlds from the local store (not in git)
python -I coach.py doctor --world fake          # python, disk, RAM, claude CLI, assets, world
python -I coach.py probe  --world fake --check  # read-only: describe(), the agent, production()
python -I coach.py init   --world fake          # pre-registration: prereg.json + the PREREG ledger line
python -I coach.py run    --world fake --until 14:15 --check   # prints the tier plan, the panel and the stages
python -I coach.py run    --world fake --until +3m             # pilot, pre-registration, A/A, then rounds
python -I coach.py lock   --world fake                         # final pick and LOCK from the run's journal
```
For HappyRobot, set `HAPPYROBOT_API_KEY` in the environment (never on the command line) and use `--world live`; `HAPPYROBOT_BASE_URL` picks the cluster (default US). A live `run` also needs `COACH_POLICY=<the day's policy.json>` and `COACH_LLM=cli` or `api`.

`--world fake` runs the real lanes on the L1 adapter over `assets/fake_hr`; with `COACH_LLM=stub` (the default) the twin is `FakeTwin` (the fake's scripted buyer, run locally) and the brain answers from rules and the playbook fixes (proposer label `fake-brain`): no model is called.

### Commands
Every command takes `--world fake|live` and `--check`. `--check` is read-only: it prints what the command would do and writes nothing. Exit 0 = ok, 1 = a failed check, 2 = a refusal (bad arguments, missing key, unmerged lane).

| Command | Does |
|---|---|
| `doctor` | environment check before the day (STRATEGY §6, 08:30) |
| `probe` | read-only probe; without `--check` it also writes the prompt back, unchanged, to a scratch fork and compares the read-back |
| `init` | checks v0 carries the policy's required lines (refuses if not), then pre-registers: metric, guards, splits hash, caps, adversary models, northstars, invariants and policy hashes; refuses a different prereg once one exists |
| `run --until HH:MM\|+Nm [--rounds N] [--auto-promote] [--stage]` | adversary probe (one platform start per model name; a refused name runs as the platform's default adversary, `COACH_PLATFORM_MODELS=keep\|none` skips it), pilot (one timed batch of v0-vs-v0 pairs: tau, tier, n_max, cadence; skipped with `--tau` or a saved `pilot.json`), pre-registration and its PREREG line, A/A (refuses to start, exit 2, if either v0 arm trips an invariant or the A/A sanity fails), then rounds until a named stop (below); SIGINT/SIGTERM stop at the next safe point, and re-running resumes from the journal. Promotion is off unless `--auto-promote`; `--stage` runs one round past the journal with promotion off and labels its VERDICT line `LIVE` |
| `lock` | replays the run from the journal, final pick on the twin, then LOCK: the pick against v0, K=3; ships if the point estimate is > 0, claims significance only if the CI excludes 0, else LOCKs the previous champion; two uses at most; writes and seals the shipped prompt (v0 if nothing ships) into the champion slot |
| `freeze` | production to 100% champion with no experiment, then prints `production()`; refuses (exit 2) before a LOCK seal or while the champion slot holds anything but the sealed prompt; live needs `--yes` |
| `bench variant --bundle <rounds/r<n>> --variant <handle> [--vs main]` | a teammate generator (`coach/brain/variants/<handle>/__main__.py`, JSON on stdin, Cards on stdout, run as a copy outside the repo with a scrubbed environment and a 120 s cap) against main's proposer on one TRAIN bundle (`<dir>/bundle.json`); prints one `bench variant ...: result WIN\|LOSE\|TIE` line for the PR body; a newer round with another champion prints `REBASE: champion changed` (exit 1); never `--world live` |

### How the loop decides
- **Tiers** from the pilot's τ (completed pairs/min): A at τ ≥ 3 (n_max 120), B at τ 1–3 (n_max = what fits in 25 min, bundles on), C below 1 (twin gate labelled TWIN, needs twin–platform Spearman ≥ 0.5).
- **Panel**: each round gates on a stratified sample of SELECT by archetype, about n_max/2 scenarios (whole worlds × caps × adversary models; 60 at n_max 120), so a KEEP can land before n_max; each gate hands the gate its own coverage (`n_min` = the panel's scenarios, `worlds` = its world ids), so neither a KEEP nor a guard rollback comes before every panel scenario ran once; drawn from the seed the PREREG line pre-registers (`prereg.guard.panel`); the run reports how much of SELECT the rounds covered.
- **Pairs**: both arms run each panel scenario × replicate in one batch, in alternating order, round-robin over archetypes; no KEEP before every panel scenario ran once. An env-error pair is re-queued once; a second failure reaches the gate as a pair with the failed arm (the run-failure guard sees it) and never counts as coverage; a 429/5xx storm pauses and counts nothing.
- **Rounds**: the next round's preparation runs while the gate decides; a KEEP discards it and re-prepares on the new champion. Bundles apply their bullets on the champion's own indices (descending index order), never carry a RESTRUCTURE or two edits of one paragraph, and are linted before the gate (a blocked bundle gets its own REJECTED_LINT line and the top finalist gates alone); after a KEEP the next bundle carries one bullet on the kept (mode, op). The proposer's digest carries the kept lever and, per loss mode, a won TRAIN seller line of the same archetype beside the lost turn. A rejected bundle is bisected on the twin; its clean bullets return to the queue. `Coach.watch()` re-tests the new champion against the previous one and rolls back on a reversed L ≥ 20; `run` does not call it yet.
- **Stops**: a round without finalists is retried once: the next round re-reads TRAIN, carries the rejected cards' lint messages and skips their modes (else the top loss mode; all modes return once every one is skipped). Two such rounds in a row stop the run (`no_finalist`); re-running then retries instead of replaying the stop. The run ends only at a named stop, printed on the `run:` line: `time_box` (`--until`), `max_rounds`, `decision_cap`, `budget`, `no_finalist`, or the signal's name.
- **Cost**: the day cap is $60 (DECISIONS M1). The plan caps decisions at $60 ÷ the planned cost per iteration and prints it (`day cap:`); no round starts once spend plus one planned iteration would pass $60, and `spend:` prints after the run.
- **Transcripts**: every conversation (TRAIN, race, pilot, A/A, gate, LOCK) is written to `runs/transcripts/` beside the ledger, one RunRecord per file, named by its percent-encoded req id (`coach.loop.transcripts.path(dir, req_id)`). A resumed process reuses the stored TRAIN conversations instead of re-running them.
- **Resume**: every step goes through `runs/loop/journal.jsonl`; a stopped run replays it and makes 0 duplicate writes. `coach.loop.resume_bench(seed, kills)` is B12's harness: SIGTERMs at seeded points inside gates, each followed by a resume on the same fake.

### Layout
Frozen interfaces and lane ownership: `CONTRACT.md`.

| Path | What |
|---|---|
| `coach.py` | CLI entry |
| `coach/contracts.py` | record shapes, `validate(kind, obj)`, the closed reason set, shared adapter errors |
| `coach/stubs.py` | `StubSimulator`, `StubAdapter`, `StubLLM` |
| `coach/llm.py` | `complete()`; backend by `COACH_LLM=stub` (default) / `cli` / `api` |
| `coach/{hr,prompt,sim,score,gate,brain,loop,ledger}/` | lanes L1-L8 |
| `assets/` | prebuilt fake HappyRobot, buyer bank, playbook, probe (vendored, read-only) |
| `vendor/` | HappyRobot OpenAPI v2 and the coach subset |
| `runs/` | live data, gitignored |

### Checks
From this folder, exit 0 = pass:
```
python -I -m unittest discover -s tests/contracts -t .
python -I -m unittest discover -s tests/<lane> -t .
```
