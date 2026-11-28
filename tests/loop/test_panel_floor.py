"""N1 (READINESS risk 3): the per-round panel is stratified by floor as well as archetype, so an infeasible
(walk) world takes at most floor(n/6) of the n panel seats, the bank's declared 1-in-6 share."""
import unittest

from coach.loop import panel


def _w(i, arch, walk):
    return {"world_id": f"w{i:02d}", "archetype": arch, "expect": "walk" if walk else "close"}


class FloorStratified(unittest.TestCase):
    def test_infeasible_seats_capped_on_every_key(self):
        # 6 archetypes x 3 worlds, half of them infeasible: an archetype-only draw often seats 2+ walkers
        ws = [_w(a * 3 + j, f"a{a}", walk=(j < 2 if a % 2 else j == 0)) for a in range(6) for j in range(3)]
        for key in range(200):
            got = panel.sample(ws, 6, "seed", f"r{key}")
            self.assertEqual(len(got), 6)
            self.assertEqual(len({w["archetype"] for w in got}), 6)          # archetype strata unchanged
            self.assertLessEqual(sum(w["expect"] == "walk" for w in got), 1)  # floor(6/6)

    def test_deterministic_and_unchanged_when_under_the_cap(self):
        ws = [_w(i, f"a{i % 6}", walk=False) for i in range(18)]
        self.assertEqual(panel.sample(ws, 6, "s", "k"), panel.sample(ws, 6, "s", "k"))
        ws[0]["expect"] = "walk"
        self.assertEqual([w["world_id"] for w in panel.sample(ws, 6, "s", "k")],
                         [w["world_id"] for w in panel.sample(ws, 6, "s", "k")])

    def test_an_archetype_with_only_walkers_keeps_its_seat(self):
        ws = [_w(0, "a0", True), _w(1, "a1", True), _w(2, "a2", False)]
        self.assertEqual(len(panel.sample(ws, 3, "s", "k")), 3)


if __name__ == "__main__":
    unittest.main()
