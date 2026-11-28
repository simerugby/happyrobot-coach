# IMPROVE · the standing order for every session, every cycle (Simeón, 12:25)

Read this at the start of each cycle (the coach before each race, buyers before each batch, scout before each batch, companion each tick, teammates' sessions at each task). Apply your rows. It changes how you choose work, not the rules in `nimbus/CLAUDE.md`, which still bind.

## Principles (each one proven in a competition)
1. **Where the points go decides the work.** Rank every loss by EUR at stake (buyer type x lost runs x EUR per sale) and work only on the top row. The Close the Books winners drove every decision from a points-lost table and won 96.46 vs our 90.80.
2. **Ratchet: never lose what works.** Lines a KEEP proved are locked (`nimbus/LOCKED.md`). Make one change per candidate, and race it against the champion on paired runs. The best version is frozen and can be restored in one step.
3. **Val and holdout both rise, or it doesn't ship.** Our val is SELECT + own SELECT; our holdout is LOCK + own LOCK, never read. The winners: val 96.84, holdout 96.73, LIVE 96.46.
4. **The test set is code too.** The winners' worst bugs were in how their test set was built. Ours: 7 of the 18 batch-2 own buyers measured noise or rewarded invented facts. A test that cannot tell two agents apart is cost, not proof.
5. **Independent attempts, then pick the best.** Race several candidates in parallel. A single "do everything" prompt scored 0.89 at CTB and could not iterate.
6. **Determinism where it is reliable.** Prices, discounts and the order are checked by code (`score.py` invariants) and guarded in the tool descriptions. The model handles the conversation.
7. **Thin coordination.** One bus, one queue (IDEAS.md), one state (STATE.md). The heavier 4-coordinator stack scored 91.11 against 96.46 for direct work plus fan-out. Never add a process layer: delete one instead.
8. **Insight format: finding · number (n) · what we did.** This is how the winners' sessions taught each other all day. A line without a number is an idea, not an insight.

## Components: inefficiency now → next move → done when
| # | Component | Owner | Inefficiency now (evidence) | Next move | Done when |
|---|---|---|---|---|---|
| 1 | Pablo prompt (Phase 1 discovery, objections, close) | coach | v6 sells 0/5 to C01 C05 C08 C12 O-06 O-19 (competitor, "think about it", HIGH budget, needs no extra lines). Race 4 had 8 candidates and 0 KEEPs | One candidate per top row of the points table (P1). Every candidate cites its FINDINGS line (ratchet rule 4) | a KEEP that lifts one 0/5 type without a LOCK drop |
| 2 | Pablo answers | coach | Doubt phrases go with lost sales (25/192 vs 200/260 sold, TRAIN), but buyer type confounds that split: buyers who ask about details nobody can confirm are the ones who hold out. Naming the phrase made Pablo say it more (F20: r4-detail, -32% EUR). A facts section lost twice (F13, F17) | Give Pablo the true answer to the common question (company_docs: no other fees, no commitment on base plans); never a ban that quotes the phrase | a KEEP on the doubt-prone types |
| 3 | Tool descriptions (get_catalog, price_quote, create_order) | coach | Orders with no quote score 0 (F1); `price_quote` takes any discount (F2). Tool-description candidates v7, v11, v15 lost or were flat | One candidate that ADDS the L6.1/L6.3/L6.6 guards to the create_order and price_quote descriptions (names and parameters unchanged; locked lines untouched) | raced once more, at low priority (not a top EUR row) |
| 4 | First message | coach | v8-opener (race 2) was dropped at CONTINUE (6 of 13 discordant pairs won); "opener2" is in race 5 | Race 5; if it loses, log why (rule 4) | verdict logged |
| 5 | Model of the voice-agent node | Simeón asks | Unasked: a stronger model may be the biggest lever left | Simeón asks a HappyRobot engineer: "May we change the voice-agent node's model?" | answer in IDEAS.md |
| 6 | Points table (diagnose) | coach | nimbus/CLAUDE.md step 3 asks for the ranking, but no table is printed | Print the table each race from score.py outputs: buyer type · runs lost · EUR at stake (TRAIN + own TRAIN by content, gate tests by count only) | table at the top of FINDINGS each race |
| 7 | Race throughput | coach | 7-8 candidates x 39 gate tests x 3 repeats per race; the cost per KEEP is not measured | Stop a candidate at its first ROLLBACK look (anytime-valid L) and refill the slot from IDEAS.md. Log wall-clock and runs per race | minutes and runs per race in each CHANGELOG entry |
| 8 | Best version | coach | Only v1 is frozen (`coach/v1-baseline`, nimbus/CLAUDE.md step 4) | After each KEEP, `create_branch champ-v<N>` from the dev head and never touch it: rollback and the 15:40 final come from it | a champ branch for every deployed version |
| 9 | Own gate buyers (proxy for the hidden 30 = 35% of the score) | buyers | 39% of batch 2 had design bugs; synthetic personas share patterns; coach/v1-baseline holds no own tests, so own LOCK cannot run on v1 | (a) v1-own: the dev head with the agent reverted to v1 (compare_commits against coach/v1-baseline = tests only; never merged); the LOCK step uses it. (b) Known-answer runs only on own-SELECT-bound tests, written into prereg before a race and blind to candidates; LOCK-bound tests get deterministic checks only and are never run. (c) Drop a test only if no valid catalog sale exists or it sells 6/6 on both arms at the same EUR; 0/6 tests stay (they are the types to lift); O-49 stays as the over-cap discount guard. (d) Mirror the public 20's class mix (needs x budget headroom x objection x style) from aggregate counts only, never their personas | v1-own built; each batch posted with per-test sold counts (v1 / champion) and its discordant-pair rate |
| 10 | Own TRAIN twins | buyers | Gate types can't be read, so their losses can't be diagnosed | OT-01..08 done; add twins for each new 0/5 type | every 0/5 gate type has a readable twin |
| 11 | Ideas queue | scout | Thin TRAIN evidence for competitor and think-about-it | Rank by EUR at stake; label each idea's n; mark thin-TRAIN ideas, which must prove themselves on own SELECT | each IDEAS line has n and a target type |
| 12 | Measurement Northstars | Nacho | 4 specs pending since 11:38 | Post them on the bus to the coach | merged and read by score.py |
| 13 | Comms | companion | Copy-paste relays | The bus (`context/prompts/bus.md`); one line per event in the insight format | no WhatsApp relays inside the team |
| 14 | CHANGELOG + README (25% coach loop, read by judges) | coach, then companion 15:30 | README.md describes the generic coach harness, not the Nimbus results | Every README claim carries its number, n and the command that reproduces it; one rollback line shown | README reviewed by Simeón 15:45 |
| 15 | Final path | coach | The 15:40 deploy + read-back has never been rehearsed | Dry-run the read-back now (deployment commit = dev head) and keep champ-v<N> as the known-good | rehearsed once before 15:00 |
| 16 | Demo (25%, finalists) | Carlos | No web call made yet; the script is still the 3-minute version | Web call now, 3 lines on the bus; 4-min script; recording 14:30-15:30 | rehearsed twice |

## Our own ratchet: `context/INSIGHTS.md`
Every session appends one line when it learns something about how we work (product or process): `who · HH:MM · finding · number (n) · what we did`. Read it at each cycle start; delete superseded lines; keep it under 40 lines. Product findings that the coach makes on its own still go to FINDINGS.md (only coach-made findings count for the 25%). Post each new line on the bus.

## Never
Prompt tricks to get a yes; renamed tools or parameters; reading SELECT/LOCK transcripts; loosening a gate check; touching a locked line without `unlock-<rule>`; merging after 15:55.
