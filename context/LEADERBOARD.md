# Live leaderboard readings (companion; one row per scored round; source: claude-hackathon-leaderboard.happyrobot.dev)
| read at | round scored | our rank | our EUR | orders | conv | #1 (EUR) | gap to #1 | live vs gate |
|---|---|---|---|---|---|---|---|---|
| 11:53 | 11:47 (v6) | 4 of 11 | 7,367 | 11 | 55% | Team 09 8,343 | -976 | agrees (v6 up from v1 5,461) |
| 12:20 | 12:16 (v6 again: test-merge redeploy, prompt unchanged) | 3 of 11 | 7,873 | 12 | 60% | Team 09 8,343 | -470 | agrees (same v6; +506 vs 11:47 = noise of one sale on an identical agent) |
| 12:35 | 12:33 (v6 again: test-merge redeploy) | **1 of 11** | 8,684 | 13 | 65% | us; #2 Team 09 8,343 | +341 lead | agrees (same v6; its 3 scorings 7,367 / 7,873 / 8,684: spread ~1,300 EUR, so the lead is inside the noise) |
| 12:56 | 12:47-12:49 (v6 again: redeploy after the PR #11 test merge) | 3 of 11 | 7,809 | 12 | 60% | Team 09 8,343 | -534 | agrees (same v6; 4 scorings 7,367 / 7,873 / 8,684 / 7,809: mean 7,933, sd ~560; the rank moves with each re-roll, the agent did not change) |
| 12:55 | 12:53 (v6; re-scored inside the round with no deploy: 7,809 -> 8,280 -> 7,620 -> 7,694) | 4 of 11 | 7,694 | 12 | 60% | Team 06 8,450 | -756 | agrees (same v6; 5 readings mean ~7,885) |
| 13:53 | 13:45-13:51 (first round after the 13:36 rule change; v6 still live) | 3 of 11 | 7,588 | 11 | 55% | Team 06 8,691 | -1,103 | new prices and buyers; most teams fell (Team 10 7,897 -> 6,085, Team 11 6,032 -> 5,112); we rose #4 -> #3 |
| 14:07 | 14:05-14:06 (first round on v13, deployed 13:55) | 11 of 11 | 3,696 | 7 | 35% | Team 06 8,691 | -4,995 | DISAGREES: the v13 smoke vs v6 was 13,905 -> 16,854 EUR on 40 runs; v6 was 7,588 (11/20) at 13:45; under diagnosis (platform failures? new buyers?) |
| 14:22 | 14:16-14:17 (first round on v15, deployed 14:12) | 4 of 11 | 6,429 | 10 | 50% | Team 06 8,691 | -2,262 | up from 3,696 (v13 draw); gate said v15 > v13 (p = 0.0072): agrees in direction |
| 14:52 | 14:50-14:51 (first round on v16, deployed 14:42) | 5 of 11 | 6,001 | 10 | 50% | Team 06 8,691 | -2,690 | DISAGREES in direction (1st time): v15 had 6,429 with the same 10 orders; avg order 600 vs 643 fits v16's 10% step lowering the price; one round, noise sd ~500 |
| 15:06 | ~15:00-15:06 (v16, second reading) | 6 of 11 | 6,589 | 11 | 55% | Team 06 8,811 | -2,222 | v16 readings 6,001 and 6,589 vs v15's single 6,429: within noise; board-shape check had v16 ahead (19 vs 17 of 24) |
| 15:22 | ~15:17-15:19 (others re-scored; ours still the v16 reading) | 5 of 11 | 6,589 | 11 | 55% | Team 03 8,498 | -1,909 | back in the top 5; v49 (15:21) not yet scored |
| 15:36 | ~15:32 (first round on v49, the final agent) | **1 of 11** | 8,604 | 14 | 65% | us; #2 Team 03 8,498 | +106 lead | agrees: v49 > v16 on the gate (P = 0.92) and on its re-check; 14 orders is our best since the 13:36 rule change |
| 16:22 | 16:21 FINAL (after the 16:00 freeze; public + never-seen buyers; v49) | **5 of 11** | 7,099 | 45 | 56% | Team 02 8,551 | -1,452; #6 Team 04 6,985 is 114 behind us | inside the top 5 (the 1.5 points); orders/conversion imply ~80 calls per team, so the scale differs from the 20-buyer rounds |
