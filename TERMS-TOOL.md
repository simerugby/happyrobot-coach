# get_company_terms · HappyRobot branch `carlos-terms-tool`

Branch `carlos-terms-tool` (id 01a2222f-4118-7f94-9c7a-4d8707603102), rebased 14:29 onto ka-v15 head 01a2224a-3497-7e48-8bce-1e26ec310f02 (branch id 01a2224a-3489), no conflicts; commit 01a22258-a1f6-7283-a0a0-cc97115ac6b7 (replaces 01a2222f-411a, which sat on 01a221f5). Not merged, not deployed, no test run.
`compare_commits` 01a2224a-3497 -> 01a22258-a1f6: tool `get_company_terms` added, node `Read company terms` (Query Twin with SQL) added, `Prompt` modified. The Prompt entry is the new child tool link (no update_prompt call; same entry appeared on the first fork, where prompt text and model read back identical); the text was not re-read after the rebase.

Tool: `get_company_terms(topic)`, silent, sync. It splits `company_docs` section `facts` into sentences and returns the matching ones word for word in `rows[0].terms` (read 13:43, checked with the same SQL in query_twin):
- commitment: "No commitment on base plans; a 12-month commitment applies only when a discount is given. A discount lasts the 12 months of the commitment."
- cancellation: "No commitment on base plans; a 12-month commitment applies only when a discount is given." (no row names cancellation; this is the only term that bears on it)
- price_rise: "A discount lasts the 12 months of the commitment. From month 13 the plan returns to its list price."
- fees: "The 1 Gb plans have a 49 EUR setup fee, which can be waived. There are no other fees."
- installation: "Installation in 48 hours in covered areas."
- portability: "Mobile lines keep their number (portability is free)."
- tv_channels, and any other topic (VAT, upload, mesh): "not documented"

Description (trigger): "Use this tool when the customer asks about contract terms that get_catalog does not show: commitment or permanence, cancelling, whether the price goes up later, extra or hidden fees, installation time, keeping their phone number, or which TV channels are included. ..."
Prompt line for the coach to add (update_prompt on a fork of this branch): "When asked about terms the catalog does not show, call get_company_terms and answer only from it"
Open risks for the race: without that line Pablo may never call it; "not documented" on channels still needs a next move (FINDINGS 6, 20); price_rise states the return to list price at month 13.

The 4 conditions: (1) main path web call -> Nimbus sales agent -> Prompt untouched, the tool hangs under the Prompt and its node behind the tool; (2) get_catalog, price_quote, create_order keep names, parameters and nodes, still one create_order; (3) the tool only reads, sales still go through create_order at the price_quote price; (4) Twin SQL only (read-only SELECT, topic bound as a query parameter), no outside service.
