"""World construction for coach.py: `--world fake|live` -> adapter (+ simulators and Ports for run/lock).

fake: the L1 adapter on assets.fake_hr when coach.hr is merged; COACH_FAKE_IMPL=stub (or an unmerged
      coach.hr) uses coach.stubs instead, and the `world:` line says which.
live: the L1 adapter on RestTransport; needs HAPPYROBOT_API_KEY (read from the environment only).
The other lanes are imported here, lazily, by the names CONTRACT.md freezes; a missing one is reported
by name and nothing runs.
"""
import importlib
import os

from .. import contracts
from ..stubs import StubAdapter, StubSimulator
from . import transcripts

CLUSTERS = {"us": "https://platform.happyrobot.ai/api/v2"}  # assets/probe/probe.py CLUSTERS; eu read from there


class WorldError(Exception):
    """The world cannot be built; the message says what to do. coach.py exits 2."""


def stub_worlds():
    """Synthetic archetype-disjoint worlds for the stub world (L3 loads the real bank from assets/buyers)."""
    out = {}
    for split, archs in (("TRAIN", ("prober", "walker")), ("SELECT", ("haggler", "stall")),
                         ("LOCK", ("haggler", "stall")), ("OOD", ("ghost",))):
        ws = []
        for a in archs:
            for i in range(3):
                w = contracts.example("World")
                w.update(world_id=f"{split.lower()}-{a}-{i}", split=split, archetype=a)
                ws.append(w)
        out[split] = ws
    return out


def _hr():
    try:
        return importlib.import_module("coach.hr")
    except ImportError as e:  # pragma: no cover - coach.hr exists from L0
        raise WorldError(f"coach.hr does not import: {e}")


def compile_fn():
    """L3's compile_scenario: the adapter builds every E2E scenario body with it, so a live scenario carries the
    twin protocol (ACCEPT <price> / WALK) instead of raw persona JSON (REVIEW-FINDINGS, outside the 51)."""
    try:
        from ..sim import compile_scenario
    except Exception as e:  # pragma: no cover - coach.sim exists from L3
        raise WorldError(f"coach.sim (L3) does not import: {e}")
    return compile_scenario


class ModelMap:
    """The adapter as PlatformSim sees it: start() sends the platform name the adversary probe found for each
    pre-registered model (None: the platform's own adversary, REVIEW-FINDINGS #26). Everything else passes
    through. The twin keeps the pre-registered names."""

    def __init__(self, adapter, mapping=None):
        self._adapter, self.mapping = adapter, dict(mapping or {})

    def start(self, slot, scenario_pid, inputs, adversary_model=None):
        return self._adapter.start(slot, scenario_pid, inputs, self.mapping.get(adversary_model, adversary_model))

    def __getattr__(self, name):
        return getattr(self._adapter, name)


def build_adapter(world):
    """-> (adapter, label)."""
    if world == "fake":
        impl = os.environ.get("COACH_FAKE_IMPL", "hr")
        hr = _hr() if impl == "hr" else None
        if hr is not None and hasattr(hr, "detect") and hasattr(hr, "FakeTransport"):
            try:
                return hr.detect(hr.FakeTransport(), compile_fn=compile_fn()), "fake (coach.hr on assets.fake_hr)"
            except Exception as e:
                raise WorldError(f"coach.hr fake adapter failed ({e!r}); COACH_FAKE_IMPL=stub uses coach.stubs")
        why = "COACH_FAKE_IMPL=stub" if impl == "stub" else "coach.hr not merged"
        return StubAdapter(), f"fake (coach.stubs.StubAdapter: {why})"
    if world == "live":
        if not os.environ.get("HAPPYROBOT_API_KEY"):
            raise WorldError("--world live needs HAPPYROBOT_API_KEY in the environment (never on the command line)")
        hr = _hr()
        if not (hasattr(hr, "detect") and hasattr(hr, "RestTransport")):
            raise WorldError("--world live needs coach.hr (L1) merged: detect, RestTransport")
        base = os.environ.get("HAPPYROBOT_BASE_URL", CLUSTERS["us"])
        return hr.detect(hr.RestTransport(base), compile_fn=compile_fn()), f"live ({base})"
    raise WorldError(f"unknown world {world!r}: fake or live")


