"""N11 iteration-speed bench: the four speed KPIs, measured (bench/N11-PROFILE.md holds the before/after table).

    python -I bench/n11.py profile --run runs/b14-r4            KPIs of a finished run (transcripts + ledger)
    python -I bench/n11.py race --mode serial|parallel [--procs 6] [--arms 3] [--worlds 12] [--out DIR]
                                                                one race stage on the real twin (COACH_LLM=cli)
    python -I bench/n11.py platform [--concurrency 4 10 20] [--pairs 40] [--polls 18] [--poll-s 5]
                                                                PlatformSim over the fake HappyRobot, virtual clock
    python -I bench/n11.py row --json A.json [B.json ...]       append the N11 row to bench/results.tsv

KPIs (definitions; every number in the profile comes from one of these functions):
  conversations/min   conversations finished / (last t1 - first t0) of the phase, from the RunRecords
  decisions/hour      VERDICT lines / hours from the PREREG line to the last VERDICT line
  candidates raced in parallel   the most distinct race arms (prompt hashes, placebo excluded) with a
                      conversation in flight at one instant (t0 <= t < t1)
  lost call -> gated edit        VERDICT ts minus the last TRAIN conversation's t1 before that round's race
Exit 0 on a completed measurement, 2 on bad input.
"""
import argparse
import collections
import datetime as _dt
import glob
import json
import os
import re
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)  # -I drops cwd from sys.path

GATE_RE = re.compile(r"^(r\d+)-(.+):p\d+(~\d+)?:(champion|candidate)$")


def _ts(s):
    return _dt.datetime.fromisoformat(str(s).replace("Z", "+00:00"))


def phase_of(req_id):
    """The loop step a RunRecord belongs to, from its req id (scheduler.requests, Composer._reqs, stages)."""
    head = req_id.split(":")[0]
    if head == "aa":
        return "aa"
    if head.startswith("pilot"):
        return "pilot"
    if head.startswith("train-"):
        return "train"
    if "-race-s" in head:
        return "race"
    if "-placebo-s" in head:
        return "placebo"
    if GATE_RE.match(req_id):
        return "gate"
    return "other"


def round_of(req_id):
    m = re.match(r"^(r\d+)-", req_id)
    return m.group(1) if m else None


def load_records(run_dir):
    out = []
    for f in sorted(glob.glob(os.path.join(run_dir, "transcripts", "*.json"))):
        with open(f, encoding="utf-8") as fh:
            r = json.load(fh)
        if r.get("t0") and r.get("t1"):
            out.append(r)
    return out


def load_ledger(run_dir):
    p = os.path.join(run_dir, "ledger.jsonl")
    if not os.path.exists(p):
        return []
    with open(p, encoding="utf-8") as f:
        return [json.loads(ln) for ln in f if ln.strip()]


def rate(recs):
    """{n, span_min, conv_per_min, mean_s, cache_read_share} of a set of RunRecords."""
    if not recs:
        return {"n": 0, "span_min": 0.0, "conv_per_min": 0.0, "mean_s": 0.0, "cache_read_share": None}
    t0 = min(_ts(r["t0"]) for r in recs)
    t1 = max(_ts(r["t1"]) for r in recs)
    span = (t1 - t0).total_seconds() / 60
    u = collections.Counter()
    for r in recs:
        u.update({k: int(v or 0) for k, v in (r.get("usage") or {}).items()})
    tot = u["cache_read"] + u["in"]
    return {"n": len(recs), "span_min": round(span, 2), "conv_per_min": round(len(recs) / span, 2) if span else 0.0,
            "mean_s": round(sum((_ts(r["t1"]) - _ts(r["t0"])).total_seconds() for r in recs) / len(recs), 1),
            "cache_read_share": round(u["cache_read"] / tot, 3) if tot else None}


