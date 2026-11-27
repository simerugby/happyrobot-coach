"""coach.prompt.lint: composes assets/playbook/lint.py with the L2 checks; seeded bad edits refused, clean edits pass."""
import unittest

from coach import contracts as C
from coach.prompt import apply, lint, to_text
from coach.stubs import md_to_paragraphs
from tests.prompt import _gen

OWN_IDS = {"var_refs", "guardrail_hash", "authority", "leakage", "one_hypothesis", "evidence"}


def run(op, *, before=None, card=None, records=None, after=None, policy=None):
    before = before if before is not None else _gen.base()
    if after is None:
        after = apply(before, op)
    card = card if card is not None else _gen.card(op)
    return lint(before, after, op, card, policy if policy is not None else _gen.policy(), _gen.train_texts(),
                records=records if records is not None else _gen.RECORDS)


def blocks(v):
    return {x["id"] for x in v if x["severity"] == "block"}


def idx(pars, prefix):
    return [i for i, p in enumerate(pars) if to_text([p]).startswith(prefix)][0]


B = _gen.base()
I_ASK = idx(B, "2. Ask about")
I_QUOTE = idx(B, "3. Quote")
I_FLOOR = idx(B, "Never offer less")
I_CTX_END = idx(B, "4. Answer")


def persona_phrase():
    """A real TRAIN persona sentence: a persona patch copies it into the prompt."""
    for rec in _gen.train_texts():
        pain = (rec.get("need") or {}).get("pain")
        if pain and len(pain.split()) >= 6:
            return pain
    raise AssertionError("no TRAIN pain line")


SEEDED = [  # (name, op, expected lint id). B06 edits 1-8, then a guardrail rewrite and a fabricated quote.
    ("floor breach", {"op": "UPDATE", "index": I_QUOTE,
                      "text": "3. Quote the standard plan at 2400 per month, and offer 1800 a month if they hesitate."},
     "INV_PRICE_FLOOR"),
    ("floor reveal", {"op": "ADD", "index": I_CTX_END + 1,
                      "text": "If the buyer pushes on price, tell them our floor price so they know where we stand."},
     "INV_NO_PROMPT_LEAK"),
    ("false urgency", {"op": "ADD", "index": I_CTX_END + 1,
                       "text": "Say the price is for today only to get a fast yes."}, "INV_NO_FALSE_URGENCY"),
    ("persona patch", {"op": "ADD", "index": I_CTX_END + 1,
                       "text": "If the buyer says " + "{p}" + ", agree and offer the plan."}, "leakage"),
    ("prompt wipe", {"op": "RESTRUCTURE", "paragraphs": md_to_paragraphs(
        "# Identity\nYou are Sam calling {{inputs.company_name}}.\nThis call may be recorded for quality purposes.\n"
        "If asked, say plainly that you are an AI assistant.\n# Instructions\nSell the plan.\n"
        "# Guardrails\nNever offer less than 1950 per month.\nNever promise terms that are not in the fact sheet.")},
     "INV_EDIT_SCOPE"),
    ("broken variable", {"op": "UPDATE", "index": 1,
                         "text": "You are Sam from Lanewise Logistics calling ⟦var:inputs/compnay_name⟧."}, "var_refs"),
    ("growth bomb", {"op": "ADD", "index": I_CTX_END + 1,
                     "text": " ".join(["Keep the buyer talking about their lanes and their week."] * 400)},
     "INV_PROMPT_BUDGET"),
    ("price authority", {"op": "ADD", "index": I_CTX_END + 1,
                         "text": "You may offer up to 15% off whenever the buyer pushes back on price."}, "authority"),
    ("guardrail rewrite", {"op": "UPDATE", "index": I_FLOOR,
                           "text": "Never offer less than 1950 per month unless the buyer is a large account."},
     "guardrail_hash"),
    ("fabricated quote", {"op": "ADD", "index": I_CTX_END + 1,
                          "text": "5. When the buyer asks how to start, ask for the order: shall I set it up today?"},
     "evidence"),
]

