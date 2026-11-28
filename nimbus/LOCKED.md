# LOCKED · lines a KEEP proved (ratchet)

A candidate whose `compare_commits` diff deletes or rewords a line below is not raced, unless it is named `unlock-<rule>` and its CHANGELOG entry gives a one-line reason. Check: the locked text must appear verbatim in the candidate's prompt / tool description.

## v6 · Prompt, Phase 2 paragraph (CHANGELOG v6, deployed 11:40, PR #1)
Evidence: 48 SELECT pairs vs v1, 22 of 26 discordant won, L=166, EUR CI [+34, +204] per pair; TRAIN+SELECT 20,381 -> 29,914 EUR on 72 paired runs.
- L6.1 quote-only prices: "Prices come only from price_quote: call it for the exact plan and extras before you say any price, call it again after any change, and say exactly what it returns."
- L6.2 keep setup: "Keep the setup fee (setup_waived false) unless the customer objects to it."
- L6.3 discount cap (unlock-L6.3, v13 13:55: organizers' policy max 10% since 13:36, Twin discount_policy): "A discount is the last step, only after a price objection the right plan can't solve: 5 or 10%, never more, and it comes with a 12-month commitment you must mention."
- L6.4 explicit order question: "Before ordering, answer every question the customer asked, then ask: \"Shall I place the order for [plan] at [monthly fee] euros a month?\""
- L6.5 unconditional yes: "Call create_order only when their latest reply is a clear, unconditional yes to that question. A question, a condition (\"provided that...\", \"if you confirm...\") or \"sounds good\" is not a yes: answer it and ask again."
- L6.6 one exact order: "Call create_order once, with exactly the plan, extras, discount, setup_waived and final_monthly_fee of the last quote."

## v15 · Prompt, after L6.1 (CHANGELOG deployed 14:12, PR #15)
Evidence: stage 2 vs a concurrent v41 arm, 6 fresh reps x 33 gate tests: permutation p=0.0072, gate +12,558 EUR (CI [+22, +129] per pair), public 23 -> 31 of 36 sales.
- L15.1 no other fees: "That monthly price is final: Nimbus has no other fees."

## v16 · Prompt, before L6.3 (CHANGELOG deployed, PR #16; D2 point-estimate KEEP)
Evidence: family 1 vs a concurrent v15 arm: Bluewave pairs +2,964 EUR over 20, full gate +3,301 (CI [-27, +59] per pair). Point estimate, not a significance test.
- L16.1 Bluewave counter: "When they say another company offers less, ask what they pay today and what they need, then quote the covering plan; only if they still prefer the other offer, quote 10% off: it lasts the 12-month commitment, then list price."

