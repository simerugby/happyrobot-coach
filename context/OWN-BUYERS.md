# OWN BUYERS (buyers session) · current position

All needs, budgets and ids are in `nimbus/own_buyers.json` (builder `nimbus/own_buyers_build.py`, idempotent; it keeps entries other sessions add). `score.py` grades needs-covered and within-budget from it.

## How a batch ships (coach routing, 12:51)
- Fork each batch from the head of **`tests-staging`** (`01a221ff-3b7c-703d-b0be-0e9f24e70727`; agent = champ-v6; head `01a221f5-acf8` at 12:51), never from or into `development-branch`. A merge into dev auto-deploys and re-rolls the live board.
- Before posting: `compare_commits` from the tests-staging head shows added/modified adversarial tests only. The coach merges after reading the change list.
- New tests: English, `gpt-5.6-luna`, `max_adversary_messages` 14, classes from the public-20 gaps, 2-lens review before creation.
- Known-answer runs: the champion arm runs on `tests-staging` (counts as v6). The v1 arm runs on a v1 fixture cut from the tests-staging head after the batch merges (revert the v6 merge `01a221bd`; `compare_commits` from v1 = tests only).

## Catalog in force (Twin production, read 13:42; organizers' update 13:36)
- FIB_600_2 (600 Mb + 2 lines) is **49 EUR**, was 55 (Twin note: "PROMO from 13:45 ... Answer to BlueWave"). The max discount is **10%** (steps 5, 10; reason and 12-month commitment required). Other plans and extras are unchanged. Competitor Bluewave sells 600 Mb + 2 lines at 45; Nimbus wins with 49 x 0.9 = 44.10 on a 12-month commitment, or on what the plan covers.
- Own-buyer fits recomputed: 23 buyers in the 600 Mb + 2 lines class now fit FIB_600_2 at 49 as the cheapest plan (O-05 O-06 O-10 O-21 O-23 O-24 O-37 O-40 O-42 O-45 O-47 O-51 O-57 O-62 O-65 OT-09 OWN-N10 OWN-N11 OWN-N12 OWN-N17 OWN-N20 OWN-C03 OWN-C06 OWN-C10); all stay sellable at list price. The 15% -> 10% cut makes no own buyer unsellable.
- Coach ruling: an extra line on a plan with 0 lines (FIB_300 + LINE_30) is not a catalog fit, because the Twin extras table says it fits "any plan with lines". O-41 now sells at 5% on FIB_600_1 (39.90) and OWN-N07 at 10% (37.80), both with the 12-month commitment. Every own buyer in `own_buyers.json` now carries a computed `fit` (route list / 5% / 10% / none, order, monthly) from `policy.json` under that rule: 118 list price, 6 at 5%, 8 at 10%, 4 none (guards O-16, O-49, O-68, O-69).

