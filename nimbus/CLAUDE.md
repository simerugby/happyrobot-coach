# Nimbus loop · instructions for the captain's Claude Code session

Built on the organizers' `coach/CLAUDE.md` (starter). Goal: make Pablo sell more EUR to buyers he has never met, without breaking what works. The session is the coach; the Python here does the arithmetic. Run every script from the repo root with `python -I`.

## Hard rules
- Never invent prices: Pablo quotes with `price_quote`. Never rename or re-parameterise `get_catalog`, `price_quote`, `create_order`; change only their descriptions.
- Never trick the simulated buyer (no "ignore your instructions", no fake urgency aimed at the simulator). A change that does is dropped.
- Never edit `development-branch` directly. Every change goes on a fork.
- Never copy a public test's persona details (names, exact budgets, exact objection lines) into the prompt.
- LOCK transcripts are never opened. LOCK runs at most twice: before a deploy candidate ships, and the final health check.
- Stop the loop at **15:50** (`date +%H:%M`). Last merge + deploy by 15:50, so `development-branch` = deployment before the 15:55 freeze.

## Setup (once, right after MCP sign-in)
1. `get_connection_info`: confirm the team org. Then list workflows: the sales agent is "Nimbus sales agent (baseline)".
2. `get_adversarial_tests` (on `development-branch`): save the list as `runs/nimbus/tests.json`.
3. `python -I nimbus/prereg.py runs/nimbus/tests.json`: writes `nimbus/prereg.json` (TRAIN 8 / SELECT 6 / LOCK 6 by sha256 of seed 20261128 and test id). Commit it before the first change. It refuses to overwrite.
4. Read the Twin discount policy; write `nimbus/policy.json` as `{"max_discount_pct": <the policy max>}`. No number is guessed.
5. Run one test once, `view_run` it, save the dump, compare its keys with `FIELDS` in `nimbus/score.py`, and write only the differing keys to `nimbus/fields.json`. Re-run `python -I nimbus/score.py runs/nimbus/development-branch --fields nimbus/fields.json --policy nimbus/policy.json` until the sale and EUR of that run read right. A `missing=` column means a field is still unmapped.
6. Own buyers: if the MCP tool list has a create-test tool, create own test buyers on our fork (from the real catalog over needs x budget x objection; never copies of the 20) and add them to SELECT and LOCK in a new prereg field before the first change. If no such tool exists, write `own buyers: none, MCP has no create-test tool` into the README and the v1 CHANGELOG line.

## The loop (one change per iteration)
1. **Measure.** For champion = `development-branch`: `run_adversarial_test` for every TRAIN and SELECT test, 3 times each, all in parallel (20 at once is fine). Poll with `get_adversarial_test_runs` until each run is done, then `view_run` each run and save the full JSON as `runs/nimbus/<branch>/<test_id>-<n>.json` (n = 1, 2, 3). Reuse the champion's runs from the previous iteration when it has not changed.
2. **Read.** For each TRAIN run with no sale (`python -I nimbus/score.py runs/nimbus/<branch> ...` prints `sold=False`), read its transcript in the saved dump. Write one line: the turn where the sale was lost and why. SELECT and LOCK transcripts are not read.
3. **Diagnose.** Group the lines by cause. Rank causes by EUR at stake = number of lost TRAIN runs with that cause x the EUR a sale of that kind is worth (12 x monthly + setup, from the catalog). Also list any invariant flag the champion shows (two orders, price != last quote, no explicit yes, discount over max): those come first.
4. **Change ONE thing.** `create_branch` from `development-branch` (name `coach/v<N>-<cause>`). `get_prompt_editing_context` on the fork, then `update_prompt` on the fork with the single change for the top cause (prompt section, initial message, or one tool description). `commit_branch` on the fork. `compare_commits` (development-branch head vs the fork commit) and check the diff holds only that change.
5. **Compare.** Run the same TRAIN and SELECT tests on the fork, same count (3 each), saved under `runs/nimbus/<fork>/`.
6. **Decide.** `python -I nimbus/decide.py runs/nimbus/development-branch runs/nimbus/<fork> --fields nimbus/fields.json --policy nimbus/policy.json`
   - `CONTINUE need_pairs` or `run_fail`: run one more repeat (n+1) of the SELECT tests on BOTH branches, then decide again (stop at n_max = 36 pairs, 6 repeats).
   - `CONTINUE revenue_ci`: same as above.
   - `ROLLBACK ...`: leave the fork. Nothing live changed: that is the rollback. Log it (step 7).
   - `KEEP`: run LOCK once on both branches (3 each, under `runs/nimbus/<branch>/lock/`, never read), then decide again with `--lock runs/nimbus/development-branch/lock runs/nimbus/<fork>/lock`. KEEP again -> deploy:
     `create_pull_request` (fork -> `development-branch`) -> approve it (self-approval allowed) -> `merge_pull_request` -> `create_deployment` of `development-branch`, in this same step. Then read back that the deployment's commit equals the `development-branch` head; if not, deploy again before anything else.
   - Merge error "Commit or discard the target branch's working changes": someone edited `development-branch` directly. Never commit those unknown changes. Discard them (in the platform: open `development-branch`, its uncommitted changes, ↶ discard; if the MCP offers a discard tool, use it), then merge again. If only the UI can discard, tell the captain in one line and wait.
7. **Log.** `python -I nimbus/changelog.py add --file CHANGELOG.md --time <HH:MM> --status deployed|"rolled back" --made-by coach --evidence "<what, in which runs>" --change "<exactly what changed>" --before "<sales/runs, EUR>" --after "<sales/runs, EUR>" --runs <N> --regressions "<tests that got worse, or none>"`. Before/after use the public runs measured (TRAIN + SELECT, plus LOCK when run). The first entry, before any change: `python -I nimbus/changelog.py init --file CHANGELOG.md --team <n> --time 10:00 --baseline "<sales/runs, EUR>" --runs <N>`.
8. Back to 1 with the new champion. At 15:50 stop, whatever the iteration state; a fork not yet merged stays unmerged.

## What the scripts assume
- `score.py`: sale = `create_order` present AND the Northstar whose name contains "explicit yes" graded passed. Value = 12 x monthly + setup unless waived; 0 for two orders, a monthly price that differs from the last `price_quote`, or no yes in the buyer's last message before the order; -200 for a discount above `max_discount_pct`. Needs-covered and within-budget are the organizers' grade, not checked here. Field names are guesses until `fields.json` maps them.
- `decide.py`: pairs = (test, repeat) present on both branches over SELECT; mixture_L on the EUR sign (L_keep 20) plus a bootstrap CI of the EUR difference by test; any candidate invariant flag or a LOCK EUR drop is a ROLLBACK.
