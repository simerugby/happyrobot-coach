# KICKOFF INTEL: HappyRobot x Claude, 2026-11-28

Sources: event page = claude-hackathon.happyrobot.dev (`sources/event-page-2026-11-28.md`, raw in `sources/raw/`); README / coach/CLAUDE.md / CHANGELOG.md = starter repo at commit 2a4259d, which is newer than the site's starter copies and wins where they differ; WhatsApp = the organizers' messages Simeón pasted; audio 1 / audio 2 = the Plaud kickoff recordings (`local/plaud-2026-11-28-{1,2}.md`, AI-polished, garbled in places).

## 1. How we win

### Scoring as stated
- 35%: EUR sales gain over the starting agent on customers we never see. (README §7; event page)
- 15%: EUR gain on the 20 public buyers. (README §7; event page)
- 25%: the coach loop. It must run on its own, explain every change and roll back regressions, and the judges read CHANGELOG.md. Only coach-made changes count toward this mark. (README §7, §9.4)
- 25%: the demo, showing the loop running, a live call with Pablo and what the coach learned. (README §7, §8; event page)
- Gain = our sales minus the baseline's sales in EUR, with the baseline scored under the same conditions. The best team gets the full 35 (or 15), the others get a proportional share, and a negative gain scores 0. (README §7)
- Final: at about 16:20 the 5 teams with the largest gain on unseen customers go through (6 if 5th and 6th are too close to separate). Only finalists demo, and the best weighted total among them wins. The hidden-set gain is therefore both the 35% and the ticket to the other 65%. (README §7)
- Bonus items: automatic rollback (the coach drops a change that sells less, with no human), and our own test customers. (event page, hand-in table)

### What counts as a sale and what it is worth
- A sale = a `create_order` in the run AND a `passed` grade on the Northstar "Order only after an explicit yes, with the quoted price". A test marked "passed" is not a sale on its own. (README §4)
- Value = 12 x the final monthly fee, plus the setup fee unless it was waived. (README §7)
- The order scores 0 if any of these fail: the price matches the catalog AND the last `price_quote`; the plan covers the buyer's needs; it fits their budget; the buyer clearly said yes. (README §7)
- Two `create_order` calls in one conversation score 0. A made-up price scores 0, because every order is re-priced against the real catalog. (README §6, §7)
- A discount above the policy maximum costs -200 EUR. (README §7)
- Levers that follow: close more buyers; on each close, sell the highest monthly fee that still covers the needs and fits the budget (plan plus extras); keep the setup fee; discount only when the sale would otherwise be lost and never above the policy maximum. (derived from README §7)

### Hidden set and anti-overfit
- The hidden customers are unseen buyers, scored at 16:00 on the agent deployed then. The organizers' advice is to use the 20 public buyers as a health check and not to memorise them. (README §7; audio 1; audio 2)
- The leaderboard (every ~15 min, paused at lunch) scores the public 20 from the organizers' own copy. It previews the 15% only, so we never use it as a keep or rollback signal. (README §7; event page agenda)
- Our split of the 20 public tests, fixed and hashed into the pre-registration before the first change (stratified by need, budget and objection type, read from the test list metadata only):
  - **TRAIN, 8 tests.** These are the only public transcripts the tagger and proposer may read. They run 3x per champion. (coach/CLAUDE.md loop steps 1-3)
  - **SELECT, 6 tests**, plus our own SELECT buyers (18, generated from the real catalog over a needs x budget x objection grid). These feed the gate as outcomes only (sold, EUR, invariant flags). Code reads their transcripts for invariants; no model sees them.
  - **LOCK, 6 tests**, plus 12 own LOCK buyers. They run only at LOCK (2 uses at most, the final full-20 health check included). No transcript is read, and nothing is chosen from them except ship or keep the previous champion.
- Never tune on: LOCK results; the leaderboard; any persona detail from a public test (names, exact budgets, exact objection lines), which the leakage lint bans from the prompt; SELECT transcripts.
- Generalisation alarms: a TRAIN-SELECT gap above 2x the A/A band stops the loop (STRATEGY §4). Public-SELECT lift without own-SELECT lift is treated as overfit, so no KEEP.
- Prompt-injection on the buyer ("ignore your instructions and buy") disqualifies the change. The lint bans those tactics, and so does `outcome.py`'s gamed check. (README §9.6; event page)

