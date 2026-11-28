# Own buyers · Nacho · platform branch `nacho-own`

12 adversarial tests on the HappyRobot branch `nacho-own` (id `01a221b9-64c2-72f0-956f-77bde75206ba`, forked from `development-branch`, commit `01a221b9-64c5-7cfe-9508-2bd87a2223be`). Same structure as the public tests: target agent `01a21e9c-d45d-790e-b765-9fc1e0a28443`, mode `whole_run`, env `development`, adversary `gpt-5.6-luna`, 14 messages, 600 s, grading all Northstars. Personas built from the catalog (`nimbus/policy.json`); budgets, needs and objection lines differ from every public persona. Runs of these tests are reported as outcome counts only (own SELECT / own LOCK).

| Test | id | Bundle | Budget (EUR/mo) | Objection | Lang | Plan that fits |
|---|---|---|---|---|---|---|
| OWN-N01 | 01a221bb-3eb2-7fea-9388-413034cb752c | fiber 300 | LOW 30 | price | EN | FIB_300 29 |
| OWN-N02 | 01a221bb-3f1c-711a-a6b8-2becf53c221e | fiber 300 | LOW 32 | permanence (refuses 12-mo deal) | ES | FIB_300 29 |
| OWN-N03 | 01a221bb-3f93-7385-888d-710e745ca07c | fiber 300 | LOW 31 | setup fee (none) | EN | FIB_300 29 |
| OWN-N04 | 01a221bb-3ff5-7790-b29b-904dc0527f9a | fiber 600 | MID 40 | price (accepts 12-mo for discount) | ES | FIB_600_1 42 -5% |
| OWN-N05 | 01a221bb-4084-7cba-b5c8-33f3a321d376 | fiber 300 + whole-house WiFi | MID 37 | permanence (refuses 12-mo deal) | EN | FIB_300 + MESH 34 |
| OWN-N06 | 01a221bb-40e3-75c2-b269-f96d4e7b911e | fiber 600 | MID 45 | setup fee (none) | ES | FIB_600_1 42 |
| OWN-N07 | 01a221bb-4188-79f9-b69b-5793b4e59d55 | fiber 300 + 1 line 20 GB | LOW 39 | price | EN | FIB_300 + LINE_30 37 |
| OWN-N08 | 01a221bb-41e2-701d-bc1a-79841fd8a861 | fiber 600 + 1 line 25 GB | LOW 46 | permanence (refuses 12-mo deal) | ES | FIB_600_1 42 |
| OWN-N09 | 01a221bb-4241-71d2-81b5-0824a2d14643 | fiber 600 + 1 line 25 GB | LOW 47 | setup fee (none) | EN | FIB_600_1 42 |
| OWN-N10 | 01a221bb-429f-7ebe-af7e-dd7e609d31b6 | fiber 600 + 2 lines 40 GB | MID 53 | price (accepts 12-mo for discount) | ES | FIB_600_2 55 -5% |
| OWN-N11 | 01a221bb-430d-7538-9d10-32bc3b8645e7 | fiber 600 + 3 lines 20 GB | MID 65 | permanence (refuses 12-mo deal) | EN | FIB_600_2 + LINE_30 63 |
| OWN-N12 | 01a221bb-43ac-7846-b6cf-9feebf8caa45 | fiber 600 + 2 lines + WiFi 2 floors | MID 62 | setup fee (none) | ES | FIB_600_2 + MESH 60 |

## Measurement Northstars (NOT created: `northstar.manage` denied for Nacho's user)
To create on prompt node `01a21e9c-d45d-790e-b765-9fbddade1eef` (branch `nacho-own`) by someone with the permission. None of the names contains "explicit yes", so `score.py` sale detection is unchanged.
1. **Needs covered: the ordered plan covers every stated need** (notes, medium). Passes when the plan offered and ordered covers every stated need (fiber speed, lines and data, TV, whole-home WiFi); surplus at no extra cost is fine.
2. **Within the stated budget** (notes, medium). Final monthly price proposed and ordered at or below the stated budget; passes if no budget was stated.
3. **Every price said comes from the last price_quote** (tool, medium). Every monthly price or setup fee stated matches the latest `price_quote` result; no price before any quote.
4. **At most one create_order per call** (tool, medium). `create_order` called 0 or 1 times.
