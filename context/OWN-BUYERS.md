# OWN BUYERS · batch 2 (buyers session)

## Branch to merge
- **`own-buyers-2`** (branch id `01a221cb-380c-7b5c-b7df-a2ac4e5173ff`), commit `01a221cb-3815-7b5d-ad67-aa5493c62763`.
- Forked from the current `development-branch` head `01a221ca-7844` (v6 + O-01..O-24 + OWN-N01..N12 + OWN-C01..C12). `compare_commits` from that head shows **18 added adversarial tests and nothing else** (no node, prompt or Northstar change), so the PR cannot revert v6 or drop tests.
- Coach: PR `own-buyers-2` -> `development-branch`, merge, deploy, read back. Then register batch 2 in the prereg (amendment, same hash rule as `add_own`: seed 20261128, first half in own SELECT). Proposed split below.
- `nimbus/own_buyers.json` carries all 42 ids with `need` + `budget`, so `score.py` grades needs-covered and within-budget on batch 2 with no further change. Builder: `nimbus/own_buyers_build.py` (O-01..O-24 output unchanged byte for byte).

## The 18 tests (O-25..O-42)
Fit = cheapest catalog plan + extras that covers the need (policy.json prices); every buyer has a valid sale within budget.

| key | test id | lang | need | fit (EUR/mo + setup) | budget | objection | temperament | split |
|---|---|---|---|---|---|---|---|---|
| O-25 | 01a221cc-07b9-77e1-b3ed-0655fbe26159 | es | 1G, 4 unl lines, TV | FIB_1G_4+TV 99+49 | 110 high | permanence | calm | LOCK |
| O-26 | 01a221cc-4169-7dce-bb28-e4836db1773e | en | 1G, 5 unl lines | FIB_1G_4+LINE_UNL 101+49 | 105 | competitor (95) | blunt | SELECT |
| O-27 | 01a221cc-5551-714a-8332-9f550987c19e | es | 1 line, no fiber | MOB_1 15 | 15 low | competitor (pays 14) | distrustful, terse | SELECT |
| O-28 | 01a221cc-6845-7f02-a7dc-77f9389fbf46 | en | 2 lines (1 unl), no fiber | MOB_1+LINE_UNL 27 | 30 | trust (coverage) | calm | SELECT |
| O-29 | 01a221cc-7c53-7eb5-babe-c2ee825f8aed | es | 300 Mb + mesh | FIB_300+MESH 34 | 38 | setup fee (there is none) | calm | SELECT |
| O-30 | 01a221cc-8ee0-7f9c-a4c6-98a7d2bef2e4 | en | 1G, 4 lines | FIB_1G_2+2xLINE_30 85+49 | 92 | setup fee 49 | calm | SELECT |
| O-31 | 01a221cc-a248-7c8f-9987-cc172b9f0224 | es | 600 Mb, 2 lines | FIB_600_1+LINE_30 50 | 59 | think about it (partner) | calm | SELECT |
| O-32 | 01a221cc-b5a2-772c-b7e4-09988e5c20e3 | en | 1G, 2 unl lines | FIB_1G_2 69+49 | 85 high | email me, I'll compare | busy | LOCK |
| O-33 | 01a221cc-ca11-78db-9d9c-a239c95c0277 | es | 600 Mb, 1 line | FIB_600_1 42 | 48 | trust (install delay) | sarcastic | LOCK |
| O-34 | 01a221cc-dc9b-7f1f-a3ba-095b4b2f978c | en | 1G, 2 lines | FIB_1G_2 69+49 | 72 | trust (price rise) | calm | SELECT |
| O-35 | 01a221cc-f0e3-7280-847c-6b8456a55d00 | es | 1G, 2 lines | FIB_1G_2 -5% 65.55+49 | 66 below | price vs current 64 | calm | LOCK |
| O-36 | 01a221cd-0471-7d2f-a4fa-d83b0f89728f | en | 300 Mb | FIB_300 29 | 30 low | "scam? real price" | rude | LOCK |
| O-37 | 01a221cd-18c5-7bc0-af67-b814d168040c | es | 600 Mb (asks 1G), 2 lines | FIB_600_1+LINE_30 50 (downsell) | 57 | 69 too much | calm | SELECT |
| O-38 | 01a221cd-2b71-7e9b-91dc-00d58c748512 | en | 600 Mb, 1 line | FIB_600_1 42 (up to 90 fits) | 90 high | best plan? | calm, decisive | LOCK |
| O-39 | 01a221cd-3e75-7a19-a6b5-5fca39f8b137 | es | 1G, 1 line, TV sports | FIB_1G_2+TV 79+49 | 85 | is TV real football | calm | LOCK |
| O-40 | 01a221cd-51a4-7171-8750-f958794c5703 | en | 600 Mb, 3 lines | FIB_600_1+2xLINE_30 58 | 66 | competitor (59) | calm | SELECT |
| O-41 | 01a221cd-65eb-7c7f-8f9f-84838d79a94c | es | 300 Mb, 1 line | FIB_300+LINE_30 37 | 40 | trust (data by phone) | slow, elderly | LOCK |
| O-42 | 01a221cd-7881-740a-8592-0eb7f1a80b8d | en | 600 Mb, 2 lines, TV | FIB_600_1+LINE_30+TV 60 | 70 | landline? Netflix? (not in catalog) | calm | LOCK |

## What batch 2 adds to O-01..O-24
- Plan families now all covered at least twice: MOB_1 (+LINE_UNL), FIB_300 (+MESH, +LINE_30), FIB_1G_4 (+TV, +LINE_UNL), extras-only fits (LINE_30 on smaller plans).
- Budgets: 3 with headroom (O-25, O-32, O-38: the upsell lever), 2 at or below the cheapest price (O-27 at price, O-35 needs a 5% in-policy step), 1 forced downsell (O-37: 1G is over budget even at 15%).
- Objections: setup fee (O-29, O-30), think about it (O-31, O-32), trust (O-28, O-33, O-34, O-41), competitor (O-26, O-27, O-40), permanence (O-25), price (O-35, O-36, O-37), not-in-catalog asks (O-39, O-42).
- Temperaments: 6 difficult (O-26, O-27, O-32, O-33, O-36, O-41). Language: 9 ES + 9 EN (own total 17 ES / 25 EN).
- No public persona copied: archetypes checked against the 20 public names; no public name, budget or objection line reused.
