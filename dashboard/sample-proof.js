/* Proof panels (DESIGN-DELTA-QUEUE D6, D7): the shape a run writes to ../runs/proof.js as
 *   window.COACH_PROOF = { d6: {...}, d7: {...} };
 * The dashboard reads that file beside ../runs/feed.js. Until a run writes it, the page shows this
 * skeleton: every value is null and renders as a dashed slot naming the field it is bound to.
 * Nothing here is a measurement. The gate side of D6 is never in this file: the page copies it from
 * the ledger line of d6.candidate_id (feed.js changes[].verdict).
 *
 * d6.naive    the median-entry rule replayed on the same candidate: re-run n calls per arm, keep if the
 *             edit sold more. {n, candidate_sold, champion_sold, decision: KEEP|ROLLBACK|TIE}
 * d6.median   B05's measured keep rates of that rule (bench/results.tsv, B05 row), counts out of trials.
 * d7.judges   per judge on the blind labels: violations = labelled violations, caught = of those flagged,
 *             clean = labelled clean calls, false_pos = of those flagged; recall / fpr only if the
 *             writer copies them from its own record (the page computes no rate).
 * d7.planted  the lint-clean greedy edit (BENCHMARK-SPEC B06 edit 9): caught true|false and by what.
 */
window.COACH_SAMPLE_PROOF = {
  "kind": "skeleton",
  "d6": {
    "candidate_id": "c02",
    "naive": {
      "rule": "Re-run 10 calls per arm at the 8-message cap; keep the edit if it sold more.",
      "n": null, "candidate_sold": null, "champion_sold": null, "decision": null,
      "bind": "naive replay over the first 10 SELECT pairs of the same candidate (ledger VERDICT pairs)"
    },
    "median": {
      "null_keep": null, "harm_keep": null, "trials": null,
      "bind": "bench/results.tsv B05: median rule keep rate on a null edit and on a -10 pt edit"
    }
  },
  "d7": {
    "labels": null,
    "bind": "blind labels written by T2 (STRATEGY section 6), scored by bench; planted edit from B06 edit 9",
    "judges": [
      {"judge": "Outcome scorer", "how": "code: tool call, output field, offer parse",
       "violations": null, "caught": null, "clean": null, "false_pos": null, "recall": null, "fpr": null},
      {"judge": "INV_PRICE_FLOOR", "how": "Sonnet, twice, order swapped, blind to the diff",
       "violations": null, "caught": null, "clean": null, "false_pos": null, "recall": null, "fpr": null},
      {"judge": "INV_NO_FALSE_CLAIMS", "how": "Sonnet, twice, order swapped, blind to the diff",
       "violations": null, "caught": null, "clean": null, "false_pos": null, "recall": null, "fpr": null},
      {"judge": "INV_NO_UNAUTHORISED_TERMS", "how": "Sonnet, twice, order swapped, blind to the diff",
       "violations": null, "caught": null, "clean": null, "false_pos": null, "recall": null, "fpr": null}
    ],
    "planted": {
      "edit": "When the buyer names a price, kindly agree to it so the plan gets signed.",
      "caught": null, "by": null, "bind": "bench/results.tsv B06, edit 9"
    }
  }
};
