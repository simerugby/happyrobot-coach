"""Live twin smoke (COACH_LIVE=1 only; never part of the lane check): one CLI conversation, strong seller."""
import os
import unittest

from coach import contracts as C
from coach.sim import TwinSim

from .helpers import H, feasible_world, request, snapshot


@unittest.skipUnless(os.environ.get("COACH_LIVE") == "1", "live: set COACH_LIVE=1")
class TestTwinLive(unittest.TestCase):
    def test_one_cli_conversation_ends_with_a_valid_record(self):
        from coach.sim import worlds
        w = feasible_world("buyer_is_paid")
        seller = worlds.asset_module("generate").render_seller(worlds.pack(w["domain"]), "strong")
        snap = snapshot(seller, initial="Northline Freight, carrier desk.")
        sim = TwinSim("cli", seller_model=H, concurrency=1)
        sim.register(snap)
        out = []
        sim.run([request(w, snap, cap=8)], out.append)
        self.assertEqual(C.errors("RunRecord", out[0]), [])
        self.assertEqual(out[0]["status"], "ok", out[0])
        self.assertIn(out[0]["ended_by"], ("buyer_accept", "buyer_walk", "cap"))


if __name__ == "__main__":
    unittest.main()