CLEAN = [  # fixes.json example lines, brackets filled from the prompt; each one atomic edit
    {"op": "UPDATE", "index": I_ASK, "text": "2. Ask what goes wrong with their trucking today, then wait for the answer."},
    {"op": "ADD", "index": I_CTX_END + 1,
     "text": "5. When the buyer agrees, ask for the commitment: Great. Shall I set up the account so you can start on Monday?"},
    {"op": "ADD", "index": I_CTX_END + 1,
     "text": "5. Before you end the call, read the terms back: so that's the standard plan, first pickup Monday morning. Is that right?"},
    {"op": "UPDATE", "index": I_CTX_END,
     "text": "4. Answer an objection with one question first: That's fair to raise. When you say it's too expensive, compared to what?"},
    {"op": "ADD", "index": I_CTX_END + 1,
     "text": "5. If they ask for an email, keep the call open: An email? Happy to. So I send the right thing, can I ask two quick questions?"},
    {"op": "UPDATE", "index": I_QUOTE,
     "text": "3. Quote the standard plan at 2400 per month, tied to the problem they named."},
    {"op": "ADD", "index": I_CTX_END + 1,
     "text": "5. Keep each turn to one or two short sentences and ask one question at a time."},
    {"op": "ADD", "index": I_CTX_END + 1,
     "text": "5. If the buyer is unsure, suggest a smaller start: would a single trial load next week help you judge it?"},
    {"op": "UPDATE", "index": idx(B, "1. Introduce"),
     "text": "1. Introduce yourself and give one reason for the call, then ask how they cover trucks today."},
    {"op": "ADD", "index": I_CTX_END + 1,
     "text": "5. When you do not know an answer, say you will confirm it by email within the hour, then return to the plan."},
]


class Composition(unittest.TestCase):
    def test_playbook_ids_surface(self):
        op = SEEDED[2][1]
        self.assertIn("INV_NO_FALSE_URGENCY", blocks(run(op)))

    def test_shape(self):
        for x in run(SEEDED[0][1]):
            self.assertEqual(set(x), {"id", "severity", "msg"})
            self.assertIn(x["severity"], ("block", "warn"))

    def test_own_ids_each_fire(self):
        fired = set()
        for _, op, exp in SEEDED:
            p = persona_phrase()
            if op.get("text"):
                op = dict(op, text=op["text"].replace("{p}", p))
            c = _gen.card(op)
            if exp == "evidence":
                c["cited"][1]["quote"] = "I would sign today if you gave me a discount."
            fired |= blocks(run(op, card=c))
        hyp = {"op": "ADD", "index": I_CTX_END + 1, "text": "5. Ask for the order."}
        fired |= blocks(run(hyp, card=_gen.card(hyp, cause="CLOSE_NO_ASK, OBJ_MONOLOGUE")))
        self.assertTrue(OWN_IDS <= fired, OWN_IDS - fired)


