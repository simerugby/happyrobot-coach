# coach

A gated prompt-improvement loop for a HappyRobot sales agent: Claude proposes one atomic edit at a time, code decides KEEP or ROLLBACK on paired runs, and every decision lands in a hash-chained ledger.

## Quick start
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

## Commands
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

## How the loop decides
- **Tiers** from the pilot's τ (completed pairs/min): A at τ ≥ 3 (n_max 120), B at τ 1–3 (n_max = what fits in 25 min, bundles on), C below 1 (twin gate labelled TWIN, needs twin–platform Spearman ≥ 0.5).
- **Panel**: each round gates on a stratified sample of SELECT by archetype, about n_max/2 scenarios (whole worlds × caps × adversary models; 60 at n_max 120), so a KEEP can land before n_max; each gate hands the gate its own coverage (`n_min` = the panel's scenarios, `worlds` = its world ids), so neither a KEEP nor a guard rollback comes before every panel scenario ran once; drawn from the seed the PREREG line pre-registers (`prereg.guard.panel`); the run reports how much of SELECT the rounds covered.
- **Pairs**: both arms run each panel scenario × replicate in one batch, in alternating order, round-robin over archetypes; no KEEP before every panel scenario ran once. An env-error pair is re-queued once; a second failure reaches the gate as a pair with the failed arm (the run-failure guard sees it) and never counts as coverage; a 429/5xx storm pauses and counts nothing.
- **Rounds**: the next round's preparation runs while the gate decides; a KEEP discards it and re-prepares on the new champion. Bundles apply their bullets on the champion's own indices (descending index order), never carry a RESTRUCTURE or two edits of one paragraph, and are linted before the gate (a blocked bundle gets its own REJECTED_LINT line and the top finalist gates alone); after a KEEP the next bundle carries one bullet on the kept (mode, op). The proposer's digest carries the kept lever and, per loss mode, a won TRAIN seller line of the same archetype beside the lost turn. A rejected bundle is bisected on the twin; its clean bullets return to the queue. `Coach.watch()` re-tests the new champion against the previous one and rolls back on a reversed L ≥ 20; `run` does not call it yet.
- **Stops**: a round without finalists is retried once: the next round re-reads TRAIN, carries the rejected cards' lint messages and skips their modes (else the top loss mode; all modes return once every one is skipped). Two such rounds in a row stop the run (`no_finalist`); re-running then retries instead of replaying the stop. The run ends only at a named stop, printed on the `run:` line: `time_box` (`--until`), `max_rounds`, `decision_cap`, `budget`, `no_finalist`, or the signal's name.
- **Cost**: the day cap is $60 (DECISIONS M1). The plan caps decisions at $60 ÷ the planned cost per iteration and prints it (`day cap:`); no round starts once spend plus one planned iteration would pass $60, and `spend:` prints after the run.
- **Transcripts**: every conversation (TRAIN, race, pilot, A/A, gate, LOCK) is written to `runs/transcripts/` beside the ledger, one RunRecord per file, named by its percent-encoded req id (`coach.loop.transcripts.path(dir, req_id)`). A resumed process reuses the stored TRAIN conversations instead of re-running them.
- **Resume**: every step goes through `runs/loop/journal.jsonl`; a stopped run replays it and makes 0 duplicate writes. `coach.loop.resume_bench(seed, kills)` is B12's harness: SIGTERMs at seeded points inside gates, each followed by a resume on the same fake.

## Layout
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

## Checks
From this folder, exit 0 = pass:
```
python -I -m unittest discover -s tests/contracts -t .
python -I -m unittest discover -s tests/<lane> -t .
```
