# START HERE · Team 8 · HappyRobot x Claude (today)

> Intel: `intel/KICKOFF-INTEL.md` (rules, scoring, MCP tools, distilled from the event page, starter repo and kickoff talks), `intel/EXPLOIT-MATRIX.md` (every asset the organizers gave, used or not, with owners), `intel/NIMBUS-PROMPT-PLAYBOOK.md` (sales playbook for Pablo).
This page replaces everything else for today. Read it top to bottom once (3 minutes).

## The challenge in 5 lines
1. We coach Pablo, the Nimbus Telecom sales agent on the HappyRobot platform. A Claude loop changes his prompt, first message and tool descriptions so that he sells more.
2. A sale = exactly one `create_order` + the Northstar "order only after an explicit yes, with the quoted price" passed. Value = 12 × monthly fee + setup fee (unless waived). It is worth 0 if the price is not the catalog price and the last `price_quote`, a need is uncovered, it is over budget, there is no clear yes, or there are 2 orders. A discount above the policy max costs −200 EUR.
3. Score: 35% EUR gain on buyers we never see · 15% EUR gain on the 20 public tests · 25% coach loop (runs alone, explains every change, rolls back regressions; judges read CHANGELOG.md; only coach-made changes count) · 25% demo (4 min).
4. Finalists = the 5 teams with the largest gain on the unseen buyers (about 16:20); only finalists demo. So every fix must help any buyer, never one public test.
5. Hand-in: the agent deployed at 16:00 + the coach repo shared with the judges + CHANGELOG.md, form by 16:15.

## MCP setup (each person, now)
0. Accept the HappyRobot invite email first. Browser signed in to another HappyRobot account → use an incognito window.
1. Any terminal: `claude mcp add --scope user --transport http happyrobot https://mcp.platform.eu.happyrobot.ai/prisma/mcp` ("already exists" → skip). `claude mcp list` shows `happyrobot … Needs authentication`: that is normal until step 3.
2. Open a NEW Claude Code session in your **coach** folder: `cd coach && git pull && claude`. Never in team8-live: its hooks block every MCP tool, so happyrobot looks missing there.
3. Type `/mcp` → happyrobot → Authenticate → sign in in the browser with the invite email. `/mcp` now says connected; no tools yet → quit and restart `claude`. Check: "get_connection_info, then list my workflows and adversarial tests" → our team org, the Nimbus sales agent, 20 tests.

## House rules
- Never edit `development-branch`. Work on your own branch (`carlos-<topic>`, `nacho-<topic>`).
- Only Simeón merges and deploys (PR → merge → `create_deployment` in one step).
- Push every commit right away (`git push`).
- Post every finding in the team chat (≤ 15 lines). Simeón's coach session takes it in.
- Never open a SELECT or LOCK test's run (ids in `coach/nimbus/prereg.json`). Never copy a public buyer's persona into a prompt or a test.
- Claim your $100 API credits with your Console org ID (not the Claude.ai id), one try each, by 11:15.

## Timeline
| Time | Simeón (captain: coach session, decide, deploy, CHANGELOG, demo) | Carlos (measure + diagnose) | Nacho (catalog/rules + own buyers) |
|---|---|---|---|
| 11:00 | MCP setup | MCP setup | MCP setup |
| 11:05-12:00 | Coach session (prompt below): prereg, baseline, CHANGELOG v1. 11:10 asks an engineer the 6 questions (EXPLOIT-MATRIX §3). 11:15 one web call with Pablo, 3 lines to the coach. 11:50 merges + deploys `nacho-own`. | 11:15 PR-approve tool? → chat. 11:30 field names of one sold + one lost run → chat. 11:45 posts `carlos-baseline` (TRAIN losses only). | 11:30 posts `nacho-catalog` (every Twin table). 11:45 `nacho-own` ready: own buyers + measurement Northstars. |
| 12:00-13:00 | Coach wires own buyers into the gate, starts the unattended loop, and by 13:00 rolls back a deployed change that sells less. Simeón approves PRs, reads each decision. | Diagnoses the TRAIN losses the coach flags. After each deploy: the leaderboard changed? (live check only, never a keep signal) | Watches own-buyer results; posts the buyer classes Pablo still loses (classes, never personas). |
| 13:00-13:45 | Lunch. Leaderboard paused. The loop keeps running alone. | Lunch | Lunch |
| 13:45-15:40 | The loop iterates. 15:00 the 4-min pitch (coach drafts): EUR gain vs v1, recorded loop, one rollback line, live Pablo call, what the coach learned. | As 12:00. 14:30-15:30 screen-records one full loop iteration. | As 12:00. |
| 15:40 | Final merge + deploy; read-back: deployment commit = `development-branch` head. 15:45 judge access to the repo. | Recording saved and shared | Checks CHANGELOG entries against the runs |
| 15:55 | Stops the loop. | Recording done by now | |
| 16:00-16:30 | Org read-only. Demo prep, rehearse the live Pablo web call. Form by 16:15 (Simeón only). | Demo prep | Demo prep |

## First prompt (paste into your coach-folder session)
**Simeón:**
> Read `nimbus/FIRST-MESSAGE.md` and do it now. Then by 12:00: add own buyers to the prereg (`own: {SELECT, LOCK}`), gate KEEP on public SELECT + own SELECT, and run LOCK once at about 15:00 (`../../EXPLOIT-MATRIX.md` C5, C6). Run, poll and save runs in Haiku subagents; diagnose and edit on Opus. You propose and apply every prompt change and log it `made by: coach`. Commit and push after every step.

**Carlos:**
> You are Team 8's measure + diagnose seat. Never edit development-branch, never merge or deploy. (1) get_connection_info, list your MCP tools, and tell me whether one approves a PR. (2) `git pull` and read `nimbus/prereg.json`; if it is missing, wait and pull again, and open no run before it exists. (3) For one sold and one lost baseline run of a TRAIN test, list the view_run fields that show create_order, price_quote, the Northstar grade and the order value. (4) For the TRAIN test ids only, open the baseline runs on development-branch; for each lost or low-value run write one line: where it was lost (discovery, plan choice, price, objection, no explicit yes, double order, over budget) and the EUR at stake. Never open a SELECT or LOCK run. (5) Group the causes, rank them by EUR, and write `../carlos-baseline.md` (≤ 15 lines) for me to post in the team chat.

**Nacho:**
> You are Team 8's catalog/rules + own-buyers seat. Never edit development-branch, the 20 public tests or the organizers' Northstar; never merge or deploy. (1) get_connection_info; read every Twin table (catalog, extras, discount policy, company docs, orders) and get_prompt_editing_context. Write `../nacho-catalog.md`: every plan (monthly fee, setup fee, speed, lines, data), the extras, the max discount, the setup-waiver rule, permanence, install and next steps, the selling rules from the docs. (2) Create branch `nacho-own` from development-branch. On it write 18-24 new buyer tests from the catalog grid (needs × budget × objection × language), none copying a public persona, plus 4 measurement-only Northstars: the plan covers every need the buyer stated; the monthly total is within the budget the buyer stated; every price spoken came from the last price_quote; at most one create_order. commit_branch, then give me the branch name and the test list for the team chat.
