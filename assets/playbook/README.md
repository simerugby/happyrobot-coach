# Coach playbook

The domain knowledge the coach consults when it diagnoses a lost call and proposes an edit to the sales agent. Stdlib-only and self-contained; an adapter wires it into the loop.

## Files
| File | Contents |
|---|---|
| `failure_taxonomy.json` | 32 failure codes by stage: definition, transcript signal, typical turn, agent-fault vs unwinnable test, source |
| `fixes.json` | 39 candidate edits (1-3 per code): procedure, example line, effect, regression risk, guardrails, evidence, source |
| `invariants.json` | 15 rules no edit may break, each with a deterministic check (`lint.py`) and/or an LLM-judge question |
| `diagnose_prompt.md` | Diagnosis system prompt, 2 worked examples, output schema |
| `propose_prompt.md` | Proposal system prompt, 2 worked examples, output schema |
| `playbook.py` | Load, render inputs, parse and validate outputs, `apply_diff`, `call_claude` |
| `lint.py` | `lint_edit` (before any test call) and `lint_transcript` (after each) |
| `policy.example.json` | Example floor, ladder, required lines, fact sheet; replace on the day |
| `fixtures/transcripts.json` | 3 hand-written lost calls with expected codes |

## Use
1. Diagnose: `P.call_claude(P.diagnose_system(pb), P.render_call(call, policy))`, then `P.parse_json`, `P.validate_diagnosis` (schema, known codes, verbatim quotes).
2. Cluster agent-fault diagnoses by `primary_code`.
3. Propose: `P.call_claude(P.propose_system(pb), P.render_proposal_input(clusters, prompt, ledger, pb))`, then `P.validate_proposal`, `P.apply_diff`.
4. `lint.lint_edit(old, new, policy, invariants_touched)`: any `block` violation rejects the candidate.
5. Code decides keep or roll back on paired test results; these prompts never do.

## Check
```
cd build/prebuilt/playbook && python -I check_playbook.py
```
Static checks (JSON, coverage, guardrails, schemas, examples obey their own rules), seeded lint tests (bad edits and transcripts caught, clean ones pass), and a live diagnosis of the 3 fixtures via `claude -p --model claude-haiku-5-5` on subscription auth, API-key variables stripped, at most 6 calls. `--offline` skips the live run; `--propose` adds one proposal call.

## Known limits
- Codes and fixes are hypotheses from research (Gong vendor data, Huthwaite, practitioner advice), not measured on these buyers.
- The diagnosed losing turn is a guess (step attribution is about 14% accurate); verify by prefix replay.
- `lint.py` sees digit prices (with a currency or a unit such as "a month") and English phrases only; spoken numbers and paraphrases need the judge questions.
- The edit number check compares number values: any digit number not in the old prompt or fact sheet blocks, so new figures enter through the fact sheet.
- Section names come from HappyRobot docs read via a mirror; confirm on the platform.