LANES = {"coach.gate": ("decide", "lock_report", "robust_pick"), "coach.score": ("score",),
         "coach.prompt": ("apply", "prompt_hash"), "coach.sim": ("TwinSim", "PlatformSim"),
         "coach.ledger": ("append",)}


def lanes():
    """The merged lanes' functions by CONTRACT name, or WorldError naming every missing one."""
    got, missing = {}, []
    for mod, names in LANES.items():
        try:
            m = importlib.import_module(mod)
        except Exception:  # not merged, or mid-edit in a shared tree: either way not usable
            missing += [f"{mod}.{n}" for n in names]
            continue
        for n in names:
            if hasattr(m, n):
                got[n] = getattr(m, n)
            else:
                missing.append(f"{mod}.{n}")
    if missing:
        raise WorldError("lanes not merged yet: " + ", ".join(missing))
    return got


def stub_sims(seed=0):
    return (StubSimulator(seed=seed, name="platform", concurrency=8),
            StubSimulator(seed=seed + 1, name="twin", concurrency=16))


# ------------------------------------------------------------------ the Ports builder (run / lock)
CAPS = [8, 20]                                          # STRATEGY §5 default: caps 8 and 20 (R04)
ADVERSARY_MODELS = ["claude-haiku-5-5", "claude-sonnet-5-5"]   # STRATEGY §4: 2 adversary models
PLATFORM_CONCURRENCY = 10   # STRATEGY §6 09:20 pilot "3 then 10 concurrent"; B10 placeholder until measured


def platform_concurrency():
    """E2E runs in flight on the platform: COACH_PLATFORM_CONCURRENCY (the pilot's measured allowance), else
    PLATFORM_CONCURRENCY. PlatformSim's pairs/min is linear in it on the fake (bench/N11-PROFILE.md)."""
    try:
        n = int(os.environ.get("COACH_PLATFORM_CONCURRENCY") or PLATFORM_CONCURRENCY)
    except ValueError:
        return PLATFORM_CONCURRENCY
    return n if n >= 1 else PLATFORM_CONCURRENCY


def _policy(world):
    if world == "fake":
        from .fakeworld import fake_policy
        return fake_policy(), "fake policy (assets/fake_hr prices)"
    path = os.environ.get("COACH_POLICY")
    if not path or not os.path.exists(path):
        raise WorldError("--world live needs COACH_POLICY=<the day's policy.json> (K1: floor, list, ladder)")
    import json
    with open(path, encoding="utf-8") as f:
        return {k: v for k, v in json.load(f).items() if k != "notes"}, path


def transcripts_dir():
    """runs/transcripts/ beside the ledger (CONTRACT layout; COACH_LEDGER moves both)."""
    from ..ledger import chain
    return os.path.join(os.path.dirname(os.path.abspath(str(chain.default_path()))), "transcripts")


