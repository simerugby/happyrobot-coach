# Night 2 status (2026-11-28, integrated 08:10-08:25 local)

The night run crashed the host at 04:24. Windows logged LowMemory events at 04:07, 04:13 and 04:24 while several lanes
ran claude-CLI twin processes at the same time. The B02 lane alone ran with `COACH_TWIN_PROCS=16` (its commit, 04:12).
Main is `06b3f2a`, pushed. All six branches were merged and none were reverted.

## Branches

| Branch | State | What it changes |
|---|---|---|
| n2 | merged | `tools/check.py fast\|slow\|all` (fast tier is about 25 s; slow tier = `tools/check_tiers.json`), `ruff.toml`, `.oxlintrc.json` |
| n11 | merged + 1 fix | opt-in speed features: race every arm of a stage in one twin batch, `COACH_COVERAGE_BATCH=1`, a host-wide twin cap sized from free RAM (`COACH_TWIN_PROCS` overrides it), `COACH_PLATFORM_CONCURRENCY`, `bench/n11.py` |
| n1 | merged | calibration fixes: the seller sheet (v0) states the terms, feasibility checks terms as well as price, the panel is stratified by floor, gate terminal look, calibration pilot, `bench/NUMBERS.md` |
| nb2-b02 | merged | B02 live-run row; `COACH_BENCH_RECORDS` keeps RunRecords |
| nb2-b10 | merged | `bench/b10_wallclock.py` (fake platform with U(60,120) s latency, 10-server FIFO queue) and `bench/race_timing.py`; no row |
| nb2-B13 | merged | `bench/b13_cold.py`, `bench/b13_latency.py`, smoke log `bench/b13/20261128T025355Z/` |

Fixes made during integration:
- **n11:** `coach/loop/width.py` imported `bench.procs`, which broke `test_coach_never_imports_bench_blind`. The
  cap now lives in `coach/procs.py`, and `bench/procs.py` is an alias for it (`e58123e`).
- **n1:** changed the buyer generator, so the held-out populations in the tree were stale (`test_terms`,
  `test_holdout`). They were regenerated from the store seed and recorded with `tools/holdout.py capture`. The old
  manifest is saved as `local/happyrobot-holdout/manifest.pre-n1-merge.json`.
- **nb2-b02:** `bench/results.tsv` conflict resolved by keeping every row; `NUMBERS.md` regenerated.

## Suite

- `python -I tools/check.py fast` was run after each merge. At the end: 698 tests, 1 failure, ruff PASS.
- Non-simulation slow tests (`FailClosed` and the ledger tamper test): 9 tests, OK.
- Not run, because of this morning's no-simulation and no-bench rule: `tests.gate.test_sim` (Monte Carlo) and
  `tests.bench.test_bench.TestDry` (runs every bench script with `--dry`).
- The remaining failure is `test_the_research_codex_has_not_moved_since_the_copy`, and it only happens on this host.
  `research/sales/codex.json` changed at 03:19 (the N5 lane added 27 rows), but the coach's copy was not re-pinned.
  The test is skipped in clones because `research/` is outside the repo. Re-copying the codex changes the proposer's
  input, so that call is left to a human.

## Bench rows from the night (`bench/results.tsv`)

| Id | Time (UTC) | Sha | Measured | Status |
|---|---|---|---|---|
| B04 | 03:02 | b631bf9 | keep +20 = 0.819, keeps -10 = 0, keep +10 = 0.205, S06 false keep 0.0112, trials 4000 | PASS |
| B03a | 03:02 | b631bf9 | false keep 0.63% (rho 0.3) / 0.57% (rho 0.5), trials 4000 | PASS |
| B02 | 03:08 | f9ffc91 | discordant 5/10, tau known 0.2, tau Haiku-Sonnet 0.2; Haiku rates 0.17/0.00/0.03/0.00/0.03, Sonnet 0.30/0.10/0.05/0.05/0.05 | FAIL (needs at most 2 of 10 pairs out of order and tau of at least 0.6) |

The B13 smoke row is only in `bench/b13/20261128T025355Z/row-smoke-latency-1-2s.tsv` and is not in `results.tsv`:
FAIL. Clone, doctor and probe all exit 0, but init from the README alone fails, because `tools/holdout.py regen` is not
in the README. With that step added, the chain ran in 2.73 operator minutes at 1-2 s latency.

## Not done

- **B14 was never completed with the calibration fixes (n1).** No B14 row exists after the night's merges.
- B13 at B10 latency: the run at 02:57 has no row (the log sits uncommitted in worktree `nb2-B13`). B10 has no
  wall-clock row either.
- B02 FAIL is not addressed.
- Worktree `nb2-B08` was removed (it had no changes). Worktrees `nrev` (gate/loop/scheduler, +268/-69) and `nchg`
  (ledger render, contracts, proposer, dashboard, +77/-22) were kept. Their branches have no commits, but each holds
  uncommitted work that removing them would destroy. Worktree `n2` holds an uncommitted `tools/check.py` change (slow
  workers get their own process group on Windows, so a console Ctrl+C no longer kills them). It is not merged.
