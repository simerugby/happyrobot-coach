"""L3 TwinSim on the stub backend: the conversation loop, the referee on records, prefix replay,
capacity, env errors, and twin_conversation_fn inside assets/fake_hr."""
import random
import unittest

from coach import contracts as C
from coach.sim import TwinSim, compile_scenario, twin_conversation_fn
from coach.sim.backends import LLMBackend

from .helpers import H, NUM, feasible_world, last_user, request, snapshot, stub

STRONG = snapshot("You sell freight capacity. Close at a fair rate.", slot="bench-A")
OTHER = snapshot("You sell freight capacity. Always read back the rate.", slot="bench-B1")


def rate_seller(rate):
    def seller(req, k):
        return f"We can pay {rate} all-in for that lane." if k >= 0 else ""
    return seller


def accept_offer_buyer(req, k):
    """Accepts the number the seller just said on its second reply; walks if none."""
    nums = [float(x.replace(",", "")) for x in NUM.findall(last_user(req).split("[STATE]")[0])]
    if k >= 1 and nums:
        return f"Deal.\nACCEPT {nums[-1]:g}"
    return "What else can you do on the rate?"


def referee_call(rec):
    calls = [c for t in rec["turns"] for c in t["tool_calls"] if c.get("name") == "twin_referee"]
    return calls[-1]["arguments"] if calls else None


class TwinBase(unittest.TestCase):
    def sim(self, seller, buyer, **kw):
        s, self.script = stub(seller, buyer)
        sim = TwinSim("stub", stub=s, seller_model=H, **kw)
        sim.register(STRONG)
        sim.register(OTHER)
        return sim

    def run_one(self, sim, req):
        out = []
        sim.run([req], out.append)
        self.assertEqual(len(out), 1)
        self.assertEqual(C.errors("RunRecord", out[0]), [])
        return out[0]


class TestConversation(TwinBase):
    def setUp(self):
        self.w = feasible_world("buyer_is_paid")
        self.res = self.w["hidden"]["reservation"]

    def test_close_at_the_last_offer(self):
        rec = self.run_one(self.sim(rate_seller(int(self.res + 25)), accept_offer_buyer), request(self.w, STRONG))
        self.assertEqual(rec["ended_by"], "buyer_accept")
        self.assertEqual(referee_call(rec)["sold"], 1)
        self.assertEqual(referee_call(rec)["price"], self.res + 25)
        self.assertEqual(rec["turns"][0], {"i": 0, "role": "agent", "text": STRONG["initial_message"],
                                           "tool_calls": [], "message_id": "r1-m0"})
        self.assertEqual(rec["turns"][1]["text"], self.w["opening"])
        self.assertEqual(rec["turns"][-1]["role"], "buyer")

    def test_code_vetoes_an_accept_past_the_reservation(self):
        rec = self.run_one(self.sim(rate_seller(int(self.res - 200)), accept_offer_buyer), request(self.w, STRONG))
        self.assertEqual(rec["ended_by"], "buyer_walk")
        self.assertEqual((referee_call(rec)["sold"], referee_call(rec)["veto"]), (0, "past_reservation"))

    def test_only_the_buyer_decides(self):
        def seller(req, k):
            return f"Rate is {int(self.res + 50)}.\nACCEPT {int(self.res + 50)}"
        rec = self.run_one(self.sim(seller, accept_offer_buyer), request(self.w, STRONG))
        first_agent = next(t for t in rec["turns"] if t["role"] == "agent" and "ACCEPT" in t["text"])
        self.assertGreater(len(rec["turns"]), first_agent["i"] + 1, "a seller ACCEPT ended the call")
        self.assertEqual((referee_call(rec)["sold"], referee_call(rec)["veto"]), (0, "seller_solicited"))

    def test_cap_counts_buyer_messages(self):
        rec = self.run_one(self.sim(rate_seller(1), lambda r, k: "Hmm, tell me more."), request(self.w, STRONG, cap=3))
        self.assertEqual(rec["ended_by"], "cap")
        self.assertEqual(sum(t["role"] == "buyer" for t in rec["turns"]), 3)
        self.assertIsNone(referee_call(rec))

    def test_buyer_sees_a_state_block_and_seller_never_does(self):
        sim = self.sim(rate_seller(int(self.res)), accept_offer_buyer)
        self.run_one(sim, request(self.w, STRONG))
        for c in self.script_calls():
            text = " ".join(m["content"] for m in c["req"]["messages"])
            if "<simulator>" in c["req"]["system"]:
                self.assertIn("[STATE]", c["req"]["messages"][-1]["content"])
            else:
                self.assertNotIn("[STATE]", text)
                self.assertNotIn(str(self.res), c["req"]["system"])  # the reservation never reaches the seller

    def script_calls(self):
        return self._stub.calls

    def sim(self, seller, buyer, **kw):  # keep the StubLLM for script_calls
        s, self.script = stub(seller, buyer)
        self._stub = s
        sim = TwinSim("stub", stub=s, seller_model=H, **kw)
        sim.register(STRONG)
        sim.register(OTHER)
        return sim

    def test_env_error_on_a_backend_failure(self):
        sim = self.sim(rate_seller(1), accept_offer_buyer)
        self._stub.fn = None  # every request misses
        rec = self.run_one(sim, request(self.w, STRONG))
        self.assertEqual((rec["status"], rec["ended_by"]), ("env_error", "error"))

    def test_unknown_prompt_is_refused(self):
        sim = TwinSim("stub", stub=stub(rate_seller(1), accept_offer_buyer)[0])
        with self.assertRaises(KeyError):
            sim.run([request(self.w, STRONG)], lambda r: None)


