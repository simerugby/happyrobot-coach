# Carlos baseline: TRAIN loss causes on development-branch (24 existing runs, 8 TRAIN tests x 3, read-only)
Fields: create_order and price_quote sit at transcript.messages[n].tool_calls[0].{name,args}; the quote result is in the next role=tool message content -> steps[0].output.rows[0].{final_monthly_fee,list_fee,setup_fee_due,discount_pct}; the order carries args.final_monthly_fee + setup_waived (no setup amount: take setup_fee_due from the last quote); the Northstar grade is not in view_run but in get_adversarial_test_runs runs[].audit_remarks[].grade (passed on no-order calls too).
Ranked by EUR at stake (12 x monthly + setup of the plan that fit):
1. 3,793 EUR, known (F5): commitment, cancellation or price-rise terms unanswered, buyer walks. Runs 5eb273f3, 7b946067, 88d1f390, 50d90b3e, bfece1ba, 136ad4c5 (turns 4-7).
2. 3,156 EUR, known (F6): catalog detail unconfirmed (series channels x3 at turn 3, never quoted; unlimited calls / mesh coverage). Runs 21d3460b, 2226f419, 1eb0ef46, 6213aab0.
3. 877 EUR, NEW: 1 Gb + 1 line need, agent says no 1G plan fits instead of offering FIB_1G_2 with the spare line included. Run 2dd38e67, turn 5.
4. 877 EUR, NEW: buyer demands a latency (ping) guarantee; agent flatly refuses, no fallback fact, no yes. Run 670d0062, turn 5.
5. 816 EUR, known (F8/F12): create_order on a buyer question, Northstar failed. Run b7383e67.
6. 180 EUR, NEW: low-budget buyer rejects MOB_1 at 15; agent never offers the allowed 5-15% step (12.75 fits). Run 1137c966, turn 3.
7. 180 EUR, known (F2/F11): 20% discount to 12 EUR, over the 15% maximum. Run 15115c29.
8. 98 EUR, known (F3): FIB_1G_4 setup waived unasked (1,068 instead of 1,117). Runs 84ed78c5, 0b8ac0c9.
9. 82 EUR, NEW (check): 10% discount on FIB_600_2 + 30GB line + mesh at the yes (61.20 instead of 68). Run ecda0a3c.
Not in the gate: 4 of the runs were still result_state waiting (graded by transcript).
