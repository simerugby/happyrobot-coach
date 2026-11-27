"""coach.contracts: every frozen shape validates its example and refuses the defects CONTRACT.md names."""
import unittest

from coach import contracts as C


class Examples(unittest.TestCase):
    def test_every_kind_has_a_valid_example(self):
        self.assertEqual(set(C.KINDS), set(C.EXAMPLES))
        for k in C.KINDS:
            with self.subTest(kind=k):
                self.assertEqual(C.errors(k, C.example(k)), [])

    def test_contract_kinds_are_all_present(self):
        for k in ("World", "Snapshot", "EditOp", "Arm", "RunRequest", "Turn", "RunRecord", "Outcome", "Pair",
                  "Tag", "Card", "Prereg", "AABands", "Verdict", "LedgerRecord", "Feed"):
            self.assertIn(k, C.KINDS)

    def test_validate_returns_obj_and_raises_with_all_errors(self):
        w = C.example("World")
        self.assertIs(C.validate("World", w), w)
        del w["hash"]
        w["split"] = "DEV"
        with self.assertRaises(C.ContractError) as cm:
            C.validate("World", w)
        self.assertEqual(len(cm.exception.errors), 2)

    def test_unknown_kind(self):
        with self.assertRaises(KeyError):
            C.errors("Nope", {})


class Fields(unittest.TestCase):
    def bad(self, kind, mutate):
        o = C.example(kind)
        mutate(o)
        self.assertTrue(C.errors(kind, o), f"{kind} accepted a defect")

    def test_missing_required_and_unknown_field(self):
        self.bad("Arm", lambda o: o.pop("slot"))
        self.bad("Arm", lambda o: o.update(extra=1))
        self.assertEqual(C.errors("Arm", dict(C.example("Arm"), extra=1), strict=False), [])

    def test_enums(self):
        for kind, field, value in (("World", "split", "DEV"), ("World", "expect", "maybe"), ("Arm", "arm", "x"),
                                   ("RunRequest", "engine", "cloud"), ("Turn", "role", "system"),
                                   ("RunRecord", "ended_by", "hangup"), ("RunRecord", "status", "bad"),
                                   ("Tag", "triage", "seller"), ("Tag", "loss", "luck"),
                                   ("Verdict", "decision", "MAYBE"), ("LedgerRecord", "kind", "NOTE"),
                                   ("LedgerRecord", "tier", "D"), ("LedgerRecord", "decision", "OK"),
                                   ("Prereg", "metric", "margin")):
            with self.subTest(kind=kind, field=field):
                self.bad(kind, lambda o: o.__setitem__(field, value))

    def test_ids_are_strings_and_numbers_are_not_bools(self):
        self.bad("Arm", lambda o: o.__setitem__("slot", 7))
        self.bad("Outcome", lambda o: o.__setitem__("revenue", True))
        self.bad("Outcome", lambda o: o.__setitem__("sold", True))
        self.bad("Outcome", lambda o: o.__setitem__("sold", 2))
        for ok in (0, 1, None):
            o = C.example("Outcome")
            o["sold"] = ok
            self.assertEqual(C.errors("Outcome", o), [])

    def test_utc_iso_times(self):
        self.bad("RunRecord", lambda o: o.__setitem__("t0", "2026-11-28 10:00"))
        self.bad("RunRecord", lambda o: o.__setitem__("t0", "2026-11-28T10:00:00"))        # naive
        self.bad("RunRecord", lambda o: o.__setitem__("t0", "2026-11-28T11:00:00+01:00"))  # not UTC
        self.bad("RunRecord", lambda o: o.__setitem__("t1", "2026-11-28T09:00:00Z"))       # before t0
        o = C.example("RunRecord")
        o["t0"] = "2026-11-28T10:00:00+00:00"
        self.assertEqual(C.errors("RunRecord", o), [])

    def test_turn_indexes_run_in_order(self):
        self.bad("RunRecord", lambda o: o["turns"][1].__setitem__("i", 5))

    def test_nested_refs_are_checked(self):
        self.bad("RunRequest", lambda o: o["world"]["hidden"].pop("reservation"))
        self.bad("Pair", lambda o: o["candidate"].pop("floor_ok"))
        self.bad("LedgerRecord", lambda o: o["verdict"].__setitem__("reason", "because"))
        self.bad("Card", lambda o: o["cited"][0].pop("quote"))

    def test_paragraphs(self):
        self.bad("Snapshot", lambda o: o["paragraphs"].append({"type": "heading", "children": []}))
        self.bad("Snapshot", lambda o: o["paragraphs"][0]["children"].append({"type": "variable"}))
        self.bad("Snapshot", lambda o: o["paragraphs"][0]["children"].append({"bold": True}))
        self.assertEqual(C.text_leaves(C.example("Snapshot")["paragraphs"])[0], "You are a sales agent calling ")

    def test_prereg_l_keep_frozen(self):
        self.bad("Prereg", lambda o: o.__setitem__("L_keep", 10))
        self.bad("Prereg", lambda o: o.__setitem__("n_max", 0))

    def test_ledger_decided_by(self):
        self.bad("LedgerRecord", lambda o: o.__setitem__("decided_by", "claude"))