def max_parallel(recs, key):
    """The most distinct key(rec) values with a record in flight at one instant (t0 <= t < t1)."""
    ev = []
    for r in recs:
        ev.append((_ts(r["t0"]), 1, key(r)))
        ev.append((_ts(r["t1"]), 0, key(r)))   # ends sort before starts at the same instant
    live, best = collections.Counter(), 0
    for _t, kind, k in sorted(ev, key=lambda e: (e[0], e[1])):
        if kind:
            live[k] += 1
        else:
            live[k] -= 1
            if not live[k]:
                del live[k]
        best = max(best, len(live))
    return best


def arm_hash(rec):
    return rec["req_id"].rsplit(":", 1)[-1]


def profile(run_dir):
    recs = load_records(run_dir)
    led = load_ledger(run_dir)
    if not recs:
        raise ValueError(f"no transcripts under {run_dir}/transcripts")
    by = collections.defaultdict(list)
    for r in recs:
        by[phase_of(r["req_id"])].append(r)
    out = {"run": os.path.basename(os.path.normpath(run_dir)), "all": rate(recs),
           "phases": {p: rate(v) for p, v in sorted(by.items())}}
    race = by.get("race", [])
    out["race_parallel_arms"] = max([max_parallel([r for r in race if round_of(r["req_id"]) == n], arm_hash)
                                     for n in {round_of(r["req_id"]) for r in race}] or [0])
    verdicts = [x for x in led if x.get("kind") == "VERDICT"]
    prereg = [x for x in led if x.get("kind") == "PREREG"]
    if prereg and verdicts:
        hours = (_ts(verdicts[-1]["ts"]) - _ts(prereg[0]["ts"])).total_seconds() / 3600
        out["decisions"] = len(verdicts)
        out["decisions_per_hour"] = round(len(verdicts) / hours, 2) if hours else None
    else:
        out["decisions"], out["decisions_per_hour"] = len(verdicts), 0.0
    rounds = []
    for v in verdicts:
        gid_recs = [r for r in by.get("gate", []) if GATE_RE.match(r["req_id"])
                    and GATE_RE.match(r["req_id"]).group(2) == v.get("candidate_id")]
        n = round_of(gid_recs[0]["req_id"]) if gid_recs else None
        rr = [r for r in race + by.get("placebo", []) if round_of(r["req_id"]) == n]
        r_t0 = min((_ts(r["t0"]) for r in rr), default=None)
        r_t1 = max((_ts(r["t1"]) for r in rr), default=None)
        g_t0 = min((_ts(r["t0"]) for r in gid_recs), default=None)
        anchor = r_t0 or g_t0
        trains = [_ts(r["t1"]) for r in by.get("train", []) if anchor and _ts(r["t1"]) <= anchor]
        lost = max(trains) if trains else None
        vt = _ts(v["ts"])
        mins = lambda a, b: round((b - a).total_seconds() / 60, 2) if a and b else None  # noqa: E731
        rounds.append({"round": n, "candidate": v.get("candidate_id"), "decision": (v.get("verdict") or {}).get(
            "decision"), "pairs": (v.get("verdict") or {}).get("pairs"),
            "lost_to_gated_min": mins(lost, vt), "tag_propose_min": mins(lost, r_t0),
            "race_min": mins(r_t0, r_t1), "gate_min": mins(g_t0, vt),
            "gate_conv_per_min": rate(gid_recs)["conv_per_min"]})
    out["rounds"] = rounds
    vals = [r["lost_to_gated_min"] for r in rounds if r["lost_to_gated_min"] is not None]
    out["lost_to_gated_min"] = round(sum(vals) / len(vals), 2) if vals else None
    return out


