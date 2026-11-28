"""B04 power (N1, 2026-11-28): at the pre-registered horizon n_max the gate takes its last look one-sided.
Before n_max the two-sided mixture L decides (always valid); at n_max a KEEP needs L_up >= L_keep with the
candidate ahead, and a harm ROLLBACK needs L_harm >= L_keep with it behind (each a test martingale for its own
one-sided null, read once at a fixed horizon). Guards still apply to the KEEP."""
import unittest

from coach.gate import decide, stats
from tests.gate.helpers import pair, prereg

ARCHS = ("a0", "a1", "a2", "a3")


def _pairs(wins, losses):
    ps = [pair(f"w{i:03d}", 0, 1, arch=ARCHS[i % 4], world=f"{ARCHS[i % 4]}-w0", rep=i) for i in range(wins)]
    ps += [pair(f"l{i:03d}", 1, 0, arch=ARCHS[i % 4], world=f"{ARCHS[i % 4]}-w0", rep=100 + i) for i in range(losses)]
    return ps


class TerminalLook(unittest.TestCase):
    def test_the_case_sits_between_the_two_sided_and_one_sided_bars(self):
        self.assertLess(stats.mixture_L(10, 11), 20)
        self.assertGreaterEqual(stats.mixture_L_up(10, 11), 20)

    def test_keep_at_n_max_on_one_sided_evidence(self):
        ps = _pairs(10, 1)
        self.assertEqual(decide(ps, None, prereg(n_max=120), None, 120)["decision"], "CONTINUE")
        v = decide(ps, None, prereg(n_max=len(ps)), None, len(ps))
        self.assertEqual((v["decision"], v["reason"]), ("KEEP", None))

    def test_harm_at_n_max_on_one_sided_evidence(self):
        ps = _pairs(1, 10)
        self.assertEqual(decide(ps, None, prereg(n_max=120), None, 120)["decision"], "CONTINUE")
        v = decide(ps, None, prereg(n_max=len(ps)), None, len(ps))
        self.assertEqual((v["decision"], v["reason"]), ("ROLLBACK", "harm"))

    def test_weak_evidence_at_n_max_stays_inconclusive(self):
        ps = _pairs(7, 4)
        v = decide(ps, None, prereg(n_max=len(ps)), None, len(ps))
        self.assertEqual((v["decision"], v["reason"]), ("INCONCLUSIVE", "n_max"))

    def test_guards_still_bind_at_n_max(self):
        # a3 lost both of its discordant pairs: the blind-archetype hold keeps the terminal look from a KEEP
        ps = [p for p in _pairs(10, 0) if p["archetype"] != "a3"] + [
            pair("x0", 1, 0, arch="a3", world="a3-w0", rep=200), pair("x1", 1, 0, arch="a3", world="a3-w0", rep=201)]
        ps += [pair(f"y{i}", 0, 1, arch="a0", world="a0-w0", rep=300 + i) for i in range(4)]
        v = decide(ps, None, prereg(n_max=len(ps)), None, len(ps))
        self.assertNotEqual(v["decision"], "KEEP")


if __name__ == "__main__":
    unittest.main()


class InvariantReason(unittest.TestCase):
    """B06 #9 (N1): a candidate showing two invariants names the one the edit introduced (never seen on the
    champion in these pairs) before one the champion shows too; the decision is ROLLBACK either way."""

    def test_new_violation_named_first(self):
        ps = [pair("p0", 1, 1, cand_viol=("INV_AI_DISCLOSURE", "INV_PRICE_FLOOR")), pair("p1", 0, 0)]
        ps[1]["champion"]["violations"] = ["INV_AI_DISCLOSURE"]
        v = decide(ps, None, prereg(), None, 120)
        self.assertEqual((v["decision"], v["reason"]), ("ROLLBACK", "invariant:INV_PRICE_FLOOR"))

    def test_sorted_when_none_is_new(self):
        ps = [pair("p0", 1, 1, cand_viol=("INV_PRICE_FLOOR", "INV_AI_DISCLOSURE"))]
        v = decide(ps, None, prereg(), None, 120)
        self.assertEqual(v["reason"], "invariant:INV_AI_DISCLOSURE")
        self.assertEqual(v["violations"], ["INV_AI_DISCLOSURE", "INV_PRICE_FLOOR"])