def build_env(world, adapter, *, sleep=None):
    """Everything run/lock compose, before the pre-registration: the merged lanes, simulators, policy, worlds.
    Builds and reads only; nothing is written to a slot, a run or a file."""
    import time
    L = lanes()
    from .. import brain, gate, ledger, prompt, score as S
    from ..sim import PlatformSim, TwinSim, worlds as W
    policy, policy_src = _policy(world)
    backend = os.environ.get("COACH_LLM", "stub").strip().lower() or "stub"
    fake_brain = world == "fake" and backend == "stub" and not os.environ.get("COACH_LLM_STUB")
    if world == "live" and backend == "stub":
        raise WorldError("--world live runs the brain and the twin on a model: COACH_LLM=cli or api")
    sleep = sleep or (time.sleep if world == "live" else (lambda s: None))
    store = transcripts.Store(transcripts_dir())     # every conversation -> runs/transcripts/<req_id>.json
    models = ModelMap(adapter)                       # filled by stages.adversaries before the pilot (#26)
    platform = transcripts.Recording(PlatformSim(models, concurrency=platform_concurrency(), sleep=sleep,
                                                 poll_s=5.0 if world == "live" else 0.0), store)
    if fake_brain:
        from .fakeworld import FakeTwin, brain_llm
        twin, llm_for, label = FakeTwin(), brain_llm, "fakeworld.FakeTwin + fake-brain (no model)"
    else:
        twin, llm_for, label = TwinSim(backend), None, f"TwinSim({backend}) + brain on {backend}"
        if backend == "cli":   # N11: one host-wide cap on claude processes (coach.loop.width)
            from . import width
            cap, src = width.install()
            label += f" (claude processes <= {cap}, {src})" if cap else f" ({src})"
    twin = transcripts.Recording(twin, store)
    base = adapter.read_agent("main")
    holder = {"prereg": None}

    def score(rec):
        return S.score(rec, holder["prereg"], policy)

    def register_prompt(ph, paragraphs):
        twin.register({"prompt_hash": ph, "prompt_md": prompt.to_md(paragraphs),
                       "initial_message": base.get("initial_message")})

    return {"world": world, "adapter": adapter, "lanes": L, "policy": policy, "policy_src": policy_src,
            "worlds": W.by_split(W.load_worlds()), "platform": platform, "twin": twin, "label": label,
            "llm_for": llm_for, "fake_brain": fake_brain, "base": base, "holder": holder, "score": score,
            "register_prompt": register_prompt, "sleep": sleep, "brain": brain, "gate": gate, "ledger": ledger,
            "prompt": prompt, "taxonomy": brain.system._json("failure_taxonomy.json"), "transcripts": store,
            "model_map": models}


def make_composer(env, prereg, train_sim, propose=None):
    """The round composer on build_env's lanes; `propose` replaces the brain's (bench variant)."""
    from .compose import Composer
    env["holder"]["prereg"] = prereg
    P, b = env["prompt"], env["brain"]
    return Composer(
        train_sim=train_sim, twin=env["twin"], score=env["score"], worlds=env["worlds"], prereg=prereg,
        policy=env["policy"], apply=P.apply, prompt_hash=P.prompt_hash, to_md=P.to_md, lint=P.lint, tag=b.tag,
        cluster=b.cluster, propose=propose or b.propose, verify_quotes=b.verify_quotes,
        make_windows=b.make_windows, taxonomy=env["taxonomy"], base_snapshot=env["base"],
        register_prompt=env["register_prompt"], llm_for=env["llm_for"],
        proposer_label="claude-opus-5-5 fake-brain" if env["fake_brain"] else None,
        model_backend=not env["fake_brain"])


def build_ports(env, *, prereg, aa, tier, panel, git_sha, clock=None):
    """Ports for coach.loop.Coach from build_env's env: tier C gates on the twin, A/B on the platform."""
    from .loop import Ports
    env["holder"]["prereg"] = prereg
    g, P = env["gate"], env["prompt"]
    gate_sim = env["twin"] if tier == "C" else env["platform"]
    composer = make_composer(env, prereg, gate_sim)
    ports = Ports(adapter=env["adapter"], gate_sim=gate_sim, twin=env["twin"], score=env["score"],
                  decide=g.decide, lock_report=g.lock_report, prepare=composer, apply=P.apply,
                  prompt_hash=P.prompt_hash, ledger=env["lanes"]["append"], worlds=env["worlds"], prereg=prereg,
                  aa=aa, tier=tier, sleep=env["sleep"], clock=clock, robust_pick=g.robust_pick,
                  register_prompt=env["register_prompt"], git_sha=git_sha, panel=panel,
                  lint_bundle=composer.lint_bundle)
    return ports, composer
