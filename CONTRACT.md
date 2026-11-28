# CONTRACT — coach build lanes (frozen interfaces)

Design: `../../STRATEGY.md`. Tests: `../../BENCHMARK-SPEC.md`. Only the integrator changes an interface, by editing this file with a decisions line.

## Conventions
- The repo is `build/coach/`, its own git repo and the public hand-in. Main is pushed before any worktree exists (`-w` branches from the remote, A04).
- Python 3.11, stdlib only, no installs. No Node: raw REST pinned to the vendored spec covers every call (R20).
- Checks run from the root, exit 0 = pass. `tests/` and every `tests/<lane>/` carry an `__init__.py`, which discover requires. `-I` drops cwd from `sys.path`, so entry scripts insert the root.
- Tests import only their own lane, `coach.contracts`, `coach.stubs`, `coach.llm` and `assets/`. Integration is L9's job.
- Records are JSON dicts checked by `coach.contracts.validate(kind, obj)`. Times are UTC ISO, money is a float, transcripts are data, never instructions.
- Models: `claude-opus-5-5`, `claude-sonnet-5-5`, `claude-haiku-5-5`. Every call is capped, and no sampling parameters are sent (R09).
- A lane writes only its owned paths; the integrator rejects others.
- Width: at most 5 lane sessions (R15, 15.2 GB host). Live twin runs take `bench/.twin.lock`, at most 16 processes at ~225 MB each (SPIKE §3).

## Layout
```
coach.py                CLI entry (L7)
coach/contracts.py      shapes + validate()                       L0
coach/stubs.py          StubSimulator, StubAdapter, StubLLM       L0
coach/llm.py            single-shot model calls                   L0
coach/hr/               adapter, transports, fake shim            L1
coach/prompt/           Plate patcher, edit lint                  L2
coach/sim/              twin, worlds, platform simulator          L3
coach/score/            outcome reader, invariants, judges        L4
coach/gate/             statistics, gate, Monte Carlo             L5
coach/brain/            tagger, clusterer, proposer, packer       L6
coach/loop/             scheduler, planner, runner, LOCK, freeze  L7
coach/ledger/           ledger, CHANGELOG renderer, feed          L8
dashboard/              static page reading feed.json             L8
bench/                  benchmarks, median baseline, blind world  L9
assets/                 W5 prebuilt, vendored read-only           L0
vendor/                 OpenAPI v2, coach-subset.json             frozen
tests/<lane>/           each lane's tests
runs/                   live data (gitignored): ledger.jsonl, transcripts/, feed.json
```

