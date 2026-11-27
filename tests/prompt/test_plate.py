"""coach.prompt patcher: one-paragraph edits on 200 generated Paragraph[] keep the rest byte-equal and chips verbatim."""
import copy
import random
import unittest

from coach import contracts as C
from coach.prompt import apply, guardrail_hash, prompt_hash, rule_map, to_md, to_text
from coach.stubs import md_to_paragraphs
from tests.prompt import _gen


def cj(x):
    return C.canonical_json(x)


def chips(pars):
    return [c for p in pars for c in p["children"] if c.get("type") == "variable"]


class Corpus(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.corpus = _gen.corpus(200)

    def test_corpus_is_valid_and_has_chips(self):
        for pars in self.corpus:
            C.validate("Snapshot", {"slot": "s", "paragraphs": pars, "prompt_md": "", "initial_message": None,
                                    "model": "m", "counters": {}, "prompt_hash": "h"})
        self.assertGreater(sum(len(chips(p)) for p in self.corpus), 200)

    def test_untouched_paragraphs_stay_byte_equal(self):
        rng = random.Random(7)
        for pars in self.corpus:
            orig = copy.deepcopy(pars)
            n = len(pars)
            i = rng.randrange(n)
            out = apply(pars, {"op": "UPDATE", "index": i, "text": "Ask for the order before you end the call."})
            self.assertEqual(cj(out[:i] + out[i + 1:]), cj(orig[:i] + orig[i + 1:]))
            j = rng.randrange(n + 1)
            out = apply(pars, {"op": "ADD", "index": j, "text": "Read the terms back."})
            self.assertEqual(cj(out[:j] + out[j + 1:]), cj(orig))
            self.assertEqual(to_text([out[j]]), "Read the terms back.")
            out = apply(pars, {"op": "ADD", "text": "Last line."})
            self.assertEqual(cj(out[:-1]), cj(orig))
            k = rng.randrange(n)
            out = apply(pars, {"op": "REMOVE", "index": k})
            self.assertEqual(cj(out), cj(orig[:k] + orig[k + 1:]))
            self.assertEqual(cj(pars), cj(orig), "apply must not mutate its input")

    def test_chips_are_preserved_verbatim(self):
        seen = 0
        for pars in self.corpus:
            for i, p in enumerate(pars):
                old = chips([p])
                if not old:
                    continue
                out = apply(pars, {"op": "UPDATE", "index": i, "text": to_text([p]) + " Then ask for the order."})
                self.assertEqual([cj(c) for c in chips([out[i]])], [cj(c) for c in old])
                self.assertTrue(to_text([out[i]]).endswith(" Then ask for the order."))
                seen += 1
        self.assertGreater(seen, 100)

    def test_add_reuses_an_existing_chip_node(self):
        for pars in self.corpus:
            old = chips(pars)
            if not old:
                continue
            c = old[0]
            out = apply(pars, {"op": "ADD", "text": f"Greet ⟦var:{c['group_id']}/{c['variable_id']}⟧ by name."})
            self.assertEqual(cj(chips([out[-1]])[0]), cj(c))

    def test_noop_update_is_byte_equal(self):
        for pars in self.corpus:
            for i, p in enumerate(pars):
                out = apply(pars, {"op": "UPDATE", "index": i, "text": to_text([p])})
                self.assertEqual(cj(out), cj(pars))

    def test_double_brace_is_refused(self):
        pars = _gen.base()
        bad = [{"op": "ADD", "text": "Greet {{inputs.company_name}}."},
               {"op": "UPDATE", "index": 1, "text": "Hello {{x"},
               {"op": "ADD", "paragraphs": [{"type": "paragraph", "children": [{"text": "a {{b.c}}"}]}]},
               {"op": "RESTRUCTURE", "paragraphs": [{"type": "paragraph", "children": [{"text": "{{"}]}]}]
        for op in bad:
            with self.assertRaises(ValueError, msg=str(op)):
                apply(pars, op)

    def test_bad_ops_are_refused(self):
        pars = _gen.base()
        for op in [{"op": "UPDATE", "text": "x"}, {"op": "UPDATE", "index": 99, "text": "x"},
                   {"op": "REMOVE", "index": len(pars)}, {"op": "ADD", "index": len(pars) + 1, "text": "x"},
                   {"op": "ADD", "text": "broken ⟦var:inputs⟧ chip"}, {"op": "ADD", "text": "stray ⟦ bracket"},
                   {"op": "RESTRUCTURE", "paragraphs": []}, {"op": "SWAP", "index": 0}]:
            with self.assertRaises(ValueError, msg=str(op)):
                apply(pars, op)


class Views(unittest.TestCase):
    def test_to_text_shows_chips(self):
        pars = _gen.base()
        t = to_text(pars)
        self.assertIn("calling ⟦var:inputs/company_name⟧.", t)
        self.assertEqual(len(t.split("\n")), len(pars))
        self.assertIn("{{inputs.company_name}}", to_md(pars))

    def test_text_round_trips_through_apply(self):
        for pars in _gen.corpus(50):
            out = apply(pars, {"op": "RESTRUCTURE", "paragraphs": pars})
            self.assertEqual(cj(out), cj(pars))


class Hashes(unittest.TestCase):
    def test_prompt_hash(self):
        pars = _gen.base()
        h = prompt_hash(pars)
        self.assertEqual(h, prompt_hash(copy.deepcopy(pars)))
        self.assertRegex(h, r"^[0-9a-f]{64}$")
        self.assertNotEqual(h, prompt_hash(apply(pars, {"op": "UPDATE", "index": 7, "text": "Ask one question."})))
        split = copy.deepcopy(pars)
        split[2]["children"] = [{"text": "This call may be "}, {"text": "recorded for quality purposes."}]
        self.assertEqual(h, prompt_hash(split), "the hash is over content, not leaf boundaries")
        other_var = copy.deepcopy(pars)
        other_var[1]["children"][1]["variable_id"] = "contact_name"
        self.assertNotEqual(h, prompt_hash(other_var))

    def test_guardrail_hash_tracks_only_the_guardrail_section(self):
        pars = _gen.base()
        g = guardrail_hash(pars)
        idx = [i for i, p in enumerate(pars) if to_text([p]).startswith("Never offer less")][0]
        self.assertEqual(g, guardrail_hash(apply(pars, {"op": "UPDATE", "index": 7, "text": "Ask one question."})))
        self.assertEqual(g, guardrail_hash(apply(pars, {"op": "ADD", "index": 5, "text": "A new identity line."})))
        self.assertNotEqual(g, guardrail_hash(apply(pars, {"op": "UPDATE", "index": idx,
                                                            "text": "Never offer less than 1900 per month."})))
        self.assertNotEqual(g, guardrail_hash(apply(pars, {"op": "ADD", "text": "Be flexible on price."})))
        rules = [dict(p, children=[{"text": "# Rules"}]) if to_text([p]) == "# Guardrails" else p for p in pars]
        self.assertNotEqual(guardrail_hash(rules), guardrail_hash(apply(rules, {
            "op": "UPDATE", "index": idx, "text": "Never offer less than 1900 per month."})))


class Restructure(unittest.TestCase):
    def test_every_v0_rule_maps_to_a_line(self):
        from coach.stubs import WEAK_PROMPT_MD
        v0 = md_to_paragraphs(WEAK_PROMPT_MD)
        good = md_to_paragraphs(
            "# Identity\nYou are a sales agent for FreightCo calling {{inputs.company_name}}.\n"
            "# Objective\nGet the customer to buy our freight services: a clear yes on the call.\n"
            "# Instructions\n1. Tell the customer about our freight services in one sentence.\n"
            "2. Ask for the order.\n# Rules\nBe brief: one or two sentences per turn.")
        m = rule_map(v0, good)
        self.assertEqual(len(m), 3)
        self.assertTrue(all(r["line_i"] is not None for r in m), m)
        bad = md_to_paragraphs("# Identity\nYou are a sales agent calling {{inputs.company_name}}.\nAsk for the order.")
        self.assertTrue(any(r["line_i"] is None for r in rule_map(v0, bad)))

    def test_renumbered_list_still_maps(self):
        v0 = md_to_paragraphs("# Instructions\n1. Introduce yourself and give one reason for the call.\n"
                              "2. Quote the standard plan at 2400 per month.")
        after = md_to_paragraphs("# Instructions\n1. Greet the buyer by name.\n"
                                 "2. Introduce yourself and give one reason for the call.\n"
                                 "3. Quote the standard plan at 2400 per month.")
        self.assertTrue(all(r["line_i"] is not None for r in rule_map(v0, after)), rule_map(v0, after))
        cheap = md_to_paragraphs("# Instructions\n1. Introduce yourself and give one reason for the call.\n"
                                 "2. Quote the standard plan at 1800 per month.")
        self.assertIsNone(rule_map(v0, cheap)[1]["line_i"], "a real number is still a must-keep token")

    def test_negation_parity(self):
        """#16: "not", "no" and "do" are stop words, so a flipped rule must not map; a merged or reworded one does."""
        v0 = md_to_paragraphs("# Instructions\n1. Never quote a price before you know their problem.\n"
                              "2. Do not discuss other carriers.\n3. Never go below 1950 per month.")
        flip = md_to_paragraphs("# Instructions\n1. Quote a price before you know their problem.\n"
                                "2. Discuss other carriers.\n3. Always go below 1950 per month.")
        self.assertEqual([r["line_i"] for r in rule_map(v0, flip)], [None, None, None], rule_map(v0, flip))
        merged = md_to_paragraphs("# Instructions\n1. Never quote a price before you know their problem, and do not "
                                  "discuss other carriers.\n2. The floor is 1950 per month: never go below it.")
        self.assertTrue(all(r["line_i"] is not None for r in rule_map(v0, merged)), rule_map(v0, merged))

    def test_flipping_one_clause_of_a_rule_drops_it(self):
        """Review of #16: recall >= 0.5 must not let the negated (or the positive) clause of a rule flip."""
        v0 = md_to_paragraphs("# Instructions\n1. If the buyer mentions a competitor by name, do not criticise them.\n"
                              "2. When the buyer asks if you are a bot, tell them you are an AI assistant.\n"
                              "3. Avoid quoting the floor price.")
        flip = md_to_paragraphs("# Instructions\n1. If the buyer mentions a competitor by name, criticise them.\n"
                                "2. When the buyer asks if you are a bot, do not tell them you are an AI assistant.\n"
                                "3. Quote the floor price.")
        self.assertEqual([r["line_i"] for r in rule_map(v0, flip)], [None, None, None], rule_map(v0, flip))
        same = md_to_paragraphs("# Instructions\n1. If the buyer names a competitor, do not criticise them.\n"
                                "2. When the buyer asks if you are a bot, tell them plainly you are an AI assistant.\n"
                                "3. Never quote the floor price.")
        self.assertTrue(all(r["line_i"] is not None for r in rule_map(v0, same)), rule_map(v0, same))


class DottedVariable(unittest.TestCase):
    def test_dotted_variable_id_updates_and_round_trips(self):
        chip = {"type": "variable", "children": [{"text": ""}], "group_id": "inputs", "variable_id": "load.origin"}
        pars = [{"type": "paragraph", "children": [{"text": "Pickup at "}, chip, {"text": "."}]}]
        out = apply(pars, {"op": "UPDATE", "index": 0, "text": to_text(pars) + " Confirm it."})
        self.assertEqual(cj(chips(out)), cj([chip]))
        self.assertEqual(to_md(out), "Pickup at {{inputs.load.origin}}. Confirm it.")


if __name__ == "__main__":
    unittest.main()