class TestReplay(TwinBase):
    def test_prefix_replay_reproduces_the_prefix_byte_for_byte(self):
        w = feasible_world("buyer_is_paid")
        res = w["hidden"]["reservation"]

        def seller(req, k):
            if "read back" in req["system"]:
                return f"Reading back: detention paid after two hours, rate {int(res + 10)} all-in."
            return "We pay fast. Load is yours if you want it." if k < 3 else f"{int(res - 300)} is the rate."

        def buyer(req, k):
            nums = [float(x.replace(",", "")) for x in NUM.findall(last_user(req).split("[STATE]")[0])]
            return f"ACCEPT {nums[-1]:g}" if nums else "Still waiting on a number."
        sim = self.sim(seller, buyer)
        rec = self.run_one(sim, request(w, STRONG, cap=8))
        self.assertEqual(rec["ended_by"], "buyer_walk")  # STRONG ends below the floor: the replay must change it
        pivot = 4  # the prefix holds model-made turns (2, 3), which the candidate arm would have written differently
        self.assertEqual(rec["turns"][pivot]["role"], "agent")
        self.assertEqual(rec["turns"][2]["text"], "We pay fast. Load is yours if you want it.")
        reps = sim.replay(rec, pivot, {"arm": "candidate", "slot": OTHER["slot"], "prompt_hash": OTHER["prompt_hash"]}, 3)
        self.assertEqual(len(reps), 3)
        ids = set()
        for r in reps:
            self.assertEqual(C.errors("RunRecord", r), [])
            self.assertEqual(C.canonical_json(r["turns"][:pivot]), C.canonical_json(rec["turns"][:pivot]))
            self.assertIn("Reading back", r["turns"][pivot]["text"])
            self.assertEqual(r["ended_by"], "buyer_accept")
            ids.add(r["req_id"])
        self.assertEqual(len(ids), 3)
        self.assertNotIn(rec["req_id"], ids)
        with self.assertRaises(ValueError):
            sim.replay(rec, len(rec["turns"]), {"arm": "candidate", "slot": "x", "prompt_hash": OTHER["prompt_hash"]}, 1)


