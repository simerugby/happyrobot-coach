import contextlib
import io
import json
import os
import shutil
import tempfile
import unittest

from nimbus import state

FIX = os.path.join(os.path.dirname(__file__), "fixtures")
CHANGELOG = """# CHANGELOG · Team 8

## v3 · 12:40 · rolled back
made by:  coach
evidence: fork coach/v2x lost 2 SELECT pairs
change:   shorter close
result:   public set (14 of 20: TRAIN+SELECT) 25/42, 15,000 EUR -> 24/42, 14,000 EUR, over 42 runs · regressions: none

## v2 · 12:10 · deployed
made by:  coach
evidence: 4 lost TRAIN sales on terms
change:   facts section
result:   public set (14 of 20: TRAIN+SELECT) 20/42, 13,161 EUR -> 25/42, 15,000 EUR, over 42 runs · regressions: none

## v1 · 10:50 · starting agent
result:   public set (14 of 20: TRAIN+SELECT) baseline 20/42 valued sales, 13,161 EUR, over 42 runs
"""
NEXT = """# NEXT
## Simeón
- push the deploy
## Nacho
- own buyers
## Demo
- [x] Loop run recorded (measure)
- [ ] Live Pablo web call rehearsed
"""


class State(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp()
        os.makedirs(os.path.join(self.root, "nimbus"))
        os.makedirs(os.path.join(self.root, "context"))
        for name, text in (("CHANGELOG.md", CHANGELOG), ("context/NEXT.md", NEXT),
                           ("nimbus/FINDINGS.md", "# F\n1. **Orders with no quote score 0.** x\n")):
            with open(os.path.join(self.root, name), "w", encoding="utf-8") as f:
                f.write(text)
        with open(os.path.join(self.root, "nimbus", "prereg.json"), "w", encoding="utf-8") as f:
            json.dump({"splits": {"TRAIN": ["t1"], "SELECT": ["t2"], "LOCK": ["t3"]}, "own": {"SELECT": [], "LOCK": []}}, f)
        # champion: t1 lost, t2 sold; candidate: t1 sold, t2 sold; t3 (LOCK) sold on the candidate, never scored
        self.put("development-branch", {"t1-1": "lost.json", "t2-1": "sale.json"})
        self.put("coach/v2x", {"t1-1": "sale.json", "t2-1": "sale.json", "t3-1": "sale.json"})
        self.put("coach/v2x/lock", {"t3-1": "sale.json"})

    def tearDown(self):
        shutil.rmtree(self.root)

    def put(self, branch, runs):
        d = os.path.join(self.root, "runs", "nimbus", *branch.split("/"))
        os.makedirs(d, exist_ok=True)
        for stem, fx in runs.items():
            shutil.copy(os.path.join(FIX, fx), os.path.join(d, stem + ".json"))

    def test_changelog_parse(self):
        log = state.changelog(CHANGELOG)
        self.assertEqual([e["v"] for e in log], [3, 2, 1])
        self.assertEqual((log[1]["before_eur"], log[1]["after_eur"]), (13161.0, 15000.0))
        self.assertEqual(log[2]["sales"], "20/42")

    def test_state_page(self):
        text = state.build(self.root, "11:30")
        lines = text.splitlines()
        self.assertLessEqual(len(lines), 45)
        self.assertIn("Public 15 (EUR gain on the 20): +1,839 EUR, deployed v2", text)
        self.assertIn("2 coach-made entries", text)
        self.assertIn("1 automatic rollbacks (OK)", text)
        self.assertIn("rolled back: v3", text)
        self.assertIn("Demo 25: 1/2 ready · missing: Live Pablo web call rehearsed", text)
        # paired on (t1, t2) only: +518 from t1; the LOCK test t3 and lock/ are counted, never scored
        self.assertIn("Candidate coach/v2x: +518 EUR vs champion over 2 paired runs (2 sales / 2 runs) · v3 rolled back", text)
        self.assertIn("LOCK runs saved: 1", text)
        self.assertNotIn("coach/v2x/lock", text)
        self.assertIn("- **Simeón**: push the deploy", text)
        self.assertIn("- 12:00 own buyers in the gate: **30 min left**", text)
        self.assertIn("Coach findings on its own (1", text)

    def test_deadline_passed_and_no_own_buyers(self):
        text = state.build(self.root, "16:20")
        self.assertIn("16:15 hand-in form: passed", text)
        self.assertIn("NO own buyers in the gate yet", text)

    def test_main_writes_file(self):
        out = os.path.join(self.root, "STATE.md")
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(state.main(["--root", self.root, "--now", "11:30"]), 0)
        with open(out, encoding="utf-8") as f:
            self.assertTrue(f.read().startswith("# STATE · Team 8 · 11:30"))


if __name__ == "__main__":
    unittest.main()