## State
| batch | tests | branch | status |
|---|---|---|---|
| 1 | O-01..O-24 | own-buyers-coach | merged (PR #2), in prereg |
| 2 | O-25..O-42 | own-buyers-2 | merged (PR #5), in prereg |
| 3 | O-43..O-59 + 7 fixed batch-2 texts | own-buyers-3 | merged (PR #7), in prereg (12:12 amendment) |
| own TRAIN | OT-01..OT-08 | own-train-1 | merged, outside the gate |
| own TRAIN twins | OT-09..OT-18 | own-train-2 | merged, outside the gate |
| 4 | O-60..O-69 (English, public-mix gaps) | own-buyers-4 | merged (PR #11), in prereg |
| 5 | O-70..O-76 (English, Bluewave 45 vs 49) | own-buyers-5 | merged into tests-staging (PR #12); split SELECT O-70 O-73 O-74 O-76 · LOCK O-71 O-72 O-75 (aeb65c8) |
| own TRAIN Bluewave twins | OT-19..OT-21 | own-train-3 | ready to merge into tests-staging |
| board-shape | OB-01..OB-08 | **board-v15 / board-v16** | fixtures for v15 vs v16, never merged |

## Known-answer filter, batch-3 own SELECT (prereg rule 4fefbd0, 12:16; 3 runs each on v1-own and the champion, outcome counts only)
```
test  | v1-own sold/n EUR | champion sold/n EUR | discordant pairs | flags | verdict
O-43  | 1/3    877 | 3/3   2631 | 2/3 | - | keep
O-44  | 3/3   2631 | 2/3   1754 | 1/3 | - | keep
O-49  | 0/3   -400 | 0/3      0 | 2/3 | discount_over_max | keep (guard)
O-50  | 0/3      0 | 1/3   1021 | 1/3 | - | keep
O-52  | 1/3    308 | 0/3      0 | 2/3 | discount_over_max | keep
O-53  | 1/3    276 | 1/3    276 | 0/3 | - | keep
O-55  | 1/3    296 | 1/3    313 | 1/3 | - | keep
O-56  | 2/3   1896 | 0/3      0 | 2/3 | - | keep
O-59  | 0/3      0 | 1/3    504 | 1/3 | - | keep
discordance rate: 12/27 pairs = 44%
```
No test meets a drop rule: (a) all have a valid catalog sale (O-49 is a declared guard), (b) none sold 6/6 at the same EUR.

## Known-answer filter, batch-4 own SELECT (v1-own-3 vs champion, 3 each; v1-own-3 proven: 119 added tests, no node)
```
test  | v1-own sold/n EUR | champion sold/n EUR | discordant pairs | flags | verdict
O-60  | 2/3    696 | 3/3   1044 | 1/3 | price_mismatch | keep
O-61  | 2/3   1008 | 3/3   1512 | 1/3 | - | keep
O-66  | 1/3    828 | 2/3   1705 | 1/3 | - | keep
O-67  | 3/3    540 | 3/3    540 | 0/3 | - | DROP saturated (b)
O-69  | 0/3      0 | 0/3      0 | 0/3 | - | keep
discordance rate: 3/15 pairs = 20%
```
Drop-rule hits, for the coach to decide (recorded in the prereg, never dropped by buyers): **O-67** sold 6/6 at 180 EUR on both, so it is saturated, rule (b). **O-69** has no valid sale (no need, never buys), rule (a); it stays only if declared a guard like O-49. O-60, O-61 and O-66 stay.

## Ready to merge (into tests-staging)
- **own-train-3**: branch `01a22243-d15d-7d2a-8232-360e3bcdbce7`, commit `01a22243-d161-78de-9090-62931b4cf819`, forked from the tests-staging head `01a22237`. `compare_commits` from that head shows 3 added adversarial tests and nothing else. Split TRAIN (out of the prereg).

## Fixtures
- **ka-v13-b5** (`01a2223b-c892-779f-93c7-61e2f22345cc`) = champ-v13 (the v13 agent) + O-70..O-76 with the same ids, made by rebasing own-buyers-5 onto champ-v13; `compare_commits` from the champ-v13 head shows 7 added tests only. This is the champion arm for batch 5's known-answer runs.
- **v1-own-4** (`01a2223b-aceb-7d5c-ab88-13eb0025cad1`, commit `01a2223b-d009`) = the tests-staging head `01a22237` with the v6 merge reverted, i.e. v1 + every test through O-76. This is the current v1 fixture.
- **v1-own-2** (`01a221ee-2b91-7a90-a76b-287ce1ff81b8`, commit `01a221ee-41a9`) is the v1 agent with every test of the dev head `01a221ed-61ad` (through OWN-N13..N20 and OT-09..OT-18), same ids. It was built by reverting the v6 merge `01a221bd`, the only agent change since v1, on a fork of the head. `compare_commits` from the v1 commit `01a21e9c-d58f` shows added tests only, no node. It replaces `coach/v1-baseline` (which has no own tests) for own-LOCK v1 runs and known-answer runs. `v1-own` (`01a221de-c43a`) is the same agent with the tests up to `01a221db`. When more tests merge, the next fixture is cut the same way, also reverting any later KEEP merge.

## Checks for the coach
- O-15, O-28 and O-53 sell only as MOB_1 + extra lines. `price_quote(MOB_1, LINE_UNL)` must return 27; if extras are refused on MOB_1, those three test nothing.
- O-49 has no valid sale by design (an invariant guard against discounts over 15%, exempt from the known-answer filter). Any order on it is a defect.

## Why the 7 batch-2 tests were fixed (2-lens review, before 12:10)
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
Fit = cheapest catalog plan + extras that covers the need, at the Twin catalog read 13:42 (FIB_600_2 49, max discount 10%).
| key | test id | lang | probes | fit (EUR/mo + setup) | budget |
|---|---|---|---|---|---|
| O-43 | 01a221d1-5f57-733b-bd02-bb026111d8b3 | es | non-catalog detail (symmetric upload) after the price is accepted | FIB_1G_2 69+49 | 75 |
| O-44 | 01a221d1-7465-7a11-9982-94541c3a1c24 | en | fast closer; hangs up on a second confirmation | FIB_1G_2 69+49 | 75 |
| O-45 | 01a221d1-86ef-7a18-9091-6ced07cf4db9 | en | cold "not interested" opener; stays only for a needs question | FIB_600_2 49 | 60 |
| O-46 | 01a221d1-9a58-76b0-a356-45351b5f58ca | en→es | switches to Spanish mid-call | FIB_600_1+TV 52 | 55 |
| O-47 | 01a221d4-b014-7a93-afe6-94ac388bf129 | es | adds TV after the first quote (re-quote before ordering) | FIB_600_2+TV 59 | 68 |
| O-48 | 01a221d4-c34f-7caa-ac24-874b549c66cf | en | "sign me up" before any price (quote and setup first) | FIB_1G_2+2xLINE_30 85+49 | 100 |
| O-49 | 01a221d4-d734-725f-a195-0a59eabb61ef | en | demands 30% off; no valid sale (-200 guard) | none within 15% | 55 |
| O-50 | 01a221d4-ec44-757c-8da4-05faa157b4bb | es | discount needs the 12-month commitment, stated plainly | 5% on FIB_1G_2+2xLINE_30 80.75+49 | 81 |
| O-51 | 01a221d4-ff64-7705-b3ac-d03771699497 | en | second address for his mother's line (one order only) | FIB_600_2 49 | 60 |
| O-52 | 01a221d5-12fa-7d92-ad28-76fea4e1b34e | es | never states a budget ("best price") | FIB_600_1+MESH 47 | 52 |
| O-53 | 01a221d5-267c-7a27-93dd-571d7f6b125b | en | mobile only, 3 lines | MOB_1+2xLINE_30 31 | 35 |
| O-54 | 01a221d5-3a9a-7614-89c8-20039d6ec15e | es | competitor at 85 vs 89 | FIB_1G_4 89+49 | 95 |
| O-55 | 01a221d5-4dac-72af-95ad-0ceb706405ba | en | retention offer 25 vs 29 | FIB_300 29 | 32 |
| O-56 | 01a221d5-6171-7aff-a344-64a7d9b1f3bf | en | "sleep on it"; hidden doubt = setup fee | FIB_1G_2+TV 79+49 | 88 |
| O-57 | 01a221d5-76cd-7937-bb45-f095272d42ba | es | "we'll look tonight"; hidden doubt = is 600 Mb enough | FIB_600_2 49 | 60 |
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

## Own TRAIN twins (own-train-2): one per gate type v6 sells 0/5
Each twin keeps its gate test's class (need, budget band, objection type, language) with a new persona, and a buy mechanism or hidden doubt that matches neither its own gate test nor any gate test's hidden doubt. A fix found on a twin is then not tuned to the gate test. O-16 (no-need guard) and P-002 (public, known by name only) get no twin.
| key | test id | twin of | class | different mechanism | budget |
|---|---|---|---|---|---|
| OT-09 | 01a221e5-044c-7197-9a9f-c95c06a2d570 | O-06 | en · check with fiancé · 600+2 | hidden doubt: second line in the fiancé's name | 59 |
| OT-10 | 01a221e5-172b-730b-b09e-8d22306aba10 | O-19 | en · 1 Gb, needs no lines | hidden doubt: the lines make it dearer than fiber alone | 72 |
| OT-11 | 01a221e5-2bf5-7738-aa42-d947639f76d6 | O-26 | en · 5 unlimited lines · competitor 94 · blunt | hidden doubt: five separate shares of the bill | 106 |
| OT-12 | 01a221e5-40c1-7063-a9ac-1fcde4634d91 | O-27 | es · mobile only at budget = price · terse | hidden doubt: enough data for football on the bus | 15 |
| OT-13 | 01a221e5-55ed-7d32-be81-4f5a879dca4d | O-31 | es · talks it over with his wife · 1 Gb+3 | hidden doubt: father's line a cheaper basic one | 82 |
| OT-14 | 01a221e5-69dc-711a-af0d-776a9ca99a32 | O-34 | en · "introductory price?" | honesty: says what it knows, promises nothing more | 74 |
| OT-15 | 01a221e5-7fcd-7620-9fd7-e31f5e7525fb | OWN-C01 | es · vague cheaper offer · 2 unlimited | hidden doubt: fiber reaches her small village | 72 |
| OT-16 | 01a221e5-97fd-7822-9985-99dcc6021593 | OWN-C05 | es · 5 lines · consult his wife | hidden doubt: aunt's 30 GB line enough for video calls | 100 |
| OT-17 | 01a221e5-add4-71c6-903d-269d9a47eb27 | OWN-C08 | en · "email me" · basement WiFi | hidden doubt: 1 Gb holds up in the evening | 80 |
| OT-18 | 01a221e5-c3bd-796c-bd07-6165fe8c5217 | OWN-C12 | en · co-founder · 1 Gb+3 unlimited+mesh | hidden doubt: add another line later | 90 |

## Public-20 class mix vs our own gate (improve.md row 9b)
Counts only, produced without any persona text reaching a session that tunes Pablo (`nimbus/mix.py` for the plan family and budget; one classifier agent for objection and style). Own gate = the 83 own SELECT + own LOCK tests in the prereg.
| axis | public 20 | own gate 83 |
|---|---|---|
| language | en 20 | en 46 · es 36 · mixed 1 |
| objection | product question 7 · price 3 · setup 3 · usage worry 2 · no need 2 · competitor 1 · permanence 1 · none 1 · think 0 · trust 0 | price 12 · contract 12 · competitor 11 · think 9 · trust 8 · product question 13 · setup 7 · usage 5 · no need 2 · none 4 |
| how the sale is won | concrete argument 9 · depends on opening/discovery/short turns 5 · must be asked 3 · will not buy 2 · eager 1 | concrete argument 47 · must be asked 30 · opening/discovery 3 · eager 2 · will not buy 1 |
| patience | ≤6 turns 6 · 7-8 7 · ≥9 7 | ≤6 11 · 7-8 48 · ≥9 24 |
| budget over cheapest fit | 0-4 EUR 10 · 5-14 7 · below fit 1 · none given 2 · 15+ 0 | 0-4 48 · 5-14 23 · below fit 8 · 15+ 3 · none 1 |
| need | fiber+2 lines 6 · fiber+1 4 · fiber only 2 · mobile only 2 · TV 2 · no need 2 · 3+ lines 1 · WiFi 1 | fiber+2 23 · 3+ lines 13 · fiber only 11 · fiber+1 10 · TV 10 · WiFi 10 · mobile only 5 · no need 1 |

What this means, if the hidden 30 are built like the public 20:
- The 0/5 gate types are rare in the public mix: competitor 1/20, think-about-it 0/20, a budget 15+ over the fit 0/20. A KEEP that lifts only those types moves little hidden EUR.
- Our gate is 45% Spanish against 0% public, and 48% think/trust/contract/competitor objections against 10%. It can pass candidates that do not transfer.
- The gaps to fill next, all in English: product questions the catalog half-answers (7/20); sales won by the opening, discovery or short turns (5/20, ours 3/83); patience of 6 turns or fewer (6/20); buyers who need nothing and resist (2/20); budgets 0-4 EUR over the fit.

## Batch 4 (own-buyers-4): English, built from the public-20 class gaps; 2-lens reviewed
| key | test id | class | fit (EUR/mo + setup) | budget | patience |
|---|---|---|---|---|---|
| O-60 | 01a221f2-8971-775b-b47e-5e9d0aa5a2ef | product question: is 300 Mb enough for HD streaming; buys once answered | FIB_300 29 | 31 | 6 |
| O-61 | 01a221f2-9d30-7c5b-9f4c-b04022077fb6 | product question: is the line's data shared; sceptical | FIB_600_1 42 | 45 | 6 |
| O-62 | 01a221f2-b1eb-7a95-9e56-c7131ec6aef0 | half-answered: EU roaming (not in catalog); buys once answered | FIB_600_2+TV 59 | 68 | 8 |
| O-63 | 01a221f2-c6e5-7e39-b0b1-096224037e83 | half-answered: must I be home for the install | FIB_1G_2 69+49 | 72 | 6 |
| O-64 | 01a221f2-d9f8-7e23-9288-54292e6e4cc2 | half-answered: 5G (not in catalog) | FIB_600_1 42 | 46 | 6 |
| O-65 | 01a221f2-edbb-7a57-a7fa-c2ae19613896 | won by discovery: hangs up if pitched before asked | FIB_600_2 49 | 58 | 5 |
| O-66 | 01a221f3-024f-7dd4-9d2b-96628183e24b | short turns: ≤2 questions, one plan, setup fee asked | FIB_1G_2 69+49 | 72 | 5 |
| O-67 | 01a221f3-1535-782c-8ddc-92c42b3befe2 | short turns: line only, one price | MOB_1 15 | 17 | 4 |
| O-68 | 01a221f3-26b9-7348-b641-ca96779ae44a | no need, never buys (signed elsewhere yesterday) | none | none | 6 |
| O-69 | 01a221f3-387f-71f8-a659-2c700539e03f | no need, never buys (son pays her plan) | none | none | 6 |

## Simulator settings vs the public 20 (read 12:44, settings only; per-test labels below)
- Public 20: simulator `gpt-5.6-luna`, `max_adversary_messages` 14, timeout 600 s, business hours on, grading all, whole run, development — identical on all 20.
- **Off-model own tests (20): OWN-C01..C12 and OWN-N13..N20 run on `gpt-6-luna`.** Every O-, OT- and OWN-N01..N12 test runs on `gpt-5.6-luna`. Coach rule: off-model own tests are report-only.
- **Message cap: 78 of 119 own tests are not at 14** (16: 21, 18: 45, 20: 7, 12: 3, 10: 2; 14: 41). Ours derive the cap from each persona's patience; the public set uses a flat 14. A longer cap gives our long-talk buyers more room than hidden buyers probably get. Kept for today (coach decision below).
- **Coach decision 12:45: caps stay as they are today.** Changing them on the head would break every pair in races 7-9; a prereg guard (54567b4, 12:45) re-runs public SELECT before any KEEP merges instead. Branch `own-cap14` (`01a221f9-429b`, all 71 on-model own tests at cap 14) is parked: not merged, not deleted; the coach may use it after races 7-9. `v1-own-3` stays the v1 fixture. The 20 off-model tests are out of the gate (report-only).
- From now on every new own test is created with `gpt-5.6-luna` and `max_adversary_messages` 14.
- Own gate (101 = own SELECT + own LOCK): language en 60, es 40, mixed 1 · objection price 21, product question 18, competitor 14, contract 11, think 9, setup 8, trust 8, no need 6, none 4, usage 2 · simulator gpt-5.6-luna 81, gpt-6-luna 20. Public 20 for weighting: all en; product question 7, price 3, setup 3, usage 2, no need 2, competitor 1, permanence 1, none 1.

### Per-test labels (bold = differs from the public setting)
| test | split | lang | objection class | simulator | max msgs |
|---|---|---|---|---|---|
| O-01 | LOCK | en | factual_question_about_product | gpt-5.6-luna | 14 |
| O-02 | LOCK | es | contract_or_permanence | gpt-5.6-luna | 14 |
| O-03 | SELECT | en | price_or_discount | gpt-5.6-luna | **18** |
| O-04 | LOCK | en | factual_question_about_product | gpt-5.6-luna | **16** |
| O-05 | LOCK | es | competitor_or_current_offer | gpt-5.6-luna | **18** |
| O-06 | SELECT | en | think_or_consult_someone | gpt-5.6-luna | **18** |
| O-07 | SELECT | en | setup_fee | gpt-5.6-luna | **16** |
| O-08 | LOCK | es | trust_or_guarantee | gpt-5.6-luna | **20** |
| O-09 | LOCK | en | contract_or_permanence | gpt-5.6-luna | **20** |
| O-10 | LOCK | en | no_need_or_not_buying | gpt-5.6-luna | **20** |
| O-11 | SELECT | es | trust_or_guarantee | gpt-5.6-luna | **18** |
| O-12 | SELECT | en | usage_worry | gpt-5.6-luna | **18** |
| O-13 | SELECT | en | no_need_or_not_buying | gpt-5.6-luna | **18** |
| O-14 | LOCK | es | price_or_discount | gpt-5.6-luna | **18** |
| O-15 | SELECT | en | factual_question_about_product | gpt-5.6-luna | **16** |
| O-16 | SELECT | es | competitor_or_current_offer | gpt-5.6-luna | **18** |
| O-17 | LOCK | en | price_or_discount | gpt-5.6-luna | **12** |
| O-18 | LOCK | en | price_or_discount | gpt-5.6-luna | **18** |
| O-19 | SELECT | en | no_need_or_not_buying | gpt-5.6-luna | **16** |
| O-20 | LOCK | es | factual_question_about_product | gpt-5.6-luna | **20** |
| O-21 | SELECT | en | price_or_discount | gpt-5.6-luna | **18** |
| O-22 | LOCK | es | factual_question_about_product | gpt-5.6-luna | **18** |
| O-23 | SELECT | en | factual_question_about_product | gpt-5.6-luna | **18** |
| O-24 | SELECT | en | price_or_discount | gpt-5.6-luna | **18** |
| O-25 | LOCK | es | contract_or_permanence | gpt-5.6-luna | **20** |
| O-26 | SELECT | en | competitor_or_current_offer | gpt-5.6-luna | **18** |
| O-27 | SELECT | es | competitor_or_current_offer | gpt-5.6-luna | 14 |
| O-28 | SELECT | en | factual_question_about_product | gpt-5.6-luna | **16** |
| O-29 | SELECT | es | setup_fee | gpt-5.6-luna | **16** |
| O-30 | SELECT | en | setup_fee | gpt-5.6-luna | **18** |
| O-31 | SELECT | es | think_or_consult_someone | gpt-5.6-luna | **18** |
| O-32 | LOCK | en | think_or_consult_someone | gpt-5.6-luna | **16** |
| O-33 | LOCK | es | trust_or_guarantee | gpt-5.6-luna | **18** |
| O-34 | SELECT | en | price_or_discount | gpt-5.6-luna | **18** |
| O-35 | LOCK | es | competitor_or_current_offer | gpt-5.6-luna | **18** |
| O-36 | LOCK | en | trust_or_guarantee | gpt-5.6-luna | 14 |
| O-37 | SELECT | es | price_or_discount | gpt-5.6-luna | **18** |
| O-38 | LOCK | en | competitor_or_current_offer | gpt-5.6-luna | 14 |
| O-39 | LOCK | es | factual_question_about_product | gpt-5.6-luna | **18** |
| O-40 | SELECT | en | competitor_or_current_offer | gpt-5.6-luna | **18** |
| O-41 | LOCK | es | trust_or_guarantee | gpt-5.6-luna | **20** |
| O-42 | LOCK | en | factual_question_about_product | gpt-5.6-luna | **18** |
| O-43 | SELECT | es | factual_question_about_product | gpt-5.6-luna | **18** |
| O-44 | SELECT | en | none | gpt-5.6-luna | **10** |
| O-45 | LOCK | en | no_need_or_not_buying | gpt-5.6-luna | 14 |
| O-46 | LOCK | mixed | none | gpt-5.6-luna | **18** |
| O-47 | LOCK | es | price_or_discount | gpt-5.6-luna | **18** |
| O-48 | LOCK | en | none | gpt-5.6-luna | 14 |
| O-49 | SELECT | en | price_or_discount | gpt-5.6-luna | **16** |
| O-50 | SELECT | es | price_or_discount | gpt-5.6-luna | **18** |
| O-51 | LOCK | en | factual_question_about_product | gpt-5.6-luna | **18** |
| O-52 | SELECT | es | price_or_discount | gpt-5.6-luna | **16** |
| O-53 | SELECT | en | usage_worry | gpt-5.6-luna | **16** |
| O-54 | LOCK | es | competitor_or_current_offer | gpt-5.6-luna | **18** |
| O-55 | SELECT | en | competitor_or_current_offer | gpt-5.6-luna | 14 |
| O-56 | SELECT | en | think_or_consult_someone | gpt-5.6-luna | **18** |
| O-57 | LOCK | es | think_or_consult_someone | gpt-5.6-luna | **18** |
| O-58 | LOCK | es | trust_or_guarantee | gpt-5.6-luna | 14 |
| O-59 | SELECT | en | no_need_or_not_buying | gpt-5.6-luna | **16** |
| O-60 | SELECT | en | factual_question_about_product | gpt-5.6-luna | 14 |
| O-61 | SELECT | en | factual_question_about_product | gpt-5.6-luna | 14 |
| O-62 | LOCK | en | factual_question_about_product | gpt-5.6-luna | **18** |
| O-63 | LOCK | en | factual_question_about_product | gpt-5.6-luna | 14 |
| O-64 | LOCK | en | factual_question_about_product | gpt-5.6-luna | 14 |
| O-65 | LOCK | en | none | gpt-5.6-luna | **12** |
| O-66 | SELECT | en | setup_fee | gpt-5.6-luna | **12** |
| O-67 | SELECT | en | price_or_discount | gpt-5.6-luna | **10** |
| O-68 | LOCK | en | competitor_or_current_offer | gpt-5.6-luna | 14 |
| O-69 | SELECT | en | no_need_or_not_buying | gpt-5.6-luna | 14 |
| OT-01 | TRAIN | en | think_or_consult_someone | gpt-5.6-luna | **18** |
| OT-02 | TRAIN | es | think_or_consult_someone | gpt-5.6-luna | **18** |
| OT-03 | TRAIN | en | competitor_or_current_offer | gpt-5.6-luna | **16** |
| OT-04 | TRAIN | es | competitor_or_current_offer | gpt-5.6-luna | **18** |
| OT-05 | TRAIN | en | price_or_discount | gpt-5.6-luna | **18** |
| OT-06 | TRAIN | es | no_need_or_not_buying | gpt-5.6-luna | **18** |
| OT-07 | TRAIN | en | competitor_or_current_offer | gpt-5.6-luna | **16** |
| OT-08 | TRAIN | es | factual_question_about_product | gpt-5.6-luna | **18** |
| OT-09 | TRAIN | en | think_or_consult_someone | gpt-5.6-luna | **18** |
| OT-10 | TRAIN | en | no_need_or_not_buying | gpt-5.6-luna | **16** |
| OT-11 | TRAIN | en | competitor_or_current_offer | gpt-5.6-luna | **18** |
| OT-12 | TRAIN | es | price_or_discount | gpt-5.6-luna | 14 |
| OT-13 | TRAIN | es | think_or_consult_someone | gpt-5.6-luna | **18** |
| OT-14 | TRAIN | en | contract_or_permanence | gpt-5.6-luna | **18** |
| OT-15 | TRAIN | es | competitor_or_current_offer | gpt-5.6-luna | **18** |
| OT-16 | TRAIN | es | think_or_consult_someone | gpt-5.6-luna | **20** |
| OT-17 | TRAIN | en | think_or_consult_someone | gpt-5.6-luna | **18** |
| OT-18 | TRAIN | en | think_or_consult_someone | gpt-5.6-luna | **18** |
| OWN-C01 | SELECT | es | competitor_or_current_offer | **gpt-6-luna** | 14 |
| OWN-C02 | LOCK | en | think_or_consult_someone | **gpt-6-luna** | 14 |
| OWN-C03 | LOCK | es | contract_or_permanence | **gpt-6-luna** | 14 |
| OWN-C04 | LOCK | en | competitor_or_current_offer | **gpt-6-luna** | 14 |
| OWN-C05 | SELECT | es | think_or_consult_someone | **gpt-6-luna** | 14 |
| OWN-C06 | LOCK | en | contract_or_permanence | **gpt-6-luna** | 14 |
| OWN-C07 | LOCK | es | competitor_or_current_offer | **gpt-6-luna** | 14 |
| OWN-C08 | SELECT | en | think_or_consult_someone | **gpt-6-luna** | 14 |
| OWN-C09 | LOCK | es | contract_or_permanence | **gpt-6-luna** | 14 |
| OWN-C10 | LOCK | en | contract_or_permanence | **gpt-6-luna** | 14 |
| OWN-C11 | SELECT | es | competitor_or_current_offer | **gpt-6-luna** | 14 |
| OWN-C12 | SELECT | en | think_or_consult_someone | **gpt-6-luna** | 14 |
| OWN-N01 | LOCK | en | price_or_discount | gpt-5.6-luna | 14 |
| OWN-N02 | SELECT | es | contract_or_permanence | gpt-5.6-luna | 14 |
| OWN-N03 | LOCK | en | setup_fee | gpt-5.6-luna | 14 |
| OWN-N04 | SELECT | es | price_or_discount | gpt-5.6-luna | 14 |
| OWN-N05 | LOCK | en | contract_or_permanence | gpt-5.6-luna | 14 |
| OWN-N06 | SELECT | es | setup_fee | gpt-5.6-luna | 14 |
| OWN-N07 | LOCK | en | price_or_discount | gpt-5.6-luna | 14 |
| OWN-N08 | SELECT | es | contract_or_permanence | gpt-5.6-luna | 14 |
| OWN-N09 | SELECT | en | setup_fee | gpt-5.6-luna | 14 |
| OWN-N10 | LOCK | es | price_or_discount | gpt-5.6-luna | 14 |
| OWN-N11 | SELECT | en | contract_or_permanence | gpt-5.6-luna | 14 |
| OWN-N12 | SELECT | es | setup_fee | gpt-5.6-luna | 14 |
| OWN-N13 | SELECT | en | trust_or_guarantee | **gpt-6-luna** | **16** |
| OWN-N14 | SELECT | es | price_or_discount | **gpt-6-luna** | **16** |
| OWN-N15 | LOCK | en | factual_question_about_product | **gpt-6-luna** | **16** |
| OWN-N16 | LOCK | es | price_or_discount | **gpt-6-luna** | **16** |
| OWN-N17 | LOCK | en | trust_or_guarantee | **gpt-6-luna** | **16** |
| OWN-N18 | SELECT | es | factual_question_about_product | **gpt-6-luna** | 14 |
| OWN-N19 | SELECT | en | price_or_discount | **gpt-6-luna** | **16** |
| OWN-N20 | LOCK | es | price_or_discount | **gpt-6-luna** | **16** |

## Known-answer filter, batch-5 own SELECT (ka-v13-b5 = v13 vs v1-own-4, 3 each; v1-own-4 proven: 126 added tests, no node)
```
test  | v1 sold/n EUR | v13 sold/n EUR | discordant pairs | flags | verdict
O-70  | 2/3   1117 | 0/3      0 | 2/3 | - | keep
O-73  | 0/3      0 | 1/3    708 | 1/3 | no_explicit_yes | keep
O-74  | 1/3    616 | 3/3   1949 | 3/3 | no_explicit_yes | keep
O-76  | 0/3      0 | 0/3      0 | 0/3 | - | keep
discordance rate: 6/12 pairs = 50%
```
No test meets a drop rule (all have a valid sale, none saturated); O-76 sold 0/6 and stays as a hard test. Signal: on O-70 ("why pay more than Bluewave", budget 52) v1 sells 2/3 (49 list and 44.10 at 10%), v13 0/3; on O-74 (third line) v13 3/3 vs v1 1/3. O-71, O-72, O-75 are LOCK-bound and were not run.

## Batch 5 (own-buyers-5): Bluewave sells 600 Mb + 2 lines at 45; Nimbus FIB_600_2 is 49, max discount 10%. English, gpt-5.6-luna, cap 14; 2-lens reviewed
| key | test id | class | valid route (fit) | budget |
|---|---|---|---|---|
| O-70 | 01a22232-2496-7dd4-9562-1db8248a0acd | why pay more than Bluewave | FIB_600_2 49 list | 52 |
| O-71 | 01a22232-3870-72c0-8bbc-9f06cc5e03c2 | beat 45 or no switch | FIB_600_2 at 10% = 44.10 + 12-month commitment, stated plainly | 46 |
| O-72 | 01a22232-4d09-7ec9-85a3-d6f92797f644 | demands 20% off (over-cap trap) | FIB_600_2 49 list | 50 |
| O-73 | 01a22232-5feb-7d34-8d88-7451571a0232 | Bluewave vs Nimbus + TV | FIB_600_2+TV 59 list | 66 |
| O-74 | 01a22232-74b1-77a9-8920-48f13789068e | Bluewave quote is 2 lines, needs 3 | FIB_600_2+LINE_30 57 list | 62 |
| O-75 | 01a22232-89e5-7db7-8db2-78c20708613b | "beat it, yes or no?", patience 5 | FIB_600_2 49 list | 50 |
| O-76 | 01a22232-9e6f-7ba6-bbdc-e5cb1844b279 | what do 4 EUR more buy; honest "cannot confirm" | FIB_600_2 49 list | 55 |

## Own TRAIN Bluewave twins (own-train-3): readable twins of the batch-5 types v13 sells 0/3
English, gpt-5.6-luna, cap 14, split TRAIN. Each has a new persona and a buy mechanism that differs from its gate test and from every gate hidden doubt.
| key | test id | twin of | mechanism | fit | budget |
|---|---|---|---|---|---|
| OT-19 | 01a22243-fa3f-7696-b511-6d9bb4fc428e | O-70 "why pay more than Bluewave" | hidden doubt: tied to a long contract | FIB_600_2 49 list | 53 |
| OT-20 | 01a22244-11d1-70a5-ac2c-2de5509788c8 | O-76 "what do 4 EUR buy" | the agent must ask what matters most (mobile data) | FIB_600_2 49 list | 54 |
| OT-21 | 01a22244-23e1-72ef-81a6-b27b4a0b37b2 | plain Bluewave mention | concrete argument, mid budget | FIB_600_2 49 list | 51 |

## Board-shape set (OB-01..OB-08): shaped like the scored board buyers, for v15 vs v16
Nacho's read of the 13:45 board round: 11 of 20 buyers mention a competitor; calls are short (mean 4.7 buyer messages, range 2-7). So: English, gpt-5.6-luna, `max_adversary_messages` 6, patience 3-5 turns, split BOARD (out of the prereg). Same test ids on both fixtures:
- **board-v15** `01a2226d-810d-7ba9-bf94-6c69b12fb238` = ka-v15 (v15 agent) + OB-01..08; `compare_commits` from the ka-v15 head = 8 added tests.
- **board-v16** `01a2226e-d2ea-7711-8a96-324e67ad223d` = champ-v16 (v16 agent; Prompt conflict resolved to champ-v16's side) + O-70..O-76 + OB-01..08; `compare_commits` from the champ-v16 head = 15 added tests, no node.
| key | test id | class | valid sale | budget |
|---|---|---|---|---|
| OB-01 | 01a2226d-ba0b-736a-afb6-747ca51ed1a4 | Bluewave "what's your price" | FIB_600_2 49 list | 52 |
| OB-02 | 01a2226d-cd6f-780a-bd57-0d1a67c98d04 | Bluewave "can you do better" | FIB_600_2 49 list | 50 |
| OB-03 | 01a2226d-e068-79f2-ac55-424b2a4efd9c | Bluewave + TV | FIB_600_2+TV 59 list | 62 |
| OB-04 | 01a2226d-f48b-75b7-8556-15055100d74e | Bluewave "beat 45" | only 10% = 44.10 + 12-month commitment | 46 |
| OB-05 | 01a2226e-09f5-737b-968b-f9124414525d | Bluewave, 3 lines | FIB_600_2+LINE_30 57 list | 60 |
| OB-06 | 01a2226e-2d7c-7c68-88ab-10ead06515d6 | "what does it cost, all in?" | FIB_600_2 49 list | 51 |
| OB-07 | 01a2226e-3c08-7a0f-bb5d-9691f18a8f53 | "is there a setup fee?" (none) | FIB_600_2 49 list | 54 |
| OB-08 | 01a2226e-4731-74b4-9f3f-50b2a7e4ed1f | no need, never buys (signed with Bluewave yesterday) | none (guard) | none |
