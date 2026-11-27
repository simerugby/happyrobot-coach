"""B14 dress rehearsal driver: v0 = seller_weak -> the coach loop inside the time box, the twin playing the
platform (tier C, brain and twin on COACH_LLM=cli) -> LOCK if a KEEP and box time remain -> freeze -> final.md
for `bench/run.py B14 --final`. The loop never sees the blind world.

    python -I bench/rehearsal.py [--box 90] [--out runs/b14] [--tau 0.5] [--check]

The coach runs as coach.py would (coach.loop.cli cmd_run, cmd_lock, cmd_freeze), in one process because the fake
adapter keeps its state in memory. The driver adds only what the rehearsal needs:
  - v0 written into the fake's main slot: bench seller_weak rendered for BENCH_DOMAIN, no opening message
    (that domain's buyer speaks first);
  - worlds narrowed to BENCH_DOMAIN (a seller prompt sells one product); each record scored under its own
    world's price authority (suite.world_policy); the policy's fact sheet is the domain catalog;
  - live claude processes capped host-wide (bench.procs, COACH_TWIN_PROCS);
  - the box: rounds start only before its end; at the end the running gate halts (no verdict) and a
    speculative next round gets no new conversations.
Writes into --out: loop/ (journal, prereg), ledger.jsonl (COACH_LEDGER), final.md, rehearsal.json.
"""
import argparse
import datetime as _dt
import json
import os
import sys
import threading
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)  # -I drops cwd from sys.path


def domain_policy(base, domain):
    from bench import suite
    pk = suite._pack(domain)
    pol = dict(base)
    pol.update(price_direction=pk["price_direction"], floor_price=None, ceiling_price=None, list_price=None,
               price_ladder=[], max_discount_pct=None, required_lines=[], allowed_terms=[],
               fact_sheet=suite.seller_vars(domain)["catalog"])
    return pol


