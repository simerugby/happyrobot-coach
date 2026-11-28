# Live leaderboard readings (companion; one row per scored round; source: claude-hackathon-leaderboard.happyrobot.dev)
| read at | round scored | our rank | our EUR | orders | conv | #1 (EUR) | gap to #1 | live vs gate |
|---|---|---|---|---|---|---|---|---|
| 11:53 | 11:47 (v6) | 4 of 11 | 7,367 | 11 | 55% | Team 09 8,343 | -976 | agrees (v6 up from v1 5,461) |
| 12:20 | 12:16 (v6 again: test-merge redeploy, prompt unchanged) | 3 of 11 | 7,873 | 12 | 60% | Team 09 8,343 | -470 | agrees (same v6; +506 vs 11:47 = noise of one sale on an identical agent) |
| 12:35 | 12:33 (v6 again: test-merge redeploy) | **1 of 11** | 8,684 | 13 | 65% | us; #2 Team 09 8,343 | +341 lead | agrees (same v6; its 3 scorings 7,367 / 7,873 / 8,684: spread ~1,300 EUR, so the lead is inside the noise) |
| 12:56 | 12:47-12:49 (v6 again: redeploy after the PR #11 test merge) | 3 of 11 | 7,809 | 12 | 60% | Team 09 8,343 | -534 | agrees (same v6; 4 scorings 7,367 / 7,873 / 8,684 / 7,809: mean 7,933, sd ~560; the rank moves with each re-roll, the agent did not change) |