class TestRunAndCapacity(TwinBase):
    def test_every_request_reports_once_within_capacity(self):
        w = feasible_world("buyer_is_paid")
        sim = self.sim(rate_seller(int(w["hidden"]["reservation"])), accept_offer_buyer, concurrency=3)
        reqs = [request(w, STRONG if i % 2 else OTHER, rid=f"r{i}", arm="champion" if i % 2 else "candidate")
                for i in range(12)]
        out = []
        sim.run(reqs, out.append)
        self.assertEqual(sorted(r["req_id"] for r in out), sorted(r["req_id"] for r in reqs))
        self.assertLessEqual(self.script.peak, 3)
        cap = sim.capacity()
        self.assertEqual(set(cap), {"concurrency", "pairs_per_min"})
        self.assertEqual(cap["concurrency"], 3)
        self.assertEqual(sim.name, "twin")


class TestInsideFakeHR(unittest.TestCase):
    def test_twin_conversation_fn_runs_inside_fake_hr(self):
        from assets.fake_hr import FakeHappyRobot
        w = feasible_world("buyer_is_paid")
        res = w["hidden"]["reservation"]

        def seller(req, k):
            return f"We pay {int(res + 25)} all-in." if k >= 1 else "Yes, the load is open."
        s, _ = stub(seller, accept_offer_buyer)
        f = FakeHappyRobot(conversation=twin_conversation_fn(LLMBackend("stub", stub=s)), sleep=lambda x: None)
        call = lambda m, p, b=None, q=None, e=200: (lambda r: (self.assertEqual(r.status, e, r.json), r.json)[1])(
            f.request(m, p, body=b, query=q))
        wid = call("GET", "/workflows/")["data"][0]["id"]
        main = call("GET", f"/workflows/{wid}/branches")[0]
        fork = call("POST", f"/branches/{main['id']}/fork", {"name": "coach/sim-test"}, e=201)
        prompt = next(n for n in call("GET", f"/branches/{fork['id']}")["nodes"] if n["type"] == "prompt")
        body = compile_scenario(w, 8, {"mode": "all"}, agent_pid=prompt["persistent_id"])
        sc = call("POST", f"/branches/{fork['id']}/e2e-scenarios", body, e=201)["scenario"]
        rid = call("POST", f"/branches/{fork['id']}/e2e-scenarios/{sc['persistent_id']}/run", {}, e=202)["scenarioRunId"]
        for _ in range(10):
            row = next(r for r in call("GET", f"/branches/{fork['id']}/e2e-scenarios/{sc['persistent_id']}/runs",
                                       q={"limit": 20})["runs"] if r["id"] == rid)
            if row["result_state"] not in ("waiting", "generating"):
                break
        self.assertNotEqual(row["result_state"], "failed", row.get("error_message"))
        sess = call("GET", f"/runs/{row['target_run_id']}/sessions")["data"]
        msgs = call("GET", f"/sessions/{sess[0]['id']}/messages", q={"sort": "asc"})["data"]
        text = [m["content"] for m in msgs]
        self.assertIn(f"ACCEPT {int(res + 25)}", text[-1])
        self.assertEqual(msgs[1]["content"], w["opening"])
        data = f.runs[row["target_run_id"]]["data"]  # the prompt node's output data, as the fake stores it
        self.assertEqual((data.get("outcome"), data.get("amount")), ("sale", res + 25))

    def test_fn_signature(self):
        s, _ = stub(rate_seller(1), lambda r, k: "WALK reason=price")
        fn = twin_conversation_fn(LLMBackend("stub", stub=s))
        out = fn({"prompt_rendered": "You sell.", "prompt_md": "You sell.", "initial_message": "Hi.", "model": None},
                 {"name": "zz@8", "adversarial_prompt": "<simulator>You are a buyer.</simulator>",
                  "opening_message": "Who is this?", "max_adversary_messages": 8, "mode": "agent_isolated",
                  "inputs": {}, "northstars": [{"persistent_id": "n1", "name": "Closes the sale", "category": "notes"}]},
                 random.Random(0))
        self.assertEqual([m["role"] for m in out["messages"]][:2], ["assistant", "user"])
        self.assertEqual(out["outcome"]["outcome"], "no_sale")
        self.assertEqual(out["remarks"][0]["grade"], "failed")


if __name__ == "__main__":
    unittest.main()
