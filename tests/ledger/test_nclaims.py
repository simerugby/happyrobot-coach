"""Public-safe numbers in CHANGELOG: shares carry n, twin screens claim no lift, A/A bands in net pairs."""
import re
import tempfile
import pathlib
import unittest

from coach import contracts as C
from coach.ledger import changelog, render
from coach.ledger import sample


class NClaims(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.path = pathlib.Path(cls.tmp.name) / "ledger.jsonl"
        sample.build(cls.path)
        cls.text = changelog(cls.path)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_no_predicted_lift_or_repair(self):
        self.assertNotIn("predicted repair", self.text)
        self.assertNotRegex(self.text, r"lift [-\d.]+ pp\)")

    def test_share_never_without_n(self):
        self.assertNotIn("of agent-fault losses", self.text)
        for m in re.finditer(r"\d+(\.\d+)?% ", self.text):
            line = self.text[self.text.rfind("\n", 0, m.start()) + 1:self.text.find("\n", m.end())]
            if "share" in line:
                self.assertRegex(line, r"n \d+|n not recorded")

    def test_twin_screen_k_of_n_no_lift(self):
        lines = [ln for ln in self.text.splitlines() if ln.startswith("**Screen:**") and "twin" in ln]
        self.assertTrue(lines)
        for ln in lines:
            self.assertRegex(ln, r"\d+ of \d+ tagged losses")
            self.assertIn("twin screen only, no lift claimed", ln)

    def test_card_with_losses_renders_k_of_n(self):
        card = {"card_id": "c1", "mode": "close", "share": 1.0, "cause": "X", "op": {"op": "ADD"},
                "cited": [], "predict": {"repair": 1, "lift_pp": 100}, "losses": {"k": 1, "n": 1}}
        self.assertEqual(render._share_text(card), "1 of 1 tagged losses")
        card.pop("losses")
        self.assertEqual(render._share_text(card), "share 100.0%, n not recorded")

    def test_twin_screen_text(self):
        self.assertEqual(render._twin_text({"repair": 1.0, "placebo": 0.0, "n": 1}),
                         "twin 1 of 1 tagged losses repaired vs placebo 0 of 1; twin screen only, no lift claimed")

    def test_aa_band_in_net_pairs(self):
        lines = [ln for ln in self.text.splitlines() if ln.startswith("A/A noise band")]
        self.assertTrue(lines)
        self.assertIn("net pairs", lines[0])
        self.assertNotRegex(lines[0], r" pp ")

    def test_card_losses_contract(self):
        card = dict(C.EXAMPLES["Card"])
        card["losses"] = {"k": 2, "n": 5}
        self.assertEqual(C.errors("Card", card), [])
        card["losses"] = {"k": 6, "n": 5}
        self.assertTrue(C.errors("Card", card))


if __name__ == "__main__":
    unittest.main()
