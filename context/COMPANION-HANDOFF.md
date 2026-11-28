# Companion handoff (written 11:50 by the setup session, which then closed)

## The challenge (sources: context/KICKOFF-INTEL.md, builderbase-brief, WHATSAPP-INTEL.md)
Nimbus Telecom (Spanish fiber + mobile); agent "Pablo" with tools get_catalog / price_quote / create_order. A sale counts only with exactly one create_order, an explicit yes to the last price_quote at the catalog price, needs covered, within budget; value = 12 x monthly + setup unless waived; a discount above 15% costs -200. Scoring: hidden 30 unseen buyers 35% (picks the 5 finalists), coach loop 25%, demo 25% (finalists only), public 20 buyers 15%. Auto-deploy is ON: merge to development-branch = live and scored. Last merge by 15:55; read-only from 16:00; at 16:00 scored several times.

## Sessions on Simeón's laptop (all in the coach repo)
- COACH (ListAgents name like coach-...): the only one that changes Pablo and deploys. It races 6-8 candidates in parallel and self-approves KEEP PRs (Simeón's allow rule mcp__happyrobot is in his user settings). It merges test-only branches itself.
- BUYERS (START.cmd buyers): own buyer tests at scale on branch own-buyers-2.
- SCOUT (START.cmd scout): TRAIN-only lost-call reading + docs MCP -> ranked ideas in context/IDEAS.md.
- COMPANION (you): Simeón's only window.
Launcher: START.cmd <role> (Windows) or ./start.sh <role> (Mac/Linux); prompts in context/prompts/.

## Team
- Simeón: captain. Talks only to you.
- Carlos (cgaravitoq): own buyers on carlos-own, ideas in IDEAS.md; from 12:00 the demo owner (live web call, the 2 judge answers, 14:30-15:30 loop recording).
- Nacho (nachoelguero): 12 own buyers + 4 measurement Northstars on nacho-own.
Both have push access to both repos and work in the coach repo. They post in the team WhatsApp; Simeón pastes it to you.

## State at 11:50
- Baseline v1: 13,161 EUR / 20 valued sales over 42 runs (TRAIN+SELECT). v6 (quote-only prices, keep setup, 5/10/15% cap, order only on an unconditional yes) KEEP: 22/26 discordant pairs, TRAIN+SELECT 20,381 -> 29,914 EUR; LIVE since 11:40 (36cd0c8). v2-v5 and v7-v12 rolled back with evidence.
- Leaderboard 11:31 (before v6 was scored): #1 Team 06 9,229 EUR 75%; #2 Team 09 8,343; #3 Team 04 7,621; us #6, 5,461 EUR 40% (starting agent).
- Blocker: the 6 SELECT tests saturate on v6, so KEEPs need own buyers. The coach is creating its own (own-buyers-coach) and merges teammates' branches as they land.
- MCP: happyrobot connected. happyrobot-docs (https://docs.happyrobot.ai/mcp) is added, but each session must authenticate it once: /mcp -> happyrobot-docs -> Authenticate.
- The pre-push guards are off in Simeón's clones; git push is allowed in his user settings.

## Open items
- happyrobot-docs sign-in and mining (the scout uses it once authenticated).
- Hand-in from 15:30: judges' repo access is an outward act, so Simeón confirms it.
- Demo: Carlos owns it; nimbus/FINDINGS.md feeds the 2 fixed answers; pitch/SCRIPT-4min.md is in the Arena repo (D:/1Hackathon/events/2026-11-28-happyrobot/pitch/).
