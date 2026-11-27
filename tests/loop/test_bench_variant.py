"""coach.py bench variant (team8-live roles/GENERATOR.md Check): one line per PR, REBASE on a stale bundle,
TRAIN-only bundles, a scrubbed, capped subprocess outside the repo, never --world live."""
import contextlib
import io
import json
import os
import pathlib
import tempfile
import unittest
from unittest import mock

from coach.loop import variants as B
from coach.stubs import StubAdapter
from tests.loop import helpers as H

ROOT = pathlib.Path(__file__).resolve().parents[2]
LEAD = '''import json, sys
d = json.load(sys.stdin)
seen, cited = set(), []
for w in d["windows"]:
    t = next((t for t in w["turns"] if t["i"] == w["pivot_i"]), None)
    if w["archetype"] in seen or t is None or not t["text"].strip():
        continue
    seen.add(w["archetype"])
    cited.append({"req_id": w["req_id"], "i": t["i"], "quote": t["text"][:60], "archetype": w["archetype"]})
    if len(cited) == 2:
        break
mode = d["windows"][0]["mode"]
print(json.dumps([{"card_id": "lead-1", "mode": mode, "share": 0.5, "cause": mode,
                   "op": {"op": "ADD", "text": "Before you end the call, ask the buyer to confirm the booking."},
                   "cited": cited, "predict": {"repair": 0.4, "lift_pp": 10.0}}]))
'''


def variant(root, handle, code):
    d = os.path.join(root, handle)
    os.makedirs(d)
    with open(os.path.join(d, "__main__.py"), "w", encoding="utf-8") as f:
        f.write(code)
    return d


def champion(ph="a" * 64):
    return {"id": "v0", "prompt_hash": ph, "paragraphs": H.V0}


class Bundles(unittest.TestCase):
    def test_bundles_are_train_only_and_stale_ones_say_rebase(self):
        tmp = tempfile.mkdtemp()
        w = H.world("tr-prober-0", "prober", "TRAIN")
        with self.assertRaises(B.BenchError):
            B.write_bundle(os.path.join(tmp, "x"), "x", champion(), [], {"q": H.world("se-a-0", "prober", "SELECT")})
        B.write_bundle(os.path.join(tmp, "r1"), "r1", champion(), [], {"q": w})
        B.write_bundle(os.path.join(tmp, "r2"), "r2", champion("b" * 64), [], {"q": w})
        b1 = B.load_bundle(os.path.join(tmp, "r1"))
        self.assertEqual(B.stale(os.path.join(tmp, "r1"), b1), "r2")
        self.assertIsNone(B.stale(os.path.join(tmp, "r2"), B.load_bundle(os.path.join(tmp, "r2"))))
        with open(os.path.join(tmp, "r2", B.BUNDLE), encoding="utf-8") as f:
            body = json.load(f)
        body["worlds"]["q"]["split"] = "LOCK"                       # a hand-edited bundle is refused on read
        with open(os.path.join(tmp, "r2", B.BUNDLE), "w", encoding="utf-8") as f:
            json.dump(body, f)
        with self.assertRaises(B.BenchError):
            B.load_bundle(os.path.join(tmp, "r2"))

    def test_cli_prints_rebase_and_refuses_live(self):
        from coach.loop import cli as CLI
        tmp = tempfile.mkdtemp()
        w = H.world("tr-prober-0", "prober", "TRAIN")
        B.write_bundle(os.path.join(tmp, "rounds", "r1"), "r1", champion(), [], {"q": w})
        B.write_bundle(os.path.join(tmp, "rounds", "r2"), "r2", champion("b" * 64), [], {"q": w})
        variant(os.path.join(tmp, "variants"), "lead", "print('[]')\n")

        def run(world, bundle):
            a = CLI.parser().parse_args(["bench", "variant", "--world", world, "--bundle", bundle, "--variant", "lead",
                                         "--variants-dir", os.path.join(tmp, "variants")])
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                return CLI.cmd_bench(a, StubAdapter(), "stub"), buf.getvalue()
        rc, out = run("fake", os.path.join(tmp, "rounds", "r1"))
        self.assertEqual(rc, 1)
        self.assertIn("REBASE: champion changed", out)
        rc, out = run("live", os.path.join(tmp, "rounds", "r2"))
        self.assertEqual(rc, 2)
        self.assertIn("never --world live", out)


