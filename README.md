# coach

A gated prompt-improvement loop for a HappyRobot sales agent: Claude proposes one atomic edit at a time, code decides KEEP or ROLLBACK on paired runs, and every decision lands in a hash-chained ledger.

## Quick start
Python 3.11, standard library only, nothing to install. From this folder:
```
python -I coach.py doctor --world fake          # python, disk, RAM, claude CLI, assets, world
python -I coach.py probe  --world fake --check  # read-only: describe(), the agent, production()
python -I coach.py init   --world fake          # pre-registration: prereg.json + the PREREG ledger line
python -I coach.py run    --world fake --until 14:15 --check   # prints the tier plan and its cost line
```
For HappyRobot, set `HAPPYROBOT_API_KEY` in the environment (never on the command line) and use `--world live`; `HAPPYROBOT_BASE_URL` picks the cluster (default US).

## Commands
Every command takes `--world fake|live` and `--check`. `--check` is read-only: it prints what the command would do and writes nothing. Exit 0 = ok, 1 = a failed check, 2 = a refusal (bad arguments, missing key, unmerged lane).

| Command | Does |
|---|---|
| `doctor` | environment check before the day (STRATEGY §6, 08:30) |
| `probe` | read-only probe; without `--check` it also writes the prompt back, unchanged, to a scratch fork and compares the read-back |
| `init` | pre-registration: metric, guards, splits hash, caps, adversary models, northstars, invariants and policy hashes; refuses a different prereg once one exists |
| `run --until HH:MM` | the loop until the given time (hard stop 14:15); SIGINT/SIGTERM stop at the next safe point, and re-running resumes from the journal |
| `lock` | LOCK: the pick against v0, K=3; ships if the point estimate is > 0, claims significance only if the CI excludes 0, else LOCKs the previous champion; two uses at most |
| `freeze` | production to 100% champion with no experiment, then prints `production()`; live needs `--yes` |

## How the loop decides
- **Tiers** from the pilot's τ (completed pairs/min): A at τ ≥ 3 (n_max 120), B at τ 1–3 (n_max = what fits in 25 min, bundles on), C below 1 (twin gate labelled TWIN, needs twin–platform Spearman ≥ 0.5).
- **Pairs**: both arms run each scenario × replicate in one batch, in alternating order, round-robin over archetypes; no KEEP before every scenario ran once. An env-error pair is re-queued once and never counted; a 429/5xx storm pauses and counts nothing.
- **Rounds**: the next round's preparation runs while the gate decides; a KEEP discards it and re-prepares on the new champion. A rejected bundle is bisected on the twin; its clean bullets return to the queue. A watch re-tests the new champion against the previous one and rolls back on a reversed L ≥ 20.
- **Resume**: every step goes through `runs/loop/journal.jsonl`; a stopped run replays it and makes 0 duplicate writes.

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