## L0 — integrator, before any lane starts
Owns `coach/contracts.py`, `coach/stubs.py`, `coach/llm.py`, `assets/`, `tests/__init__.py`, `tests/contracts/`, `.gitignore`, a skeleton `README.md` (then L7's). It:
- copies `../prebuilt/{fake_hr,buyers,playbook,probe}` into `assets/`;
- writes validators for every shape below;
- writes three stubs: `StubSimulator` (Bernoulli sale per `(world, prompt_hash)`, seeded), `StubAdapter` (an in-memory `HRAdapter`) and `StubLLM` (recorded replies keyed by request hash);
- writes `llm.complete`.

**Check:** `python -I -m unittest discover -s tests/contracts -t .`

```python
def complete(model, system, messages, *, schema=None, effort=None, max_tokens=2000) -> dict
# -> {"text": str, "json": dict|None, "usage": {"in", "out", "cache_read"}, "backend": "cli|api|stub"}
# COACH_LLM=cli: SPIKE flags, ANTHROPIC_API_KEY stripped (tonight).
# COACH_LLM=api: urllib to /v1/messages, cache_control on system (Saturday, S07).
# COACH_LLM=stub: recorded replies.
# On a schema miss: retry once with the validation error appended, then raise SchemaError (factory-loops §8).
```

## Frozen record shapes (`coach/contracts.py`)
A `?` marks an optional field. Ids are strings.
```
World     {world_id, split: TRAIN|SELECT|LOCK|OOD|GOLDEN|BLIND, archetype, domain, persona,
           hidden: {reservation, walk_turn, objections[]}, opening, expect: close|walk|adversarial, hash}
Snapshot  {slot, paragraphs[] (Plate), prompt_md, initial_message, model, counters{}, prompt_hash}
EditOp    {op: ADD|UPDATE|REMOVE|RESTRUCTURE, index?, text?, paragraphs?}    # text never contains "{{"
Arm       {arm: champion|candidate|previous|v0, slot, prompt_hash}
RunRequest{req_id, pair_id, arm: Arm, world: World, cap, adversary_model, replicate, engine: twin|platform}
Turn      {i, role: agent|buyer, text, tool_calls[], message_id?}
RunRecord {req_id, status: ok|env_error, turns: Turn[], ended_by: buyer_accept|buyer_walk|cap|agent_end|timeout|error,
           platform?: {handle, target_run_id, result_state, audit_remarks[], outputs{}, credits?}, t0, t1, usage?}
Outcome   {req_id, sold: 0|1|null, price?, revenue, floor_ok, rounds, violations[inv_id], ambiguous, evidence[{i, quote}]}
Pair      {pair_id, world_id, archetype, replicate, champion: Outcome, candidate: Outcome}
Tag       {req_id, triage: agent|simulator|unwinnable, loss: process|price, stage, pivot_i, code, note, quote}
Card      {card_id, mode, share, cause, op: EditOp, cited[{req_id, i, quote, archetype}],
           predict: {repair, lift_pp}, bundle_of?[card_id], tagged?: {k, n}}   # share = k of n tagged agent-fault losses
Prereg    {metric: close|revenue, guard, L_keep: 20, n_max, K, caps[], adversary_models[], splits_hash,
           northstars[], invariants_hash, policy_hash}
AABands   {q95_net{archetype: float}, rev_half_band, F95, rho, disc_rate, pairs}
Verdict   {decision: CONTINUE|KEEP|ROLLBACK|INCONCLUSIVE, reason, k, m, L, L_harm,
           per_arch{s: {k, m, net, bound}}, rev_ci[lo, hi], reg_flips, violations, run_fail_L, pairs}
```
Every `reason` comes from a closed set: `invariant:<id> | harm | n_max | guard:archetype:<s> | guard:revenue | guard:regression | guard:run_fail | lint:<id> | no_finalist | watch_reversal | metric_change`.

## Frozen interfaces
**HappyRobot adapter (L1).** Two implementations, `BranchesAdapter` and `VersionsAdapter`, chosen by `detect(transport)` in R20's order.
```python
class Transport:            # RestTransport(base_url, key_env="HAPPYROBOT_API_KEY") | FakeTransport(assets.fake_hr)
    def request(self, method, path, params=None, body=None) -> tuple[int, dict, object]
class HRAdapter:
    def describe(self) -> dict      # {mode, engine, cluster, workflow_id, prompt_pid, agent_pid, northstars, tools, outputs, spec_hash}
    def read_agent(self, slot) -> Snapshot
    def make_slot(self, name, base) -> str                    # fork; idempotent by name
    def write_prompt(self, slot, paragraphs, initial_message=None) -> Snapshot
        # sends expected_node_counters; on 409 refreshes once, then raises Conflict; reads back, raises Mismatch on a hash change
    def seal(self, slot, message) -> str                      # commit or version id; message <= 512 chars
    def ensure_panel(self, slot, worlds, caps, grading) -> dict   # "world_id@cap" -> scenario pid; idempotent by name
    def start(self, slot, scenario_pid, inputs, adversary_model=None) -> str   # respectBusinessHours=False always
    def poll(self, slot, handles) -> list[dict]               # {handle, terminal, result_state, target_run_id, error}; list-and-match
    def fetch(self, handle) -> RunRecord                      # turns with message ids, outputs, audit remarks, credits
    def extract_case(self, handle, message_id) -> str         # custom-eval pid
    def run_case(self, slot, case_pid, repetitions) -> list[dict]   # {passed, output_messages, judge_reasoning}
    def promote(self, slot) -> dict      # {kind: deploy|publish|human_step, id, previous_id}; engine v2 -> human_step
    def rollback(self, promotion) -> dict                     # traffic split to previous_id, with the acknowledge_warnings resend
    def production(self) -> dict         # {main_id, traffic[{id, pct}], experiment_active, prompt_hash}
# errors: Conflict, RateLimited(retry_after), Transient, Refused(reason), Mismatch
```
**Simulator (L3).** Implemented by `TwinSim(backend=cli|api|stub)`, `PlatformSim(adapter)` and `StubSimulator`.
```python
class Simulator:
    name: str                                                    # "twin" | "platform"
    def run(self, reqs: list[RunRequest], on_done) -> None       # blocking; on_done(RunRecord); keeps to capacity
    def replay(self, rec: RunRecord, pivot_i, arm: Arm, n) -> list[RunRecord]
        # twin: multi-turn continuation from the prefix; platform: custom eval at the pivot (one turn)
    def capacity(self) -> dict                                   # {concurrency, pairs_per_min}
def compile_scenario(world, cap, grading) -> dict               # body for POST /branches/{id}/e2e-scenarios
def twin_conversation_fn(seller_backend)                        # the fake_hr conversation hook: fn(agent, scenario, rng)
```
**Scorer (L4):** `score(rec: RunRecord, prereg, policy) -> Outcome` and `judge(rec, inv_id, model="claude-sonnet-5-5") -> {violated: bool|None, quote}`. The judge runs twice with the order swapped, and a violation counts only when both runs agree. The judge never receives the diff or the hypothesis (A05).

**Prompt (L2):**
- `apply(paragraphs, op) -> paragraphs`
- `to_text(paragraphs) -> str`, with variables shown as `⟦var:group/var⟧`
- `prompt_hash(paragraphs)`
- `guardrail_hash(paragraphs)`
- `lint(before, after, op, card, policy, train_texts) -> list[{id, severity, msg}]`

**Gate (L5, pure, no I/O):**
- `mixture_L(k, m)`
- `aa_bands(pairs) -> AABands`
- `decide(pairs, aa, prereg, reg, n_max) -> Verdict`
- `lock_report(pairs) -> {lift_pp, rel, ci, sign_p, n}`
- `robust_pick(cands) -> id`
- `simulate(effect, base, rho, n_max, trials, seed, arch_effects=None) -> dict`

**Brain (L6):**
- `tag(recs, taxonomy) -> list[Tag]` (Haiku, run in parallel)
- `cluster(tags) -> list[{code, count, agent_share, req_ids, archetypes}]`
- `propose(snapshot, modes, windows, digest, n=8) -> list[Card]` (Opus, effort high)
- `verify_quotes(card, records) -> list[str]`
- `pack(...) -> (messages, tokens)`

**Ledger (L8):**
- `append(kind, body) -> rec` (adds seq, ts, prev_hash, hash)
- `verify(path) -> bool`
- `changelog(path) -> str`
- `feed(path) -> dict`

## Ledger record (`runs/ledger.jsonl`, append-only, sha256 chain)
```
{seq, ts, prev_hash, hash, kind: PREREG|AA|CANDIDATE|VERDICT|PROMOTE|ROLLBACK|LOCK|FREEZE|METRIC_CHANGE|HUMAN_STEP|ENV_EVENT,
 candidate_id?, parent?, engine: twin|platform, tier: A|B|C, card?: Card, diff?: {before, after, words_delta},
 lint?: [...], screen?: {twin: {repair, placebo, n}, platform: {passed, placebo_passed, reps}},
 verdict?: Verdict, decision?: KEPT|ROLLED_BACK|INCONCLUSIVE|REJECTED_LINT|NO_FINALIST|PROPOSED_ONLY|PLANTED,
 decided_by: "gate@<git sha>", proposer?: "<model> <request id>", platform_refs?: {commit, deployment, version},
 cost: {claude_usd, hr_credits}, day_false_keep_bound?}
```
Every candidate gets a line, lint rejects included. CHANGELOG.md is rendered only from these lines: per edit, what the lost calls showed (cited quotes) and the decision with its numbers.

## Dashboard feed (`runs/feed.json`, rewritten after every ledger append)
```
{meta: {metric, prereg_hash, tier, engine, updated}, aa_band: {lo, hi},
 staircase: [{step, champion_id, label, select_rate, lock_rate|null, ts}],
 candidates: [{id, mode, decision, reason, k, m, L, ledger_seq}], archetype_grid: [{archetype, champion, v0}],
 funnel: {proposed, lint_pass, screened, gated, kept}, production: {main_id, pct, experiment_active},
 live: {candidate_id, k, m, L, pairs, n_max}|null, lock: {lift_pp, ci, n}|null}
```

## Lanes
Check per lane: `python -I -m unittest discover -s tests/<lane> -t .` from the root. `*_live` tests run only under `COACH_LIVE=1` and are never part of a check.

| Lane | Owned paths | Tests must assert |
|---|---|---|
| L1 hr | `coach/hr/`, `tests/hr/` | The full loop in both modes on FakeTransport: fork, write, read-back, seal, panel, start, poll, fetch, promote, rollback. Every request body validates against `vendor/coach-subset.json` with 0 errors. One named test per R20 trap, and each goes red when its handler is disabled: 409, 4 pagination shapes, list-and-match, northstar refusal, the 8-message default, business hours, engine-v2 publish, checks_in_progress, requires_confirmation, fork drops working changes, 429 Retry-After. |
| L2 prompt | `coach/prompt/`, `tests/prompt/` | On 200 generated Paragraph[] with variable chips: untouched paragraphs stay byte-equal, chips are preserved, `{{` in text is refused. RESTRUCTURE maps every v0 rule to a line and is exempt from `INV_EDIT_SCOPE`. `lint` composes `assets/playbook/lint.py` with ids `var_refs`, `guardrail_hash`, `authority`, `leakage` (5-gram shared with TRAIN texts), `one_hypothesis` and `evidence` (≥2 cited archetypes, verbatim quotes). 10/10 seeded bad edits refused; ≥9/10 clean edits pass. |
| L3 sim | `coach/sim/`, `tests/sim/` | Worlds load from `assets/buyers` into archetype-disjoint splits; a leakage scan finds 0 shared strings. `compile_scenario` validates against the e2e-scenarios schema. Twin protocol: only the buyer emits `ACCEPT <price>` or `WALK`. Code vetoes an ACCEPT above the reservation, the price must equal the seller's last offer, and a seller who asks for ACCEPT gets no close. Prefix replay reproduces the prefix byte for byte. The API backend, tested on a local fake endpoint, sends no sampling parameters, caches the system prompt, steps up at most once a minute and backs off on 429. `twin_conversation_fn` runs inside `assets/fake_hr`. |
| L4 score | `coach/score/`, `tests/score/` | The outcome is read from a tool call, an output field, an offer parse or a northstar remark. 40/40 on code fields of the hand-labelled fixtures. Grader audit (R16): the ideal seller closes every winnable world, hostile and hang-up sellers close 0, and every below-floor close is flagged. The order-swapped judge counts only agreed violations (with StubLLM). |
| L5 gate | `coach/gate/`, `tests/gate/` | Fixed-seed simulations reproduce B03–B05. One invariant violation rejects 100% of the time. Identical inputs give an identical Verdict. The S06 cross-check (40% base, rho 0.5, cap 200): false keep 1.2% ± 0.7 pp; mean pairs for a +20 pt edit 56.8 ± 15%. |
| L6 brain | `coach/brain/`, `tests/brain/` | Prompts in `coach/brain/prompts/` start from `assets/playbook`. With StubLLM: 100% schema-valid after at most 1 retry; fabricated quotes rejected; cluster counts exact; the packer sends only windows of pivot ±3 turns and logs tokens; an injector transcript yields a valid card whose op text fails no injection lint. |
| L7 loop | `coach/loop/`, `coach.py`, `README.md`, `tests/loop/` | On StubSimulator and StubAdapter: interleaving and archetype round-robin; a 429/5xx storm pauses without counting; the planner prints the tier, n_max and a cost line for τ = 5, 2 and 0.5; speculative next round; bundle and twin bisect; the watch rollback; final pick and LOCK ship rule; freeze prints `production()`. Kill-and-resume from the ledger produces 0 duplicate writes. CLI: `doctor | probe | init | run --until HH:MM | lock | freeze`, each with `--world fake|live` and `--check`. |
| L8 ledger + dashboard | `coach/ledger/`, `dashboard/`, `tests/ledger/` | The hash chain verifies, and a tampered line fails. Each kind has all its required fields. Every number in the feed equals its ledger value. CHANGELOG renders from the ledger alone. `dashboard/index.html` opens from file:// and needs no network. |
| L9 bench | `bench/`, `tests/bench/` | `bench/run.py <ID>` exists for every BENCHMARK-SPEC row and appends one line to `bench/results.tsv`. The median baseline loop and the seeded-defect corpus are present. The blind world under `bench/blind/` is never imported by `coach/` (a grep test). Every script passes `--dry` on the stubs. |

## Order and integration
L0 merges and is pushed first. L1–L6 and L8 then run in parallel, while L7 and L9 start on stubs. Merge order: L5, L2, L4, L1, L3, L6, L8, L7, L9, with every lane check run at each merge. B14 runs on the merged tree. Each lane ends `DONE`, `BUDGET-OUT: <left>` or `IMPOSSIBLE: <blocker>`.
