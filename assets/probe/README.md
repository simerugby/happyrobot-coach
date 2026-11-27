# probe: the first script run with the HappyRobot key

`probe.py` turns the platform unknowns (R20 "Gaps", W1-CRITIC section 3) into recorded facts in minutes. It needs only the Python standard library and makes no model calls. It writes `probe_report.json` for the coach adapter and `PROBE.md`, a one-page table for people.

## Run

```bash
export HAPPYROBOT_API_KEY=sk_...                 # read from here only; never printed or written
python -I probe.py                               # read-only, zero POST/PUT
python -I probe.py --write-probe                 # fork, write prompt back unchanged, read back, compare
python -I probe.py --write-probe --e2e-probe 3   # one scenario x3 at once: latency, credits, A/A
python -I probe.py --write-probe --publish-probe # versions mode: publish unchanged fork to development
```

Options: `--workflow`, `--cluster us|eu`, `--scenario`, `--rate-n`, `--e2e-timeout`, `--poll-s`, `--out`.

It records:
- the cluster and the key's description
- rate limits from 20 rapid calls
- the chosen workflow, its engine version and the workspace mode, with evidence
- the agent node: raw Plate prompt, variables, model and tools
- sale-event candidates
- runs and one transcript. If the runs list fails, the transcript comes from an E2E `target_run_id` instead.
- northstars, scenarios, suites, 7-day usage, deploy-access, and observed status values

## Safety

Every mutating step is off by default. Writes go only to a fresh fork. `assert_writable` refuses a published or live version, the base branch, and deployment-target branches. Publishing targets `development` only, and the previous dev version is restored afterwards. Forks stay behind (the spec has no delete route), and their ids are recorded. `--e2e-probe` costs credits and is capped at 10.

## Check

```bash
cd build/prebuilt/probe && python -I probe.py --self-test   # exit 0 = pass
```

It runs against a localhost stub of the spec's response shapes, in three cases:
- **A:** EU, branches, engine 3, a 429 burst, all probes.
- **B:** US, versions, engine 2, a runs 404 "Workflow not found upstream", the engine-v2 publish refusal.
- **C:** a default run with zero mutations.

It also tests the guards and checks that the key appears in no output.

## Known limits

- The stub follows the vendored spec, not the live platform.
- Workflow and agent-node choice is heuristic. Confirm it with `--workflow`.
- Usage totals may lag. Per-run credits come from `/billing/usage/runs/{id}`.
- On branches, an existing scenario runs on the base branch's working commit. It changes nothing but costs credits.
