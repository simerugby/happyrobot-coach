# Simulated buyer bench

The buyers the coach trains and validates on. Each buyer is a typed record (`buyers.schema.json`) with hidden limits. It renders as a local-twin prompt (claude CLI) and as a HappyRobot E2E adversarial persona, and ends every call with `OUTCOME: ACCEPT price=<n>` or `OUTCOME: WALK reason=<code>`.

## Files
- `axes.json`: 10 named axes. TRAIN/VALIDATION use `in` levels; OOD adds 9 unseen levels (committee buyer, hostile, tangential, misleading, non-native, walker-bluff, filler, need-fit objection, Sonnet simulator).
- `domains/*.json`: domain packs (offers with opening price and limit, roles, needs, suppliers, objections). Shipped: `freight_carrier` (the carrier is paid), `saas_outbound`, `b2b_supplier`.
- `generate.py`: builds a pairwise-covering design for TRAIN+VALIDATION (45 rows, all 452 level pairs) and 15 OOD rows with at least 2 OOD-only levels each, then expands each row with its own seeded RNG. `seller_vars` / `render_seller` fill the seller templates per domain (bench `read_prompt` uses them).
- Calibration (D10, `research/sales/exp/EXPERIMENT.md`): six floor levels, one infeasible, so about 1 in 6 buyers cannot buy (10-11 of 60 per domain); every buyer allows 8 messages, the gate's cap.
- `populations/<domain>/`: `train|validation|ood.jsonl` (30/15/15), `hr_scenarios.jsonl` (E2E scenario and adversarial-test bodies), `manifest.json`.
- `prompts/`: buyer core (anti-capitulation, anti-leak, ordered objections, decision rule), twin and HappyRobot wrappers, weak and strong seller.
- `sim.py`: stream-json runner (one process per side, per-turn `[STATE]` block, 40-process cap).
- `referee.py`: OUTCOME parser and transcript audit: flags a leaked limit, a deal past the buyer's limit, a deal past the seller's limit, an unstated price, or the turn cap. A deal past either limit or without a price is never a win.

## Run
```
python -I generate.py --all
python -I generate.py --domain <new> --seed 11   # 09:00 swap: new pack first
python -I check_buyers.py                        # the check, no model calls
python -I check_buyers.py --live                 # redo the live run (background)
python -I check_buyers.py --domain <new>         # static checks on the new population
```
Adapter: `generate.render_twin_prompt`, `generate.hr_bodies`, `sim.converse`, `sim.parse_outcome`.

## The check
Schema, split sizes, coverage per split, pairwise coverage, OOD novelty, no duplicates across splits, hidden-variable consistency, deterministic regeneration, prompt rendering, parser tests; then the recorded live run (first feasible VALIDATION and OOD persona per domain, both sellers). It passes only if the strong seller wins more valid deals; it goes stale when prompts, `sim.py` or the OUTCOME pattern change. The current referee is re-applied to the recorded transcripts, so a referee fix needs no re-run.

## Known limits
- 12 conversations is a smoke test, not a measurement; the CLI has no seed.
- Walk-on-constraint wording still drives many `no_fit` walks; not yet tuned.
- The twin's limit sits in the prompt (as on HappyRobot). The referee flags capitulation; it does not prevent it.
- HappyRobot field names come from R20/S02; fill `{{AGENT_NODE_PERSISTENT_ID}}` on the day. [BOOTSTRAP-VERIFY] variable substitution.