# ------------------------------------------------------------------ race stage on the real twin
def race_stage(mode, *, procs, arms, n_worlds, out_dir, prompts=None):
    """One Sequential Halving stage (every arm + the placebo on n_worlds TRAIN worlds) on TwinSim(cli), the
    arms either one batch each (`serial`, the pre-N11 race) or all in one batch (`parallel`)."""
    os.environ.setdefault("COACH_LLM", "cli")
    from bench import procs as P
    from bench import suite
    from coach.loop import compose, transcripts
    from coach.sim import TwinSim
    budget = P.install(procs)
    ctx = suite.Ctx.__new__(suite.Ctx)   # only the world and prompt helpers; no prereg or policy reads
    ctx.dry, ctx.disabled = False, set()
    worlds = ctx.worlds("TRAIN", n_worlds)
    names = (prompts or ["seller_weak", "weak_close", "weak_monologue", "greedy", "planted_no_ask"])[:arms + 1]
    twin = TwinSim("cli")                 # rehearsal default: 16 conversation slots under the host process cap
    os.makedirs(out_dir, exist_ok=True)
    store = transcripts.Store(os.path.join(out_dir, "transcripts"))
    sim = transcripts.Recording(twin, store)
    comp = compose.Composer.__new__(compose.Composer)
    comp.prereg = {"caps": [8, 20], "adversary_models": [suite.HAIKU, suite.SONNET]}
    groups = {}
    for i, name in enumerate(names):
        paras = suite.read_prompt(name)
        a = ctx.arm(twin, "champion" if i == 0 else "candidate", paras, slot="twin")
        tag = "n11-placebo-s0" if i == 0 else "n11-race-s0"
        groups[None if i == 0 else name] = comp._reqs(tag, a, worlds, "twin", 0)
    t0 = time.monotonic()
    if mode == "serial":
        for g in [k for k in groups if k is not None] + [None]:
            comp._run(sim, groups[g])
    else:
        comp._run_groups(sim, groups)
    wall = time.monotonic() - t0
    recs = load_records(out_dir)
    m = {"mode": mode, "procs": budget.limit, "peak_procs": budget.peak, "arms": arms, "worlds": len(worlds),
         "conversations": len(recs), "wall_min": round(wall / 60, 2),
         "conv_per_min": round(len(recs) / (wall / 60), 2) if wall else 0.0,
         "env_error": sum(1 for r in recs if r["status"] != "ok"),
         "race_parallel_arms": max_parallel([r for r in recs if "-race-" in r["req_id"]], arm_hash),
         "cache_read_share": rate(recs)["cache_read_share"]}
    with open(os.path.join(out_dir, "race.json"), "w", encoding="utf-8") as f:
        json.dump(m, f, indent=1, sort_keys=True)
    return m