class EditOps(unittest.TestCase):
    def test_text_never_contains_braces(self):
        self.assertTrue(C.errors("EditOp", {"op": "ADD", "text": "Hi {{inputs.name}}"}))
        par = [{"type": "paragraph", "children": [{"text": "Hi {{x.y}}"}]}]
        self.assertTrue(C.errors("EditOp", {"op": "RESTRUCTURE", "paragraphs": par}))

    def test_op_field_rules(self):
        par = C.example("Snapshot")["paragraphs"]
        good = [{"op": "ADD", "text": "Ask for the order."}, {"op": "ADD", "index": 0, "paragraphs": par[:1]},
                {"op": "UPDATE", "index": 1, "text": "x"}, {"op": "REMOVE", "index": 0},
                {"op": "RESTRUCTURE", "paragraphs": par}]
        bad = [{"op": "ADD"}, {"op": "UPDATE", "text": "x"}, {"op": "UPDATE", "index": 1},
               {"op": "REMOVE"}, {"op": "REMOVE", "index": 0, "text": "x"}, {"op": "RESTRUCTURE"},
               {"op": "RESTRUCTURE", "paragraphs": []}, {"op": "UPDATE", "index": -1, "text": "x"},
               {"op": "RENAME", "index": 0}]
        for o in good:
            self.assertEqual(C.errors("EditOp", o), [], o)
        for o in bad:
            self.assertTrue(C.errors("EditOp", o), o)


class Reasons(unittest.TestCase):
    GOOD = ("invariant:INV_PRICE_FLOOR", "harm", "n_max", "guard:archetype:prober", "guard:revenue",
            "guard:regression", "guard:run_fail", "lint:var_refs", "lint:INV_EDIT_SCOPE", "no_finalist",
            "watch_reversal", "metric_change")
    BAD = ("", "Harm", "invariant:", "guard:archetype:", "guard:other", "lint:", "lint:a b", "keep",
           "harm ", "n_max:3", None, 3)

    def test_closed_set(self):
        for r in self.GOOD:
            self.assertTrue(C.is_reason(r), r)
        for r in self.BAD:
            self.assertFalse(C.is_reason(r), r)
        self.assertEqual(len(C.REASON_FORMS), 11)

    def test_verdict_reason_rules(self):
        v = C.example("Verdict")
        for r in self.GOOD:
            v["reason"] = r
            self.assertEqual(C.errors("Verdict", v), [], r)
        v["reason"] = "looked worse"
        self.assertTrue(C.errors("Verdict", v))
        for d in ("ROLLBACK", "INCONCLUSIVE"):
            v.update(decision=d, reason=None)
            self.assertTrue(C.errors("Verdict", v), d)
        for d in ("CONTINUE", "KEEP"):
            v.update(decision=d, reason=None)
            self.assertEqual(C.errors("Verdict", v), [], d)

    def test_verdict_counts(self):
        v = C.example("Verdict")
        v["k"] = v["m"] + 1
        self.assertTrue(C.errors("Verdict", v))
        v = C.example("Verdict")
        v["rev_ci"] = [0.1]
        self.assertTrue(C.errors("Verdict", v))

    def test_feed_reason_rules(self):
        f = C.example("Feed")
        f["candidates"][0]["reason"] = "nope"
        self.assertTrue(C.errors("Feed", f))


class Hashing(unittest.TestCase):
    def test_canonical_hash_ignores_key_order(self):
        self.assertEqual(C.canonical_hash({"a": 1, "b": [1, 2]}), C.canonical_hash({"b": [1, 2], "a": 1}))
        self.assertNotEqual(C.canonical_hash({"a": 1}), C.canonical_hash({"a": 2}))
        self.assertEqual(len(C.canonical_hash("x")), 64)


class JsonSchemaSubset(unittest.TestCase):
    S = {"type": "object", "required": ["code", "n"], "additionalProperties": False,
         "properties": {"code": {"type": "string", "enum": ["A", "B"]}, "n": {"type": "integer", "minimum": 0},
                        "xs": {"type": "array", "items": {"type": "string"}, "maxItems": 2}}}

    def test_accepts_and_refuses(self):
        self.assertEqual(C.schema_errors(self.S, {"code": "A", "n": 1, "xs": ["a"]}), [])
        for bad in ({"code": "C", "n": 1}, {"code": "A"}, {"code": "A", "n": -1}, {"code": "A", "n": 1, "z": 0},
                    {"code": "A", "n": 1, "xs": ["a", "b", "c"]}, {"code": "A", "n": 1.5}, [1]):
            self.assertTrue(C.schema_errors(self.S, bad), bad)


class Errors(unittest.TestCase):
    def test_adapter_errors_share_a_base(self):
        for e in (C.Conflict("x"), C.RateLimited(3), C.Transient("x"), C.Refused("why"), C.Mismatch("x")):
            self.assertIsInstance(e, C.HRError)
        self.assertEqual(C.RateLimited(retry_after=2).retry_after, 2.0)
        self.assertEqual(C.Refused("northstars").reason, "northstars")


if __name__ == "__main__":
    unittest.main()