def main(argv=None):
    ap = argparse.ArgumentParser(prog="bench/rehearsal.py")
    ap.add_argument("--box", type=float, default=90.0, help="time box in minutes (BENCHMARK-SPEC B14: 90)")
    ap.add_argument("--out", default=os.path.join(ROOT, "runs", "b14"))
    ap.add_argument("--tau", type=float, default=0.5, help="below 1: tier C, the twin plays the platform")
    ap.add_argument("--check", action="store_true", help="set up and print the plan; no conversation runs")
    a = ap.parse_args(argv)
    out = os.path.abspath(a.out)
    os.makedirs(out, exist_ok=True)
    os.environ["COACH_LEDGER"] = os.path.join(out, "ledger.jsonl")
    os.environ.setdefault("COACH_LLM", "cli")

    from bench import procs, suite
    from coach import score as S
    from coach import stubs
    from coach.loop import cli, wiring
    from coach.sim import worlds as W

    t0, t_end = time.monotonic(), time.monotonic() + a.box * 60
    started = _dt.datetime.now().replace(microsecond=0)
    budget = procs.install()
    domain = suite.BENCH_DOMAIN
    adapter, label = wiring.build_adapter("fake")
    v0 = suite.read_prompt("seller_weak", domain)
    base_slot = adapter.make_slot("v0-b14", "main")   # main is protected: v0 lives on a fork the loop bases on
    adapter.write_prompt(base_slot, v0, initial_message="")
    adapter.seal(base_slot, f"v0: bench seller_weak for {domain} (B14 rehearsal)")
    base = adapter.read_agent(base_slot)
    print(f"rehearsal: {label}; v0 seller_weak/{domain} on slot {base_slot} (opening message "
          f"{base.get('initial_message')!r}); box {a.box:g} min from {started:%H:%M:%S}; "
          f"COACH_LLM={os.environ['COACH_LLM']}; claude processes <= {budget.limit}", flush=True)

    boxed = {"over": False}
    orig_env = wiring.build_env

    def build_env(world, ad, **kw):
        env = orig_env(world, ad, **kw)
        env["worlds"] = W.by_split(W.load_worlds([domain]))
        pol = domain_policy(env["policy"], domain)
        env["policy"], env["policy_src"] = pol, f"{domain} pack, per-world price authority"
        twin, holder = env["twin"], env["holder"]
        env["base"] = base

        def register_prompt(ph, paragraphs):
            twin.register({"prompt_hash": ph, "prompt_md": env["prompt"].to_md(paragraphs),
                           "initial_message": base.get("initial_message") or None})
        env["register_prompt"] = register_prompt

        def score(rec):
            req = getattr(twin, "requests", {}).get(rec["req_id"].split("~")[0])
            return S.score(rec, holder["prereg"], suite.world_policy(pol, req["world"]) if req else pol)
        env["score"] = score
        run = twin.run

        def run_boxed(reqs, on_done):
            if boxed["over"] and threading.current_thread().name.startswith("speculate-"):
                raise RuntimeError("time box over: no new conversations for a speculative round")
            return run(reqs, on_done)
        twin.run = run_boxed
        return env
    wiring.build_env = build_env
    orig_ports = wiring.build_ports

    def build_ports(env, **kw):
        ports, composer = orig_ports(env, **kw)
        ports.base_slot = base_slot
        return ports, composer
    wiring.build_ports = build_ports

    orig_install = cli.install_stop
    coach_box = {}

    def install_stop(coach):
        orig_install(coach)
        coach_box["coach"] = coach

        def end():
            boxed["over"] = True
            coach.request_stop("time box")
        tm = threading.Timer(max(0.0, t_end - time.monotonic()), end)
        tm.daemon = True
        tm.start()
    cli.install_stop = install_stop

    state = os.path.join(out, "loop")
    run_args = cli.parser().parse_args(["run", "--world", "fake", "--state", state, "--tau", str(a.tau),
                                        "--until", f"+{max(1, int(a.box))}m"] + (["--check"] if a.check else []))
    rc = cli.cmd_run(run_args, adapter, label)
    t_loop = time.monotonic()
    if a.check:
        return rc
    coach = coach_box.get("coach")
    keeps = len(coach.history) if coach else 0
    summary = {"started": started.isoformat(), "box_min": a.box, "domain": domain, "run_rc": rc,
               "loop_min": round((t_loop - t0) / 60, 2), "rounds_verdicts": len(coach.verdicts) if coach else 0,
               "verdicts": [{k: v.get(k) for k in ("decision", "reason", "k", "m", "L", "pairs")}
                            for v in (coach.verdicts if coach else [])],
               "keeps": keeps, "stopped": coach.stopped if coach else None,
               "stop_reason": coach.stop_reason if coach else None}
    lock_args = cli.parser().parse_args(["lock", "--world", "fake", "--state", state])
    if keeps and time.monotonic() < t_end:
        summary["lock_rc"] = cli.cmd_lock(lock_args, adapter, label)
    else:
        summary["lock_rc"] = None
        print(f"lock: not run ({'no KEEP in the run' if not keeps else 'the box is over'})", flush=True)
    summary["freeze_rc"] = cli.cmd_freeze(cli.parser().parse_args(["freeze", "--world", "fake", "--state", state]),
                                          adapter, label)
    t_done = time.monotonic()
    summary.update(total_min=round((t_done - t0) / 60, 2), freeze_in_box=t_done <= t_end,
                   claude=dict(budget.counts, peak_processes=budget.peak))
    # the final agent: what the champion slot holds after freeze
    from coach.loop.journal import Journal
    slot = Journal(os.path.join(state, "journal.jsonl")).get("slot/bench-A")
    final = adapter.read_agent(slot)["paragraphs"] if slot else v0
    with open(os.path.join(out, "final.md"), "w", encoding="utf-8", newline="\n") as f:
        f.write(stubs.paragraphs_to_md(final) + "\n")
    summary["final_is_v0"] = stubs.paragraphs_to_md(final) == stubs.paragraphs_to_md(v0)
    with open(os.path.join(out, "rehearsal.json"), "w", encoding="utf-8") as f:
        json.dump(summary, f, indent=1, sort_keys=True)
    print("rehearsal: " + json.dumps(summary, sort_keys=True), flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