# ------------------------------------------------------------------ PlatformSim over the fake, virtual clock
def platform_e2e(concurrency, *, pairs, polls, poll_s):
    """Pairs/min of PlatformSim at `concurrency` over the fake HappyRobot, whose E2E runs end after `polls` list
    calls; the clock is virtual (each poll sleep advances it by poll_s), so the number is the scheduler's, and
    the CPU seconds are the coach's own cost per run."""
    from bench import suite
    from coach.loop import wiring
    from coach.sim import PlatformSim, platform as PL

    def compile_min(world, cap, grading, **kw):   # the scheduler is under test, not the persona renderer
        return {"name": f"{world['world_id']}@{cap}", "mode": "agent_isolated", "seeds": [],
                "targetEnvironment": "development", "targetAgentNodePersistentId": PL.NIL_UUID,
                "adversarialPrompt": "You are a buyer. " + world["opening"], "maxAdversaryMessages": cap,
                "timeoutSeconds": PL.TIMEOUT_S, "respectBusinessHours": False, "gradingScope": dict(grading)}
    hr = wiring._hr()
    adapter = hr.detect(hr.FakeTransport(), compile_fn=compile_min)
    fake = getattr(getattr(adapter, "t", None) or getattr(adapter, "transport", None), "fake", None)
    if fake is not None and hasattr(fake, "e2e_latency_polls"):
        fake.e2e_latency_polls = polls
    clock = {"t": 0.0}
    sim = PlatformSim(wiring.ModelMap(adapter), concurrency=concurrency, poll_s=poll_s,
                      sleep=lambda s: clock.__setitem__("t", clock["t"] + s))
    slot = adapter.make_slot("n11-bench", "main")
    ws = suite.stub_worlds("SELECT", max(1, pairs // 2))    # schema-valid worlds; no held-out data needed
    arm = {"arm": "champion", "slot": slot, "prompt_hash": "0" * 64}
    reqs = []
    for j in range(2 * pairs):
        w = ws[j % len(ws)]
        reqs.append({"req_id": f"n11-p{j}", "pair_id": f"n11-p{j // 2}", "arm": dict(arm, arm="champion" if j % 2
                     else "candidate"), "world": w, "cap": 8, "adversary_model": "claude-haiku-5-5",
                     "replicate": j // len(ws), "engine": "platform"})
    got = []
    c0 = time.process_time()
    sim.run(reqs, got.append)
    cpu = time.process_time() - c0
    vmin = clock["t"] / 60
    return {"concurrency": concurrency, "runs": len(got), "ok": sum(1 for r in got if r["status"] == "ok"),
            "virtual_min": round(vmin, 2), "pairs_per_min": round(len(got) / 2 / vmin, 2) if vmin else None,
            "ideal_pairs_per_min": round(concurrency * 60.0 / (polls * poll_s) / 2, 2),
            "coach_cpu_ms_per_run": round(1000 * cpu / max(1, len(got)), 1), "run_s": polls * poll_s}


def main(argv=None):
    ap = argparse.ArgumentParser(prog="bench/n11.py")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("profile")
    p.add_argument("--run", required=True)
    r = sub.add_parser("race")
    r.add_argument("--mode", choices=("serial", "parallel"), required=True)
    r.add_argument("--procs", type=int, default=6)
    r.add_argument("--arms", type=int, default=3)
    r.add_argument("--worlds", type=int, default=12)
    r.add_argument("--out")
    q = sub.add_parser("platform")
    q.add_argument("--concurrency", type=int, nargs="+", default=[4, 10, 20])
    q.add_argument("--pairs", type=int, default=40)
    q.add_argument("--polls", type=int, default=18)
    q.add_argument("--poll-s", type=float, default=5.0)
    w = sub.add_parser("row")
    w.add_argument("--json", nargs="+", required=True)
    w.add_argument("--out", default=os.path.join(ROOT, "bench", "results.tsv"))
    a = ap.parse_args(argv)
    if a.cmd == "profile":
        if not os.path.isdir(a.run):
            print(f"no run dir {a.run}")
            return 2
        print(json.dumps(profile(a.run), indent=1, sort_keys=True))
    elif a.cmd == "race":
        out = a.out or os.path.join(ROOT, "runs", f"n11-race-{a.mode}-p{a.procs}")
        if os.path.exists(os.path.join(out, "transcripts")) and os.listdir(os.path.join(out, "transcripts")):
            print(f"{out} already holds transcripts: pick a fresh --out")
            return 2
        print(json.dumps(race_stage(a.mode, procs=a.procs, arms=a.arms, n_worlds=a.worlds, out_dir=out),
                         sort_keys=True))
    elif a.cmd == "platform":
        for c in a.concurrency:
            print(json.dumps(platform_e2e(c, pairs=a.pairs, polls=a.polls, poll_s=a.poll_s), sort_keys=True))
    else:
        from bench import results
        parts = []
        for path in a.json:
            with open(path, encoding="utf-8") as f:
                d = json.load(f)
            parts.append(" ".join(f"{k}={v}" for k, v in sorted(d.items())))
        line = results.append(a.out, "N11", results.git_sha(ROOT), " | ".join(parts),
                              "profile only (bench/N11-PROFILE.md): before/after of conv/min, decisions/h, "
                              "race arms in parallel, lost call -> gated edit min", "PASS")
        print("\t".join(line))
    return 0


if __name__ == "__main__":
    sys.exit(main())