class Subprocess(unittest.TestCase):
    def test_scrubbed_env_outside_the_repo_and_skips(self):
        tmp = tempfile.mkdtemp()
        probe = variant(tmp, "probe", "import json, os, sys\nsys.stdin.read()\n"
                                      "print(json.dumps({'env': sorted(os.environ), 'cwd': os.getcwd()}))\n")
        log = []
        with mock.patch.dict(os.environ, {"HAPPYROBOT_API_KEY": "secret"}):
            self.assertEqual(B.run_variant(probe, {}, log=log), [])   # a dict without cards is no card list
        self.assertEqual(log[0]["event"], "variant_skipped")
        envp = variant(tmp, "envp", "import os, sys\nsys.stdin.read()\n"
                                     "if 'HAPPYROBOT_API_KEY' in os.environ:\n    sys.exit(3)\n"
                                     f"if os.path.abspath(os.getcwd()).startswith({str(ROOT)!r}):\n    sys.exit(4)\n"
                                     "print('[]')\n")
        log = []
        with mock.patch.dict(os.environ, {"HAPPYROBOT_API_KEY": "secret"}):
            self.assertEqual(B.run_variant(envp, {}, log=log), [])
        self.assertEqual(log, [])                                   # ran clean: no key reached it
        boom = variant(tmp, "boom", "raise SystemExit('boom')\n")
        log = []
        self.assertEqual(B.run_variant(boom, {}, log=log), [])
        self.assertIn("exit 1", log[0]["reason"])
        slow = variant(tmp, "slow", "import time\ntime.sleep(5)\n")
        log = []
        self.assertEqual(B.run_variant(slow, {}, wall_s=1, log=log), [])
        self.assertIn("timeout", log[0]["reason"])
        with self.assertRaises(B.BenchError):
            B.variant_dir(tmp, "../x")


class EndToEnd(unittest.TestCase):
    def test_bench_variant_prints_one_result_line_on_the_fake_world(self):
        from coach.loop import cli as CLI, wiring
        tmp = tempfile.mkdtemp()
        env = {"COACH_FAKE_IMPL": "hr", "COACH_LLM": "stub", "COACH_LEDGER": os.path.join(tmp, "ledger.jsonl")}
        with mock.patch.dict(os.environ, env):
            adapter, _ = wiring.build_adapter("fake")
            e = wiring.build_env("fake", adapter)
            pr = CLI.build_prereg(adapter, e["worlds"], CLI.planner.plan(3), policy=e["policy"])
            comp = wiring.make_composer(e, pr, e["twin"])
            snap = adapter.read_agent("main")
            champ = {"id": "v0", "slot": "main", "paragraphs": snap["paragraphs"],
                     "prompt_hash": e["prompt"].prompt_hash(snap["paragraphs"])}
            recs, world_of = comp.train(champ)
            B.write_bundle(os.path.join(tmp, "rounds", "r1"), "r1", champ, recs, world_of)
            variant(os.path.join(tmp, "variants"), "lead", LEAD)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = CLI.main(["bench", "variant", "--world", "fake", "--bundle", os.path.join(tmp, "rounds", "r1"),
                               "--variant", "lead", "--variants-dir", os.path.join(tmp, "variants")])
        out = buf.getvalue()
        self.assertEqual(rc, 0, out)
        line = [ln for ln in out.splitlines() if ln.startswith("bench variant lead on r1: ")]
        self.assertEqual(len(line), 1, out)
        self.assertRegex(line[0], r"variant 1/1 finalists, top lead-1 repair \d\.\d\d vs placebo \d\.\d\d \(n \d+\); "
                                  r"main \d+/\d+ finalists, top \S+ repair .*; result (WIN|LOSE|TIE) \([+-]\d+\.\d pp\)$")


if __name__ == "__main__":
    unittest.main()