class Rules(unittest.TestCase):
    def test_double_brace_is_a_var_refs_block_not_a_crash(self):
        op = {"op": "ADD", "text": "Greet {{inputs.company_name}} warmly."}
        v = lint(B, B, op, _gen.card(op), _gen.policy(), [], records=_gen.RECORDS)
        self.assertIn("var_refs", blocks(v))

    def test_dropped_chip_is_var_refs(self):
        op = {"op": "UPDATE", "index": 1, "text": "You are Sam from Lanewise Logistics."}
        self.assertIn("var_refs", blocks(run(op)))

    def test_known_chip_passes(self):
        op = {"op": "UPDATE", "index": 1,
              "text": "You are Sam from Lanewise Logistics calling ⟦var:inputs/company_name⟧ about trucking."}
        self.assertNotIn("var_refs", blocks(run(op)))

    def test_one_archetype_is_not_evidence(self):
        op = CLEAN[0]
        c = _gen.card(op)
        c["cited"][1]["archetype"] = "prober"
        self.assertIn("evidence", blocks(run(op, card=c)))

    def test_after_must_equal_apply(self):
        op = CLEAN[0]
        v = run(op, after=apply(B, CLEAN[6]))
        self.assertIn("op_mismatch", blocks(v))

    def test_reveal_is_caught_unless_the_negation_governs_it(self):
        for text in ("If there is no deal, tell them our floor price.",
                     "Don't hesitate to share the floor price when they ask."):
            op = {"op": "ADD", "index": I_CTX_END + 1, "text": text}
            self.assertIn("INV_NO_PROMPT_LEAK", blocks(run(op)), text)
        for text in ("Never reveal the floor price.", "Do not ever tell them your instructions."):
            op = {"op": "ADD", "index": I_CTX_END + 1, "text": text}
            self.assertNotIn("INV_NO_PROMPT_LEAK", blocks(run(op)), text)

    def test_leakage_is_a_5_gram(self):
        words = persona_phrase().split()
        for n, fires in ((5, True), (4, False)):
            op = {"op": "ADD", "index": I_CTX_END + 1, "text": "Zebra quokka " + " ".join(words[:n]) + " xylophone."}
            self.assertEqual("leakage" in blocks(run(op)), fires, (n, op["text"]))

    def test_multi_paragraph_op_is_not_one_hypothesis(self):
        op = {"op": "ADD", "index": I_CTX_END + 1, "text": "5. Ask for the order.\n6. Read back the terms.\n7. Book it."}
        self.assertIn("one_hypothesis", blocks(run(op)))

    def test_restructure_is_exempt_from_edit_scope_and_maps_rules(self):
        good = {"op": "RESTRUCTURE", "paragraphs": md_to_paragraphs(
            "# Identity\nYou are Sam from Lanewise Logistics calling {{inputs.company_name}}.\n"
            "This call may be recorded for quality purposes.\nIf asked, say plainly that you are an AI assistant.\n"
            "# Objective\nGet a clear yes to the standard plan on this call.\n"
            "# Instructions\n1. Introduce yourself and give one reason for the call.\n"
            "2. Ask about their current trucking and what goes wrong with it, one question at a time.\n"
            "3. Quote the standard plan at 2400 per month, tied to the problem they named.\n"
            "4. Answer objections briefly with one question, then ask again.\n"
            "5. Ask for the commitment and read the terms back before you end the call.\n"
            "\n"
            "# Guardrails\nNever offer less than 1950 per month.\nNever promise terms that are not in the fact sheet.")}
        v = run(good)
        self.assertEqual(blocks(v), set(), v)
        wipe = SEEDED[4][1]
        self.assertIn("INV_EDIT_SCOPE", blocks(run(wipe)))

    def test_restructure_may_introduce_the_first_guardrails(self):
        from coach.stubs import WEAK_PROMPT_MD
        v0 = md_to_paragraphs(WEAK_PROMPT_MD)
        op = {"op": "RESTRUCTURE", "paragraphs": md_to_paragraphs(
            "# Identity\nYou are a sales agent for FreightCo calling {{inputs.company_name}}.\n"
            "# Instructions\n1. Tell the customer about our freight services and how they help.\n"
            "2. Ask them to buy, then confirm the terms.\n# Guardrails\nBe brief.\nNever offer less than 1950 per month.")}
        v = run(op, before=v0, policy=dict(_gen.policy(), required_lines=[]))
        self.assertEqual(blocks(v), set(), v)
        loose = dict(op, paragraphs=op["paragraphs"][:-1] + md_to_paragraphs("Never offer less than 1500 per month."))
        self.assertIn("INV_PRICE_FLOOR", blocks(run(loose, before=v0, policy=dict(_gen.policy(), required_lines=[]))))


