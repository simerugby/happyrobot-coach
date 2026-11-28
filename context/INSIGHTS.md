# INSIGHTS · our ratchet (every session appends; read at each cycle start; delete superseded lines; max 40)
Format: who · HH:MM · finding · number (n) · what we did. Coach-made product findings go to nimbus/FINDINGS.md instead.

- coach · 12:00 · A HappyRobot PR merges the source branch's snapshot, not a 3-way merge · PR #3 would have reverted v6 and deleted 24 tests · rebase every test branch onto the dev head and read the PR change list before merging
- coach · 12:15 · Turning every objection into a pitch makes turns longer, and buyers with a 3-sentence limit hang up · race 4 r4-objection: -5,062 EUR TRAIN+SELECT, 11 tests worse · rolled back; short answers stay the norm (FINDINGS 19)
- scout · 12:05 · Answers phrased as doubt lose the sale · 25/192 sold with a doubt phrase vs 200/260 without (all TRAIN runs) · raced as "nodoubt" in race 5
- buyers · 12:10 · Own buyers written fast carry design bugs (noise, rewards for invented facts, buy conditions that contradict each other) · 7 of 18 in batch 2 · a 2-lens review before every post; the 7 fixed, champion pairs on them re-run
- companion · 12:05 · A git branch with one file per message delivers team messages with no conflicts · 12 concurrent posts from 2 clones, 0 lost, ≤ 15 s to every watcher · WhatsApp relays replaced by tools/bus.py
coach · 12:16 · a HappyRobot PR merges the source branch's snapshot: a test branch forked before a KEEP reverts the live prompt and deletes newer tests · PR #3 listed 'Prompt modified' + 24 own tests removed (n=1, caught before merge) · rebase onto the live head and read the PR change list before every merge (5 merges since, 0 regressions)
coach · 12:16 · naming the phrase to avoid primes the model to say it · r4-detail ('never answer only I can't confirm') lost 26 of 33 discordant pairs, -32% EUR (n=106 pairs) · auto-rollback; race 5 nodoubt/stack carry the same risk, watched
