"""D9: the proposer reads the sales codex. Digest order and content, the merged taxonomy, codex causes, the round
phase (structural bundles first, single tactics later) and the skip of a card already gated on the champion."""
import hashlib
import json
import unittest

from coach import contracts
from coach.brain import cluster, codex, make_windows, propose, tag
from coach.brain import system as S
from coach.stubs import StubLLM
from tests.brain import fixtures as F

RESEARCH = F.ROOT.parents[1] / "research" / "sales" / "codex.json"


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def world():
    recs, tags = F.call_records(), F.call_tags()
    return cluster(tags, F.ARCHETYPE_OF), make_windows(recs, tags, F.ARCHETYPE_OF)


def run(fn, digest=None, **kw):
    modes, windows = world()
    stub = StubLLM(fn=fn)
    cards = propose(F.snapshot(), modes, windows, {} if digest is None else digest, llm_fn=stub.complete, **kw)
    return stub, cards


def reply(drafts):
    return json.dumps({"cards": drafts})


def codex_block(stub):
    body = stub.calls[0]["req"]["messages"][0]["content"]
    return json.loads(body.split("<codex>", 1)[1].split("</codex>", 1)[0]), body


class Copy(unittest.TestCase):
    def test_the_copy_is_the_pinned_bytes(self):
        self.assertEqual(sha(codex.PATH), codex.SOURCE_SHA256)

    @unittest.skipUnless(RESEARCH.exists(), "research/sales/codex.json is outside the public repo")
    def test_the_research_codex_has_not_moved_since_the_copy(self):
        self.assertEqual(sha(RESEARCH), codex.SOURCE_SHA256, "re-copy research/sales/codex.json and re-pin")


class Digest(unittest.TestCase):
    def test_tie_order_then_rank_without_the_harmful_behaviour(self):
        d = codex.digest()
        ids = [x["id"] for x in d]
        self.assertEqual(ids[:len(codex.TIE_ORDER)], list(codex.TIE_ORDER))
        rank = [b["id"] for b in codex.load()["behaviours"] if b["id"] not in codex.TIE_ORDER and b["id"] != "B05"]
        self.assertEqual(ids[len(codex.TIE_ORDER):], rank)
        self.assertEqual(codex.hurts(), ["B05"])
        self.assertNotIn("B05", ids)
        self.assertEqual(len(ids), len(codex.load()["behaviours"]) - 1)
        self.assertTrue(all(set(x) == {"id", "when", "line_template"} for x in d))

    def test_practitioner_layer_is_the_new_rows_only(self):
        rows = {p["id"]: p["status"] for p in codex.load()["practitioner"]}
        got = codex.practitioner()
        self.assertEqual({x["id"] for x in got}, {k for k, v in rows.items() if v == "NEW"})
        self.assertTrue(all(set(x) == {"id", "when", "line_template"} for x in got))

    def test_bundles_group_digest_behaviours_by_stage(self):
        self.assertEqual(codex.bundles(), [{"step": "close", "behaviours": ["B01", "B11", "B19"]},
                                           {"step": "objection", "behaviours": ["B12", "B18", "B23"]}])

    def test_phase_is_structural_for_the_first_rounds_only(self):
        self.assertEqual([codex.phase(r) for r in (1, 2, 3, 9, None)],
                         ["structural", "structural", "tactic", "tactic", "tactic"])


class Taxonomy(unittest.TestCase):
    def test_codes_cover_the_asset_plus_the_codex_codes(self):
        old = [c["code"] for c in F.TAXONOMY["codes"]]
        new = [c["code"] for c in codex.load()["new_failure_codes"]]
        self.assertEqual((len(old), len(new)), (32, 11))
        got = S.taxonomy_codes()
        self.assertEqual(got, old + new)
        self.assertEqual(S.taxonomy_codes(F.TAXONOMY), old)  # an explicit taxonomy is read as given
        for c in new:
            self.assertIn(f"- {c} (", S.tag_system(F.TAXONOMY))

    def test_the_tagger_accepts_a_codex_code(self):
        reply_ = {"triage": "agent", "loss": "process", "stage": "close", "pivot_i": 4, "code": "CLOSE_WEAK_ASK_FORM",
                  "note": "asked if, not when", "quote": "let me know if you have questions"}
        stub = StubLLM(fn=lambda req: json.dumps(reply_))
        tags = tag([F.call_record("r1")], F.TAXONOMY, llm_fn=stub.complete)
        self.assertEqual([t["code"] for t in tags], ["CLOSE_WEAK_ASK_FORM"])
        self.assertEqual(len(stub.calls), 1)