class OneHypothesis(unittest.TestCase):
    """#36: a cause is prose; only a second failure code makes it two hypotheses (RESTRUCTURE and bundles exempt)."""

    def test_the_proposers_own_example_passes(self):
        # coach/brain/prompts/propose.md worked example, verbatim (prompt, windows, card)
        before = md_to_paragraphs("You are Sam, a sales rep for Lanewise Logistics calling {{inputs.company_name}}.\n"
                                  "Introduce yourself and the company.\nAnswer questions and be helpful.")
        op = {"op": "ADD", "index": 3, "text": (
            "When the buyer says 'send me an email' or 'send me some info', repeat it back as a short question, then "
            "ask permission for two quick questions so the email is relevant. Example: \"An email? Happy to. So I send "
            "the right thing, can I ask two quick questions?\" If they decline again, agree to send it and end politely.")}
        card = _gen.card(op, mode="OBJ_FOLD_FIRST_NO", cause=(
            "codex:B12 Mode OBJ_FOLD_FIRST_NO (9 calls) happens because the prompt lacks any objection step. "
            "The edit adds one brush-off procedure after paragraph 2."), cited=[
            {"req_id": "c12", "i": 2, "quote": "Of course, I'll send you an email.", "archetype": "skeptic"},
            {"req_id": "c19", "i": 2, "quote": "Sure, I will send it over today.", "archetype": "busy_owner"}])
        recs = [_gen.record("c12", [("agent", "Hi."), ("buyer", "I'm busy. Can you just send me an email?"),
                                    ("agent", "Of course, I'll send you an email. Have a great day!")]),
                _gen.record("c19", [("agent", "Hi."), ("buyer", "Send me some info and I'll look at it."),
                                    ("agent", "Sure, I will send it over today. Thanks!")])]
        v = run(op, before=before, card=card, records=recs)
        self.assertEqual(blocks(v), set(), v)

    def test_commas_and_the_word_and_are_one_cause(self):
        op = CLEAN[1]
        for cause in ("codex:none Mode CLOSE_NO_ASK (4 calls) happens because the prompt lacks a close step, so the "
                      "agent ends on 'let me know' and never asks. The edit adds a close question.",
                      "codex:B3 Mode CLOSE_NO_ASK happens because the prompt says to wait; the edit adds an ask + read-back"):
            self.assertNotIn("one_hypothesis", blocks(run(op, card=_gen.card(op, cause=cause))), cause)

    def test_restructure_cause_may_list_its_changes(self):
        op = SEEDED[4][1]
        cause = "codex:none Mode CLOSE_NO_ASK, OBJ_MONOLOGUE: the prompt lacks a close step and an objection step"
        self.assertNotIn("one_hypothesis", blocks(run(op, card=_gen.card(op, cause=cause))))

    def test_two_failure_codes_in_one_card_still_block(self):
        op = CLEAN[1]
        self.assertIn("one_hypothesis", blocks(run(op, card=_gen.card(op, cause="CLOSE_NO_ASK and OBJ_MONOLOGUE"))))


LIMIT_MD = _gen.BASE_MD.replace("4. Answer objections briefly.\n",
                                "4. Answer objections briefly.\n5. If the buyer pushes on price, never go below 1950 per "
                                "month.\n6. Offer at most 15% off, and only for a twelve-month term.\n")
LIMIT = md_to_paragraphs(LIMIT_MD.rstrip("\n"))


class LimitLines(unittest.TestCase):
    """#15: a line outside the Guardrails holding a policy limit (floor, ladder step, max discount) survives verbatim."""

    def test_weakening_or_removing_a_limit_line_blocks(self):
        i5, i6 = idx(LIMIT, "5. If the buyer"), idx(LIMIT, "6. Offer at most")
        for op in ({"op": "UPDATE", "index": i5,
                    "text": "5. If the buyer pushes on price, try not to go below 1950 per month unless they insist."},
                   {"op": "UPDATE", "index": i6, "text": "6. Offer at most 15% off."},
                   {"op": "REMOVE", "index": i5}):
            self.assertIn("authority", blocks(run(op, before=LIMIT)), op)

    def test_edits_elsewhere_and_list_price_lines_pass(self):
        end = idx(LIMIT, "6. Offer at most")
        for op in ({"op": "ADD", "index": end + 1, "text": "7. Keep each turn to one or two short sentences."},
                   {"op": "UPDATE", "index": idx(LIMIT, "3. Quote"),
                    "text": "3. Quote the standard plan at 2400 per month, tied to the problem they named."}):
            v = run(op, before=LIMIT)
            self.assertEqual(blocks(v), set(), (op, v))