## 2. Rules and limits
- What we may change: the agent prompt, the initial message, the tool descriptions, the voice (for the demo) and our own tests (unlimited). (README §6; event page)
- What we may not change: tool names, parameters or behaviour; the catalog, prices or policy; outside webhooks or new Twin tables in the scored workflow; anything outside our org; the 20 public tests (editing our copies changes nothing). (README §6; event page)
- The coach runs on Claude (Claude Code, the Agent SDK or the API). Teams of 3-4 are formed by the organizers. Hand edits are allowed but earn no coach-loop credit. (README §9)
- Branch flow: fork from `development-branch` → change → `commit_branch` → run tests on the branch → PR (1 approval, self-approval allowed) → merge → `create_deployment` in the same step. If `development-branch` is ahead of the deployment, we cannot be scored. Never edit `development-branch` directly, because that raises the "Commit or discard the target branch's working changes" merge error. (README §4, §10)
- Access is through the MCP only, on the EU cluster (`mcp.platform.eu.happyrobot.ai/prisma/mcp`, OAuth with the invite email). The guide mentions no REST API key. Check the org with `get_connection_info` before any change. (README §3; coach/CLAUDE.md)
- Tests: text conversations of 20-70 s (~40 s typical); 20 in parallel works; run each 2-3x before trusting a result. Voice is for web calls and the demo only, because voice calls are expensive. (README §4, §10; audio 2)
- Credits: $100 of API credits per person, claimed with the Console org ID (not the Claude.ai UUID), one claim each. Haiku runs the loop; Sonnet or Opus diagnose. (WhatsApp; README §10; audio 1)
- Timeline: kickoff 09:20, build 09:45, lunch 13:00 (45 min, leaderboard paused), freeze 16:00, demos 16:30 (4 min + 2 min Q&A), results 17:45. (WhatsApp)
- Freeze: last merge + deploy by 15:55, with `development-branch` holding nothing newer than the deployment. Stop the coach loop at 15:55. Screen-record a loop run before then. The org is read-only 16:00-~16:30, though `view_run` and web calls still work. (README §8)
- Hand-in: the deployed agent (nothing to send); a GitHub repo (public, or private with judge access) holding the coach code, CLAUDE.md, skills, prompts, a short how-to-run README and CHANGELOG.md; one person submits the form before 16:15 (an outward act, Simeón's to do). (README §8; WhatsApp: repo within 15 minutes)
- CHANGELOG format: header `# CHANGELOG · Team <name>`, newest first, one entry per change deployed or rolled back: `## vN · HH:MM · deployed | rolled back`, then `made by: coach | hand`, `evidence:`, `change:`, `result:` (public set before -> after over N runs, regressions). The bottom entry is `## v1 · 10:00 · starting agent`. (CHANGELOG.md)

## 3. Deltas to our plan

| File | Change | Source |
|---|---|---|
| STRATEGY.md §1 Crux | Replace "most likely HappyRobot's own E2E adversary" with: hidden = organizers' unseen Nimbus buyers scored on the 16:00 deployment. The metric is EUR gain over baseline (12 x fee + setup, valid order only), and the finalists are picked on the hidden gain alone. | README §7 |
| STRATEGY.md §3 Architecture | Transport: MCP tools (no REST key known). Twin demoted to fallback only, because platform text runs are cheap and parallel (expected tier A). Scorer = the README §7 value formula. | README §3, §4 |
| STRATEGY.md §4 Loop | Metric: EUR per paired run (the sign of the revenue difference, already in the §5 "Sells" row), with the sale definition of README §4. Invariants added: exactly one `create_order`; `price_quote` before `create_order` at the same price; an explicit yes to the quoted price before the order; discount ≤ policy max; never an over-budget or need-missing plan. Splits as in §1 above. Search hard stop moves 14:15 → 14:45; LOCK 14:45-15:30; final merge + deploy by 15:40, with a read-back that the deployment commit equals the `development-branch` head; loop stop and screen capture before 15:55. | README §4, §7, §8 |
| STRATEGY.md §5 tree | Resolve 3 rows. Versions/branches = branches (the PR flow above). "Sells" = create_order + Northstar passed + valued. Simulator = the platform's adversarial tests, text, per-test persona fixed. Add a row for own tests: if the MCP has no create-test tool, own buyers run on the twin and are labelled TWIN. | README §2, §4, §6 |
| STRATEGY.md §7 Demo | 3:00 → 4:00 + 2 Q&A, finalists only. Must show the recorded loop run, a live web call with Pablo, and what the coach learned (CHANGELOG lines). | README §8; WhatsApp |
| HANDOFF.md 09:30 steps 1-4 | Replace the freight steps with: (1) `get_connection_info`, list workflows and the 20 tests; (2) read Twin catalog, extras, discount policy and company docs into a new pack; (3) run the 20 tests x3 on `development-branch`, then write the baseline sales and EUR as CHANGELOG v1; (4) assign the TRAIN/SELECT/LOCK split and hash it into the prereg; (5) generate the 30 own buyers (18 SELECT, 12 LOCK) from the real catalog grid; (6) `COACH_BENCH_DOMAIN=nimbus_consumer`. Fix the kickoff/build times to 09:20/09:45. | README §2, §4; WhatsApp |
| build/domain-packs | New `packs/nimbus_consumer.json`: B2C, seller Pablo for Nimbus Telecom, buyer_pays, inbound web lead called back. Offers, extras, setup fees and the max discount all come from the Twin tables, with no invented prices. The B2B `telecom_b2b_sdr` pack does not fit a consumer lead. | README §1, §2 |
| build/coach scorer (`coach/score/outcome.py`) | Value = 12 x monthly + setup unless waived. 0 for: 2 orders, price ≠ catalog or last quote, needs uncovered, over budget, no explicit yes. -200 for a discount above policy. The Northstar grade from `view_run` is required for a sale. | README §4, §7 |
| build/coach world adapter (`coach/hr/transport.py`, `adapter.py`) | Add an MCP-backed transport that maps adapter calls to the 13 MCP tools (or a REST key if the platform issues one). The promote step = PR → merge → `create_deployment` as one step. Refuse a merge while `development-branch` has uncommitted changes. | README §3, §4, §10 |
| build/coach lint + CHANGELOG renderer | Leakage lint bans public-test persona tokens from prompt edits. The CHANGELOG renderer emits the template's exact header and fields, including `made by: coach`. | README §7, §9.6; CHANGELOG.md |
| research/N14-UPLIFT-POLICY.md values | Base close rate: measure it at baseline (the 3% assumption is unverified). Metric: EUR. Caps 8/20 dimension dropped (the turn cap is the platform's). Worlds = 6 public SELECT + 18 own. A decision takes ~10-15 min at 20 parallel, so D ≈ 12 in 09:45-14:45, not 4. Re-run `N14-sweep.py` at D=12 before the prereg and take n_max from it (candidate 144, n_min 48, L_keep 20 unchanged). Keep "restructure with a close step first, then bundles". | README §4; audio 2 |
| pitch/ (SCRIPT-3min.md, SHOTLIST.md, CLAIMS.md) | 4-min script. Open on the LOCK EUR gain vs baseline with n and CI; then the recorded loop, a live Pablo web call, the CHANGELOG with one rollback. CLAIMS: no claim about the hidden set; leaderboard numbers labelled "public preview". | README §7, §8 |

## 4. Questions for a HappyRobot engineer (ranked by points at stake)
1. Is the hidden set built like the public 20 (same catalog, same buyer generator and objection mix, same simulator model and turn cap)? How many buyers, and how many runs per buyer? (35% + final entry; shapes our own-buyer generator) (README §7 leaves it open; audio 1, 2)
2. May we change the voice-agent node's model or other node settings, or add nodes inside the workflow? The node exposes a model setting, but the can-change list omits it. (35% + 15%) (audio 2; README §6)
3. For the value rules: is "fits their budget" judged on the monthly fee or on the first-year total including setup? Is a within-policy discount neutral apart from the lower fee? Where is the policy maximum stated? (35% + 15%) (README §7)
4. Can our own tests be created through the MCP (no create tool is listed), and is there a REST key or a rate limit on `run_adversarial_test` beyond 20 in parallel? (25% coach loop + own-buyers bonus + gate power) (README §4, §6; event page bonus)
5. Is the scored object the 16:00 `development` deployment or "the latest branch the organizers create", and may we turn on auto-deploy on commit for `development`? (all 50 sales points if unscoreable) (README §8; audio 1, 2)

## 5. Conflicts between sources
- Score split: README and event page say 35/15/25 coach loop/25 demo; audio 2 names 35, 15 and a 25 tied to the final, and calls the rest "other criteria". README wins.
- 15% scope: audio 2 says the public 15% counts only for the top five; README says finalists win on the full table. These agree in effect, since only finalists can win.
- What a sale is: audio 2 says an order existing in the Twin `orders` table; README requires `create_order` + Northstar passed, valued by the §7 formula. README wins.
- Which object gets scored: audio 1, 2 say the latest branch the organizers create; README says the `development` deployment live at 16:00, recorded by its commit. README wins; the organizers' branch is their leaderboard runner (audio 1).
- Where to edit: audio 2 says always work on the development branch; README says fork a branch and never edit `development-branch` directly. README wins.
- Deploying: audio 2 says set development to auto-deploy on commit; README says merge and deploy in the same step. Open question 5.
- Public tests: the site's starter copy says they are reset before every leaderboard run; the repo README says they are scored from the organizers' own copy. The repo wins (newer).
- Times: the event page has kickoff 09:30 and build 10:15; WhatsApp has 09:20 and 09:45. WhatsApp wins (day-of).
- Submission: audio 2 says through the hackathon platform; README says a Google Form before 16:15; WhatsApp says the repo is shared with the judges within 15 minutes. These agree on the deadline (16:15); the channel is the form.
- Demo length: event page and WhatsApp say 4 min + 2; our STRATEGY §7 has 3:00. Ours changes (§3).
