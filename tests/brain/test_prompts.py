"""CONTRACT L6: prompts in coach/brain/prompts/ start from assets/playbook."""
import hashlib
import json
import re
import unittest

from coach.brain import system as S
from tests.brain import fixtures as F

PROMPTS = F.ROOT / "coach" / "brain" / "prompts"
SOURCES = {"tag.md": "diagnose_prompt.md", "propose.md": "propose_prompt.md"}

# playbook rules each brain prompt keeps word for word
KEPT = {
    "tag.md": [
        "You are the diagnosis step of a sales-coaching system.",
        "You never edit anything yourself, and you never judge the buyer's character.",
        "Triage first. Decide whether the loss is an agent fault, a simulator fault or unwinnable:",
        "Respecting a firm refusal or an opt-out is correct behaviour, not a fault.",
        "Find the first upstream failure: the earliest agent turn where the call started going wrong, "
        "judged by what the buyer did next.",
        "Use the observable signal of each code, not your general impression.",
        "Quote evidence word for word.",
    ],
    "propose.md": [
        "A separate step tests your change on simulated buyers and keeps it only if it wins without "
        "regressions, so propose what is most likely to work, not what sounds impressive.",
        "Start from a candidate fix for that code and adapt its wording to this prompt and product",
        "The edit is a procedure or a heuristic (\"When the buyer ..., do ..., because ...\") with one example "
        "line, in plain sentence case.",
        "Never write words in all capitals, never stack several rules, never use adjectives alone such as "
        "\"be persuasive\".",
        "Respect the invariants.",
    ],
}


class Provenance(unittest.TestCase):
    def test_each_prompt_names_its_playbook_source_and_current_hash(self):
        for name, src in SOURCES.items():
            head = (PROMPTS / name).read_text(encoding="utf-8").splitlines()[0]
            m = re.match(r"<!-- FROM: assets/playbook/(\S+) sha256:([0-9a-f]{64}) -->$", head)
            self.assertIsNotNone(m, f"{name}: first line must name its playbook source and hash")
            self.assertEqual(m.group(1), src)
            digest = hashlib.sha256((F.PLAYBOOK / src).read_bytes()).hexdigest()
            self.assertEqual(m.group(2), digest, f"{name}: playbook {src} changed; re-derive the prompt")

    def test_kept_playbook_rules_appear_verbatim_in_both_files(self):
        for name, lines in KEPT.items():
            ours = (PROMPTS / name).read_text(encoding="utf-8")
            theirs = (F.PLAYBOOK / SOURCES[name]).read_text(encoding="utf-8")
            for line in lines:
                self.assertIn(line, theirs, f"KEPT line is not the playbook's own words: {line[:50]}")
                self.assertIn(line, ours, f"{name} lost a playbook rule: {line[:50]}")

    def test_tag_system_lists_every_taxonomy_code_from_the_asset(self):
        sysp = S.tag_system()
        self.assertNotIn("{{TAXONOMY}}", sysp)
        for c in F.TAXONOMY["codes"]:
            self.assertIn(f"- {c['code']} ({c['stage']}):", sysp)

    def test_systems_are_the_text_between_markers(self):
        for fn, name in ((S.tag_system, "tag.md"), (S.propose_system, "propose.md")):
            text = fn()
            self.assertTrue(text.startswith("You are the "), name)
            self.assertNotIn("BEGIN SYSTEM", text)
            self.assertNotIn("FROM: assets", text)

    def test_examples_inside_the_prompts_are_valid_outputs(self):
        tag_ex = S.examples(S.load_md("tag.md"))
        self.assertEqual(len(tag_ex), 2)
        for _, out in tag_ex:
            self.assertEqual(set(out), {"triage", "loss", "stage", "pivot_i", "code", "note", "quote"})
        prop_ex = S.examples(S.load_md("propose.md"))
        self.assertEqual(len(prop_ex), 1)
        self.assertIn("cards", prop_ex[0][1])

    def test_propose_inputs_come_from_playbook_assets(self):
        fixes = json.loads((F.PLAYBOOK / "fixes.json").read_text(encoding="utf-8"))["fixes"]
        got = S.candidate_fixes(["CLOSE_NO_ASK"])
        self.assertEqual([f["fix_id"] for f in got], [f["fix_id"] for f in fixes if f["code"] == "CLOSE_NO_ASK"])
        inv = json.loads((F.PLAYBOOK / "invariants.json").read_text(encoding="utf-8"))["invariants"]
        self.assertEqual([i["id"] for i in S.invariant_rules()], [i["id"] for i in inv])


if __name__ == "__main__":
    unittest.main()