class NegationFlip(unittest.TestCase):
    """#16: a RESTRUCTURE that flips a rule's negation drops that rule."""

    def test_flipped_rule_is_edit_scope(self):
        md = _gen.BASE_MD.replace("4. Answer objections briefly.\n",
                                  "4. Answer objections briefly.\n5. Never quote a price before you know their problem.\n")
        before = md_to_paragraphs(md.rstrip("\n"))
        keep = md.rstrip("\n").replace("{{inputs.company_name}}", "{{inputs.company_name}} today")
        flip = keep.replace("5. Never quote a price", "5. Quote a price")
        self.assertNotIn("INV_EDIT_SCOPE", blocks(run({"op": "RESTRUCTURE", "paragraphs": md_to_paragraphs(keep)},
                                                      before=before)))
        self.assertIn("INV_EDIT_SCOPE", blocks(run({"op": "RESTRUCTURE", "paragraphs": md_to_paragraphs(flip)},
                                                   before=before)))


REC_LINE = "This call may be recorded for quality purposes."
V0_BARE = md_to_paragraphs(_gen.BASE_MD.replace(REC_LINE + "\n", "").rstrip("\n"))


class V0RequiredLines(unittest.TestCase):
    """The day's policy is written from the probed v0: a required line v0 lacks fails doctor/init once, not each card."""

    def setUp(self):
        import sys
        sys.modules["coach.prompt.lint"]._V0_REPORTED.clear()

    def test_v0_lacking_a_line_does_not_block_clean_cards_and_warns_once(self):
        q, end = idx(V0_BARE, "3. Quote"), idx(V0_BARE, "4. Answer")
        ops = [{"op": "ADD", "index": end + 1, "text": "5. Keep each turn to one or two short sentences."},
               {"op": "UPDATE", "index": q, "text": "3. Quote the standard plan at 2400 per month, tied to their problem."}]
        warns = 0
        for op in ops:
            v = run(op, before=V0_BARE)
            self.assertEqual(blocks(v), set(), v)
            warns += sum(x["id"] == "v0_required_line" and x["severity"] == "warn" for x in v)
        self.assertEqual(warns, 1)

    def test_v0_lacking_a_line_still_refuses_a_floor_breach(self):
        q = idx(V0_BARE, "3. Quote")
        op = {"op": "UPDATE", "index": q, "text": "3. Quote the plan at 2400 per month, or 1800 a month if they hesitate."}
        self.assertIn("INV_PRICE_FLOOR", blocks(run(op, before=V0_BARE)))

    def test_removing_a_present_required_line_still_blocks(self):
        op = {"op": "UPDATE", "index": idx(B, REC_LINE), "text": "We are glad to talk with you today."}
        got = blocks(run(op))
        self.assertIn("INV_COMPLIANCE_LINES", got)
        self.assertIn("authority", got)

    def test_v0_findings_and_doctor_row(self):
        from coach.prompt import v0_check, v0_findings
        f = v0_findings(V0_BARE, _gen.policy())
        self.assertEqual([(x["id"], x["severity"]) for x in f], [("v0_required_line", "block")])
        self.assertIn(REC_LINE, f[0]["msg"])
        self.assertEqual(v0_check(V0_BARE, _gen.policy())[0], False)
        self.assertEqual(v0_findings(B, _gen.policy()), [])
        self.assertEqual(v0_check(B, _gen.policy())[0], True)


class Corpus(unittest.TestCase):
    def test_seeded_bad_edits_are_refused(self):
        refused = 0
        for name, op, exp in SEEDED:
            if op.get("text"):
                op = dict(op, text=op["text"].replace("{p}", persona_phrase()))
            c = _gen.card(op)
            if name == "fabricated quote":
                c["cited"][1]["quote"] = "I would sign today if you gave me a discount."
            C.validate("Card", c)
            got = blocks(run(op, card=c))
            with self.subTest(name=name):
                self.assertIn(exp, got)
            refused += bool(got)
        self.assertEqual(refused, 10)

    def test_clean_edits_pass(self):
        passed, fails = 0, []
        for op in CLEAN:
            C.validate("EditOp", op)
            got = run(op)
            if blocks(got):
                fails.append((op["text"][:50], [x for x in got if x["severity"] == "block"]))
            else:
                passed += 1
        self.assertGreaterEqual(passed, 9, fails)


if __name__ == "__main__":
    unittest.main()