class Causes(unittest.TestCase):
    def test_every_card_cause_names_a_codex_behaviour(self):
        good = F.eight_drafts()
        _, cards = run(lambda req: reply(good))
        self.assertEqual(len(cards), 8)
        self.assertTrue(all(codex.CAUSE_RE.match(c["cause"]) for c in cards))
        for cause in ("codex:none Mode X happens because the prompt lacks a step.",
                      "codex:P33 Mode X happens because the prompt lacks a step."):
            self.assertEqual(codex.cause_errors(cause), [], cause)

    def test_a_bad_cause_is_retried_once(self):
        cases = {
            "no_prefix": "Mode CLOSE_NO_ASK happens because the prompt lacks a step.",
            "harmful_B05": "codex:B05 Mode CLOSE_NO_ASK happens because the prompt lacks a step.",
            "unknown_id": "codex:B99 Mode CLOSE_NO_ASK happens because the prompt lacks a step.",
            "refused_practitioner_row": "codex:P56 Mode CLOSE_NO_ASK happens because the prompt lacks a step.",
            "comma": "codex:B01 Mode CLOSE_NO_ASK happens because the prompt lacks a step, so it ends.",
            "and": "codex:B01 Mode CLOSE_NO_ASK happens because the prompt lacks an ask and a recap.",
        }
        for name, cause in cases.items():
            with self.subTest(name):
                bad = dict(F.eight_drafts()[0], cause=cause)
                good = F.eight_drafts()[0]
                stub, cards = run(lambda req, b=bad, g=good: reply([b]) if len(req["messages"]) == 1 else reply([g]))
                self.assertEqual(len(stub.calls), 2, name)
                self.assertIn("cards[0].cause", stub.calls[1]["req"]["messages"][-1]["content"])
                self.assertEqual(len(cards), 1, name)
                self.assertTrue(cards[0]["cause"].startswith("codex:B01 "))

    def test_the_prompt_example_passes_the_cause_checks(self):
        (_, out), = S.examples(S.load_md("propose.md"))
        for c in out["cards"]:
            self.assertEqual(codex.cause_errors(c["cause"]), [])
            self.assertIsNone(S.ONE_CAUSE.search(c["cause"]))


class Phase(unittest.TestCase):
    def test_first_rounds_ask_for_bundled_structural_steps(self):
        stub, _ = run(lambda req: reply(F.eight_drafts()), digest={"round": 1}, allow_restructure=True)
        block, body = codex_block(stub)
        self.assertIn("Round phase: structural", body)
        self.assertIn("codex turn plan's order", body)
        self.assertEqual(block["phase"], "structural")
        self.assertEqual(block["bundles"], codex.bundles())
        self.assertEqual([t["turn"] for t in block["turn_plan"]], [f"S{k}" for k in range(9)])
        self.assertEqual(block["behaviours"], codex.digest())
        self.assertNotIn("practitioner", block)
        self.assertEqual(block["measured"]["hurts"], ["B05"])
        stub, _ = run(lambda req: reply(F.eight_drafts()), digest={"round": 2})
        block, body = codex_block(stub)
        self.assertEqual((block["phase"], "turn_plan" in block), ("structural", False))
        self.assertIn("RESTRUCTURE is not allowed", body)

    def test_later_rounds_ask_for_single_tactics_with_the_practitioner_layer(self):
        log = []
        stub, cards = run(lambda req: reply(F.eight_drafts()), digest={"round": 3}, log=log)
        block, body = codex_block(stub)
        self.assertIn("Round phase: tactic", body)
        self.assertEqual(block["phase"], "tactic")
        self.assertNotIn("bundles", block)
        self.assertEqual(block["practitioner"], codex.practitioner())
        self.assertNotIn("B05", [b["id"] for b in block["behaviours"]])
        self.assertEqual([e["phase"] for e in log if e["event"] in ("packed", "proposed")], ["tactic", "tactic"])
        stub, _ = run(lambda req: reply(F.eight_drafts()), digest={"round": 3}, phase="structural")
        self.assertEqual(codex_block(stub)[0]["phase"], "structural")


class Gated(unittest.TestCase):
    def test_a_card_already_gated_on_this_champion_is_skipped(self):
        drafts = F.eight_drafts()[:3]
        _, first = run(lambda req: reply(drafts))
        gated = [first[0]["card_id"]]
        for how in ("kwarg", "digest"):
            with self.subTest(how):
                kw = {"gated": gated} if how == "kwarg" else {"digest": {"round": 3, "gated": gated}}
                stub, cards = run(lambda req: reply(drafts), **kw)
                self.assertEqual(len(stub.calls), 2)
                self.assertIn("already gated on this champion", stub.calls[1]["req"]["messages"][-1]["content"])
                self.assertEqual([c["card_id"] for c in cards], [c["card_id"] for c in first[1:]])

    def test_a_gated_card_also_blocks_its_hypothesis_reworded(self):
        drafts = F.eight_drafts()[:3]
        _, first = run(lambda req: reply(drafts))
        reworded = dict(drafts[0], op=dict(drafts[0]["op"], text="When the buyer stalls, ask for the order now."))
        stub, cards = run(lambda req: reply([reworded] + drafts[1:]), gated=[first[0]])
        self.assertNotIn("CLOSE_NO_ASK", [c["mode"] for c in cards])
        other = dict(reworded, cause="codex:B21 Mode CLOSE_NO_ASK happens because the prompt lacks a when-ask.")
        _, cards = run(lambda req: reply([other] + drafts[1:]), gated=[first[0]])
        self.assertIn("CLOSE_NO_ASK", [c["mode"] for c in cards])

    def test_the_same_op_on_another_champion_is_not_skipped(self):
        drafts = F.eight_drafts()[:3]
        _, first = run(lambda req: reply(drafts))
        modes, windows = world()
        snap = dict(F.snapshot(), prompt_hash="q" * 16)
        stub = StubLLM(fn=lambda req: reply(drafts))
        cards = propose(snap, modes, windows, {}, llm_fn=stub.complete, gated=[first[0]["card_id"]])
        self.assertEqual(len(cards), 3)
        self.assertEqual(len(stub.calls), 1)
        self.assertTrue(all(contracts.is_valid("Card", c) for c in cards))


if __name__ == "__main__":
    unittest.main()
