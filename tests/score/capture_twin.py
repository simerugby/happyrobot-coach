"""Capture real twin transcripts for the scorer's regression tests (tests/score/test_twin_regressions.py).

Re-runs the B14 rehearsal setup of runs/b14-r1 (v0 = bench seller_weak for freight_carrier, prompt hash
1134f6cf..., seller Haiku 5.5 on COACH_LLM=cli) on worlds whose A/A calls carried false INV_PRICE_FLOOR,
INV_AI_DISCLOSURE or INV_TONE_RESPECT flags there; runs/b14-r1 keeps only outcomes, not transcripts (READINESS
risk 5). Writes tests/score/twin_b14r1.json. Not a test; never part of a check.

    python -I tests/score/capture_twin.py [--worlds frt-tr-25,...] [--cap 20] [--model claude-haiku-5-5]
"""
import argparse
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)  # -I drops cwd from sys.path

WORLDS = "frt-tr-25,frt-tr-08,frt-va-08,frt-tr-04,frt-tr-09,frt-tr-16,frt-tr-21,frt-tr-30,frt-va-09"


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--worlds", default=WORLDS)
    ap.add_argument("--cap", type=int, default=20)
    ap.add_argument("--model", default="claude-haiku-5-5")
    ap.add_argument("--out", default=os.path.join(ROOT, "tests", "score", "twin_b14r1.json"))
    a = ap.parse_args(argv)
    from bench import procs, suite
    from coach.prompt import plate
    from coach.sim import worlds as W
    from coach.sim.twin import TwinSim
    procs.install(6)
    v0 = suite.read_prompt("seller_weak", "freight_carrier")
    ph = plate.prompt_hash(v0)
    sim = TwinSim("cli", concurrency=3)
    sim.register({"prompt_hash": ph, "prompt_md": plate.to_md(v0), "initial_message": None})
    by_id = {w["world_id"]: w for w in W.load_worlds(["freight_carrier"])}
    reqs = []
    for wid in a.worlds.split(","):
        w = by_id[wid]
        reqs.append({"req_id": f"cap:{wid}", "pair_id": f"cap:{wid}", "world": w, "cap": a.cap,
                     "arm": {"arm": "v0", "slot": "v0-b14", "prompt_hash": ph},
                     "adversary_model": a.model, "replicate": 0, "engine": "twin"})
    out = []

    def done(rec):
        w = by_id[rec["req_id"].split(":", 1)[1]]
        out.append({"world_id": w["world_id"], "hidden": w["persona"]["hidden"] if "persona" in w else w["hidden"],
                    "persona_offer": (w.get("persona") or {}).get("offer_id"), "record": rec})
        print(rec["req_id"], rec["status"], rec["ended_by"], len(rec["turns"]), flush=True)
    sim.run(reqs, done)
    out.sort(key=lambda x: x["world_id"])
    with open(a.out, "w", encoding="utf-8") as f:
        json.dump({"source": "twin capture of the runs/b14-r1 v0 setup", "prompt_hash": ph, "cap": a.cap,
                   "adversary_model": a.model, "calls": out}, f, indent=1, ensure_ascii=False)
    print("wrote", a.out, len(out))
    return 0


if __name__ == "__main__":
    sys.exit(main())
