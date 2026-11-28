"""N11 iteration speed: the twin race runs every arm of a stage in one batch (candidates raced in parallel), with
the same Sequential Halving result as the arm-by-arm race it replaces."""
import copy
import os
import unittest
from unittest import mock

from coach.stubs import StubSimulator
from tests.loop import helpers as H
from tests.loop import test_wiring as W


class CountingSim(StubSimulator):
    """A StubSimulator that keeps each run() call's request ids."""

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self.calls = []

    def run(self, reqs, on_done):
        self.calls.append([r["req_id"] for r in reqs])
        return super().run(reqs, on_done)


def serial_race(comp, champion, cards, lost_worlds, key):
    """The pre-N11 race (bench/N11-PROFILE.md 'before'): one simulator batch per arm, then the placebo."""
    placebo = comp._arm("champion", champion["paragraphs"], "twin")
    arms = {c["card_id"]: comp._arm("candidate", comp.apply(champion["paragraphs"], c["op"]), "twin") for c in cards}
    score, alive, stage, plac = {c["card_id"]: [] for c in cards}, [c["card_id"] for c in cards], 0, []
    order = {c["card_id"]: i for i, c in enumerate(cards)}
    while True:
        for cid in alive:
            recs = comp._run(comp.twin, comp._reqs(f"{key}-race-s{stage}", arms[cid], lost_worlds, "twin", stage))
            score[cid] += [1 if comp.score(r)["sold"] == 1 else 0 for r in recs if r["status"] == "ok"]
        recs = comp._run(comp.twin, comp._reqs(f"{key}-placebo-s{stage}", placebo, lost_worlds, "twin", stage))
        plac += [1 if comp.score(r)["sold"] == 1 else 0 for r in recs if r["status"] == "ok"]
        if len(alive) <= 1:
            break
        alive = sorted(alive, key=lambda c: (-(sum(score[c]) / max(1, len(score[c]))), order[c]))
        alive = alive[:max(1, len(alive) // 2)]
        stage += 1
    rate = lambda xs: round(sum(xs) / len(xs), 4) if xs else 0.0  # noqa: E731
    screen = {cid: {"twin": {"repair": rate(score[cid]), "placebo": rate(plac), "n": len(score[cid])}} for cid in score}
    ranked = sorted(cards, key=lambda c: (-len(score[c["card_id"]]), -rate(score[c["card_id"]]), order[c["card_id"]]))
    return ranked, screen


class ParallelRace(unittest.TestCase):
    def setUp(self):
        case = W.Composer()
        case.setUp()
        self.case = case
        self.cards = [case.cards[k] for k in ("c1", "c2", "c4")] + [H.card("c5", "Restate the rate.")]
        self.worlds = H.all_worlds()["TRAIN"]

    def comp(self, p):
        comp, _train, _twin = self.case.make(p)
        comp.twin = CountingSim(p, seed=2, name="twin")
        return comp

    def p(self, world, arm):
        return {0: 0.7, 1: 0.5, 2: 0.3}.get(int(arm["prompt_hash"], 16) % 4, 0.45)

    def test_each_stage_is_one_batch_with_every_arm_and_the_placebo(self):
        comp = self.comp(self.p)
        comp.race(self.case.champ(), self.cards, self.worlds, "r1")
        n = len(self.worlds)
        self.assertEqual([len(c) for c in comp.twin.calls], [5 * n, 3 * n, 2 * n])     # 4 arms + placebo, 2+1, 1+1
        first = comp.twin.calls[0]
        self.assertEqual(len({r.split(":")[0] for r in first[:5]}), 2)                  # world 1: 4 race + placebo
        self.assertEqual(len({r.split(":")[1] for r in first[:5]}), 1)                  # interleaved world by world

    def test_result_equals_the_arm_by_arm_race(self):
        for seed_p in (self.p, lambda w, a: 0.4, lambda w, a: 0.9 if a["prompt_hash"].startswith(("0", "1", "2"))
                       else 0.1):
            comp, ref = self.comp(seed_p), self.comp(seed_p)
            got = comp.race(self.case.champ(), copy.deepcopy(self.cards), self.worlds, "r1")
            want = serial_race(ref, self.case.champ(), copy.deepcopy(self.cards), self.worlds, "r1")
            self.assertEqual([c["card_id"] for c in got[0]], [c["card_id"] for c in want[0]])
            self.assertEqual(got[1], want[1])
            self.assertEqual(sorted(sum(comp.twin.calls, [])), sorted(sum(ref.twin.calls, [])))   # same conversations
            self.assertEqual((len(comp.twin.calls), len(ref.twin.calls)), (3, 4 + 1 + 2 + 1 + 1 + 1))

    def test_two_cards_with_one_prompt_run_once_and_both_score(self):
        twin = copy.deepcopy(self.cards[0])
        twin["card_id"] = "c1-dup"
        comp = self.comp(0.5)
        _ranked, screen = comp.race(self.case.champ(), [self.cards[0], twin], self.worlds, "r1")
        first = comp.twin.calls[0]
        self.assertEqual(len(first), len(set(first)))
        self.assertEqual(len(first), 2 * len(self.worlds))                               # shared arm + placebo
        self.assertEqual(min(screen["c1"]["twin"]["n"], screen["c1-dup"]["twin"]["n"]), len(self.worlds))

    def test_run_groups_keeps_each_groups_order(self):
        comp = self.comp(0.5)
        champ = self.case.champ()
        arm = comp._arm("champion", champ["paragraphs"], "twin")
        g = {"a": comp._reqs("ta", arm, self.worlds[:3], "twin"), "b": comp._reqs("tb", arm, self.worlds[:2], "twin")}
        out = comp._run_groups(comp.twin, g)
        self.assertEqual([r["req_id"] for r in out["a"]], [q["req_id"] for q in g["a"]])
        self.assertEqual([r["req_id"] for r in out["b"]], [q["req_id"] for q in g["b"]])
        self.assertEqual(comp.twin.calls[0][:4], [g["a"][0]["req_id"], g["b"][0]["req_id"], g["a"][1]["req_id"],
                                                  g["b"][1]["req_id"]])


if __name__ == "__main__":
    unittest.main()


class CoverageBatch(unittest.TestCase):
    """Opt-in: no KEEP lands before every panel scenario ran once, so the gate's first batch runs the whole panel as one
    simulator batch (no barrier every concurrency/2 pairs); after coverage the batches are concurrency/2 again.
    bench/n11.py gate: at 10 concurrent, 60-120 s runs, 54 pairs, 5-pair batches reach 78% of the barrier-free rate."""

    def gate_batches(self, **kw):
        sim = CountingSim(None, seed=7, rho=0.5, base=0.4, name="platform", concurrency=8)
        coach, _brain, ports = H.make(None, {1: [W.GOOD]}, sim=sim, n_max=40, **kw)
        coach.run(max_rounds=1)
        n_sc = len(ports.worlds["SELECT"])                                    # 1 cap x 1 adversary model
        return [len(c) // 2 for c in sim.calls if c[0].startswith("r1-")], n_sc, coach

    def test_first_gate_batch_is_the_panel(self):
        sizes, n_sc, coach = self.gate_batches(coverage_batch=True)
        self.assertGreater(n_sc, 4)
        self.assertEqual(sizes[0], n_sc)
        self.assertTrue(all(s <= 4 for s in sizes[1:]), sizes)                   # concurrency 8 -> 4 pairs
        self.assertEqual(sum(sizes), coach.verdicts[-1]["pairs"])

    def test_off_by_default_keeps_the_old_batches(self):
        with mock.patch.dict(os.environ, {"COACH_COVERAGE_BATCH": ""}):
            sizes, _n_sc, _coach = self.gate_batches()
        self.assertTrue(all(s <= 4 for s in sizes), sizes)
        with mock.patch.dict(os.environ, {"COACH_COVERAGE_BATCH": "1"}):
            sizes, n_sc, _coach = self.gate_batches()
        self.assertEqual(sizes[0], n_sc)
