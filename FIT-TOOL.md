# recommend_plan · HappyRobot branch `carlos-fit-tool`

Branch `carlos-fit-tool` (id 01a22235-7e7f-7da8-9475-7e5dcbff0e9b), rebased at 14:29 onto ka-v15 (branch 01a2224a-3489, head 01a2224a-3497-7e48-8bce-1e26ec310f02) with no conflicts, commit 01a22258-b0e8-7eb4-96ad-01a22c1ed86a (replaces 01a22235-7e87, which sat on 01a221f5). Not merged, not deployed, no adversarial run.
`compare_commits` 01a2224a-3497 -> 01a22258-b0e8: tool `recommend_plan` added, node `Recommend plan` (Query Twin with SQL) added, `Prompt` modified. The Prompt entry is the new child tool only: no prompt edit was made, its children are the three original tools plus recommend_plan, and its preview reads as on ka-v15 (the full-text read is forbidden to this user: component.view).

Tool: `recommend_plan(fiber_mb, mobile_lines, unlimited_lines, tv, mesh, monthly_budget)`, silent, sync, result `rows[0]` = `result`, `highest_within_budget`, `cheapest_covering` (each plan_id, plan, extra_ids, list_monthly_fee), `note` ("List fees, not a quote. Call price_quote ... before you say any price.").
Rule: one candidate per catalog plan whose fiber covers the need; spare lines are free; an extra line only when the plan's own lines fall short (at most one LINE_UNL and one LINE_30, because price_quote counts a repeated extra once); TV_PACK and MESH only when asked; a candidate with an extra line is dropped when a plan without it costs the same or less.

Worked examples (catalog rows read 13:49; run on a local copy of those rows, example 2 also on the node itself with test_node):
1. 1 Gb + 1 unlimited line, budget 75 -> ok, FIB_1G_2, no extras, 69 (the FINDINGS 7 case: no LINE_UNL, was 81).
2. 1 Gb + 1 unlimited line, budget 95 -> ok, highest FIB_1G_4 at 89, cheapest FIB_1G_2 at 69; budget 60 -> "no plan covers these needs within budget", cheapest FIB_1G_2 at 69.
3. Fiber 600 + 2 lines, budget 55 (BlueWave) -> ok, FIB_600_2, no extras, 49 (not FIB_600_1 + LINE_30 at 50).
4. Fiber 600 + 1 line, budget 60 -> ok, highest FIB_600_2 at 49 (headroom), cheapest FIB_600_1 at 42; 600 + 3 lines, budget 60 -> FIB_600_2 + LINE_30 at 57.
Also: no budget given -> "budget not given: cheapest covering option only"; 6 lines or 2 Gb -> "no plan covers these needs".

Description (trigger): "Use this tool after the customer has said what they need (fiber speed, how many mobile lines, TV, WiFi mesh) and before you offer or quote any plan; call it again when a need or the budget changes. ..."
Prompt line for the coach to add (update_prompt on a fork of this branch): "Once the customer has said what they need, call recommend_plan, ask their monthly budget once if they have not said it, and offer its highest_within_budget option through price_quote"
Open risks for the race: without that line Pablo may never call it; highest_within_budget upsells to the budget ceiling (1 line -> FIB_1G_4 at 89 on a 95 budget), so a price objection may follow, and cheapest_covering is the fallback; price_quote with an empty discount_pct applies the policy maximum (its SQL coalesces to max_pct), so the quote can come out below the list fee the tool returns.

The 4 conditions: (1) main path web call -> Nimbus sales agent -> Prompt untouched, the tool hangs under the Prompt and its node behind the tool; (2) get_catalog, price_quote, create_order keep names, parameters and nodes, still one create_order; (3) the tool only reads and its note sends Pablo to price_quote, sales still go through create_order at the price_quote price; (4) Twin SQL only (read-only SELECT over catalog and extras, the six parameters bound as query parameters), no outside service.
