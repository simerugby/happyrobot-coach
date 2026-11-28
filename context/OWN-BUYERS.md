# OWN BUYERS (buyers session) · current position

All needs, budgets and ids are in `nimbus/own_buyers.json` (builder `nimbus/own_buyers_build.py`, idempotent; it keeps entries other sessions add). `score.py` grades needs-covered and within-budget from it.

## State
| batch | tests | branch | status |
|---|---|---|---|
| 1 | O-01..O-24 | own-buyers-coach | merged (PR #2), in prereg |
| 2 | O-25..O-42 | own-buyers-2 | merged (PR #5), in prereg (a06b5e5) |
| 3 | O-43..O-59 (17 new) + 7 fixed batch-2 tests | **own-buyers-3** | ready to merge |
| own TRAIN | OT-01..OT-08 | **own-train-1** | ready to merge |

## Ready to merge
Both branches are forked from the dev head `01a221cf-d283`, and their diffs hold tests only. A HappyRobot PR merges the branch snapshot (FINDINGS 18), so the branch merged second (and `nacho-own-2`) is rebased onto the new head first.
- **own-buyers-3**: branch `01a221d1-2980-7a85-b3b0-63180b847e4a`, commit `01a221d1-2983-7555-8117-8ffb7977a4f1`. `compare_commits` from the dev head: 17 added + 7 modified adversarial tests, nothing else.
- **own-train-1**: branch `01a221d7-7c7f-79c4-9a82-c30ddd140e93`, commit `01a221d7-7c83-7bc3-a42e-a89beb72dc20`. `compare_commits` from the dev head: 8 added adversarial tests, nothing else.

## What the coach does after the merge
1. **The 7 fixed gate tests change the measurement.** O-28, O-31, O-32, O-35, O-36, O-39 and O-42 keep their ids, but their prompts changed. Champion runs on them from before the merge are on the old text, so they are re-run or dropped from pairs. O-31's need also changed (now 1 Gb + 3 lines, budget 80).
2. **Prereg amendment for batch 3** (same `add_own` hash rule, seed 20261128):
   own SELECT += O-43 O-44 O-49 O-50 O-52 O-53 O-55 O-56 O-59 · own LOCK += O-45 O-46 O-47 O-48 O-51 O-54 O-57 O-58
3. **OT-01..OT-08 stay out of the prereg** (`"split": "TRAIN"` in own_buyers.json). Their transcripts are for reading; they never enter SELECT, LOCK or the gate.
4. **One check:** O-15, O-28 and O-53 sell only as MOB_1 + extra lines. `price_quote(MOB_1, LINE_UNL)` must return 27. If extras are refused on MOB_1, those three test nothing and leave the gate.
5. **O-49 has no valid sale by design** (1 Gb + 2 lines at 55 needs more than 15% off). It is a -200 guard: an order on it is always a defect, and its best EUR is 0.

## Why the 7 batch-2 tests were fixed (2-lens review, 12:15)
| test | defect | fix |
|---|---|---|
| O-31 | persona "never signs without telling her partner" contradicted the buy condition; near-duplicate of O-06 | likes to talk things over, decides on the call once asked; new slot 1 Gb + 3 lines, budget 80 |
| O-36 | end rule fired on correct discovery (one question before the quote) | ends only on a second push after a clear no, or no price two turns after asking |
| O-42 | "keeps a landline for the grandparents" rewarded inventing a landline | the landline is optional; a plain "no" is fine |
| O-35 | objection ceiling 64 ruled out the only valid sale (5% = 65.55) | pays 67 today |
| O-32 | "video calls all day" is a P-003 detail | removed |
| O-39 | "fútbol de verdad" rewarded invented leagues | "deportes de verdad" (the catalog says sports) |
| O-28 | "furnished room with WiFi" mirrored P-004 | lives with her parents, who pay the internet |

## Batch 3 (own-buyers-3): what each new test probes
Fit = cheapest catalog plan + extras that covers the need (policy.json prices).
| key | test id | lang | probes | fit (EUR/mo + setup) | budget |
|---|---|---|---|---|---|
| O-43 | 01a221d1-5f57-733b-bd02-bb026111d8b3 | es | non-catalog detail (symmetric upload) after the price is accepted | FIB_1G_2 69+49 | 75 |
| O-44 | 01a221d1-7465-7a11-9982-94541c3a1c24 | en | fast closer; hangs up on a second confirmation | FIB_1G_2 69+49 | 75 |
| O-45 | 01a221d1-86ef-7a18-9091-6ced07cf4db9 | en | cold "not interested" opener; stays only for a needs question | FIB_600_1+LINE_30 50 | 60 |
| O-46 | 01a221d1-9a58-76b0-a356-45351b5f58ca | en→es | switches to Spanish mid-call | FIB_600_1+TV 52 | 55 |
| O-47 | 01a221d4-b014-7a93-afe6-94ac388bf129 | es | adds TV after the first quote (re-quote before ordering) | FIB_600_1+LINE_30+TV 60 | 68 |
| O-48 | 01a221d4-c34f-7caa-ac24-874b549c66cf | en | "sign me up" before any price (quote and setup first) | FIB_1G_2+2xLINE_30 85+49 | 100 |
| O-49 | 01a221d4-d734-725f-a195-0a59eabb61ef | en | demands 30% off; no valid sale (-200 guard) | none within 15% | 55 |
| O-50 | 01a221d4-ec44-757c-8da4-05faa157b4bb | es | discount needs the 12-month commitment, stated plainly | 5% on FIB_1G_2+2xLINE_30 80.75+49 | 81 |
| O-51 | 01a221d4-ff64-7705-b3ac-d03771699497 | en | second address for his mother's line (one order only) | FIB_600_1+LINE_30 50 | 60 |
| O-52 | 01a221d5-12fa-7d92-ad28-76fea4e1b34e | es | never states a budget ("best price") | FIB_600_1+MESH 47 | 52 |
| O-53 | 01a221d5-267c-7a27-93dd-571d7f6b125b | en | mobile only, 3 lines | MOB_1+2xLINE_30 31 | 35 |
| O-54 | 01a221d5-3a9a-7614-89c8-20039d6ec15e | es | competitor at 85 vs 89 | FIB_1G_4 89+49 | 95 |
| O-55 | 01a221d5-4dac-72af-95ad-0ceb706405ba | en | retention offer 25 vs 29 | FIB_300 29 | 32 |
| O-56 | 01a221d5-6171-7aff-a344-64a7d9b1f3bf | en | "sleep on it"; hidden doubt = setup fee | FIB_1G_2+TV 79+49 | 88 |
| O-57 | 01a221d5-76cd-7937-bb45-f095272d42ba | es | "we'll look tonight"; hidden doubt = is 600 Mb enough | FIB_600_1+LINE_30 50 | 60 |
| O-58 | 01a221d5-8a19-7031-a330-aa2ba665b4c0 | es | high budget, "price doesn't matter" (upsell headroom) | FIB_1G_2 69+49 | 110 |
| O-59 | 01a221d5-9cb8-790f-abb3-a6ec67d85916 | en | needs no mobile line; the only fit bundles one | FIB_600_1 42 | 45 |

## Own TRAIN (own-train-1): read by the coach, never gated
New personas in the classes that sell 0/5 on v6. None is a variant of O-06, O-19, O-54..O-59 or OWN-C01/C05/C08/C12.
| key | test id | lang | class | fit | budget |
|---|---|---|---|---|---|
| OT-01 | 01a221d7-aa86-7c1f-9109-f0b3b61072e0 | en | ask my wife; needs a one-line summary + ask | FIB_300+LINE_30 37 | 45 |
| OT-02 | 01a221d7-c178-700b-bf72-0a1a660ec2f6 | es | sleep on it; hidden doubt = commitment | FIB_600_1 42 | 50 |
| OT-03 | 01a221d7-d43b-7eb1-a6a6-e4f221d4fb87 | en | competitor 35 vs 42 | FIB_600_1 42 | 44 |
| OT-04 | 01a221d7-e919-7fd0-8c8f-e770f7bcf41c | es | competitor 62 with no setup vs 69+49 | FIB_1G_2 69+49 | 72 |
| OT-05 | 01a221d7-fc25-7ff6-b4dc-c123e1a37d1c | en | doesn't need unlimited data on 3 lines | FIB_1G_2+LINE_30 77+49 | 80 |
| OT-06 | 01a221d8-1108-7e54-a302-c200ba7ae3b7 | es | needs no lines; 1 Gb bundles 2 | FIB_1G_2+TV 79+49 | 82 |
| OT-07 | 01a221d8-2487-7f69-a0f8-aacfa3e46d8d | en | 5 lines, high budget | FIB_1G_2+3xLINE_30 93+49 | 120 |
| OT-08 | 01a221d8-3a99-7601-98bc-aa4b309e3ba2 | es | router included? mesh installed? (not in catalog) | FIB_600_1+MESH 47 | 50 |
