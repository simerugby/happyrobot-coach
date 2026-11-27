"""Tier planner (STRATEGY §4 "Tiers") and the bundle trigger. Every constant names its source.

tau = completed platform pairs per minute measured in the pilot.
"""
import datetime as _dt
import math
import os

from . import panel

TIER_A_TAU = 3.0             # STRATEGY §4: tier A at tau >= 3
TIER_B_TAU = 1.0             # STRATEGY §4: tier B at tau 1-3, C below
N_MAX_A = 120                # STRATEGY §4 tier A; B03-B04 simulated at n_max 120
B_WINDOW_MIN = 25            # STRATEGY §4 tier B: n_max is what fits in 25 minutes
S06_MEAN_PAIRS = 56.8        # CONTRACT L5 S06 cross-check: mean pairs for a +20 pt edit, unconstrained
DAY_MINUTES = 225            # STRATEGY §6: iteration 1 at 10:30, hard stop 14:15
TWIN_CONV_PER_MIN_PER_PROC = 75 / 17.18 / 6   # runs/b14-r2: 75 gate conversations in 17.18 min at 6 CLI
                             # processes, the next round's race in parallel (SPIKE §3's 36.5/min assumed 16)
TWIN_PROCS = 6               # bench/procs.py DEFAULT_LIMIT; COACH_TWIN_PROCS overrides
VETO_PAIRS = 20              # STRATEGY §4 tier C: 20-pair platform veto per KEEP
SPEARMAN_MIN = 0.5           # STRATEGY §4 tier C, B15
OPUS_STEP_USD = 0.24         # S07 §2: one diagnose-and-edit step
HAIKU_CONV_USD = 0.00229     # S07 table: Haiku 5.5 cached conversation
CONVS_PER_ITERATION = 650    # B11: ~650 Haiku conversations per iteration
BUNDLE_INCONCLUSIVE = 3      # STRATEGY §4 Bundles: 3 INCONCLUSIVE in a row
BUNDLE_AT = (13, 30)         # STRATEGY §4 Bundles: at 13:30 with fewer than 2 KEEPs
BUNDLE_MIN_KEEPS = 2
DAY_CAP_USD = 60.0           # DECISIONS M1: the coach's Claude spend is capped at $60 for the day (B11)


def mean_pairs(n_max):
    """Pairs per decision, re-derived (REVIEW-FINDINGS #4 #40): no KEEP before every panel scenario ran once,
    so a decision takes at least the panel (about n_max / 2) and at least S06's +20 pt mean; at most n_max."""
    return min(int(n_max), max(panel.scenarios(n_max), math.ceil(S06_MEAN_PAIRS)))


def twin_procs():
    try:
        return max(1, int(os.environ.get("COACH_TWIN_PROCS") or TWIN_PROCS))
    except ValueError:
        return TWIN_PROCS


def twin_pairs_per_min(procs=None):
    """Twin gate pairs per minute at the host's process cap (two conversations per pair)."""
    return (procs or twin_procs()) * TWIN_CONV_PER_MIN_PER_PROC / 2


def plan(tau, minutes=DAY_MINUTES, credits_per_run=None, twin_procs=None):
    """Tier C (GAPS gap 1, b14-r2): n_max is what the measured twin rate fits in B_WINDOW_MIN, as in tier B, so a
    gate that finds no discordant pair still reaches its INCONCLUSIVE n_max verdict inside the window."""
    tau = float(tau)
    twin_ppm = twin_pairs_per_min(twin_procs)
    if tau >= TIER_A_TAU:
        tier, engine, n_max, bundles = "A", "platform", N_MAX_A, False
    elif tau >= TIER_B_TAU:
        tier, engine, n_max, bundles = "B", "platform", max(1, math.floor(tau * B_WINDOW_MIN)), True
    else:
        tier, engine, n_max, bundles = "C", "twin", min(N_MAX_A, max(1, math.floor(twin_ppm * B_WINDOW_MIN))), True
    gate_ppm = tau if engine == "platform" else twin_ppm
    pairs_per_decision = mean_pairs(n_max)
    fit = math.floor(minutes * gate_ppm / pairs_per_decision) if gate_ppm > 0 else 0
    usd = OPUS_STEP_USD + CONVS_PER_ITERATION * HAIKU_CONV_USD
    if engine == "twin":
        usd += 2 * pairs_per_decision * HAIKU_CONV_USD
    decision_cap = math.floor(DAY_CAP_USD / usd)   # planned day cost <= DAY_CAP_USD
    decisions = min(fit, decision_cap)
    platform_runs = 2 * (pairs_per_decision if engine == "platform" else VETO_PAIRS)
    credits = None if credits_per_run is None else platform_runs * float(credits_per_run)
    return {"tau": tau, "tier": tier, "engine": engine, "n_max": n_max, "bundles": bundles,
            "label": "TWIN" if engine == "twin" else "PLATFORM", "minutes": minutes,
            "pairs_per_decision": pairs_per_decision, "decisions": decisions, "decisions_fit": fit,
            "decision_cap": decision_cap,
            "needs": {"spearman_min": SPEARMAN_MIN, "veto_pairs": VETO_PAIRS} if tier == "C" else {},
            "cost": {"usd_per_iteration": round(usd, 4), "usd_per_day": round(usd * decisions, 2),
                     "day_cap_usd": DAY_CAP_USD,
                     "platform_runs_per_iteration": platform_runs, "hr_credits_per_iteration": credits}}


def format_plan(p):
    c = p["cost"]
    lines = [f"tau {p['tau']:.2f} pairs/min -> tier {p['tier']}, gate on {p['label']}, n_max {p['n_max']}, "
             f"bundles {'on' if p['bundles'] else 'off'}, ~{p['pairs_per_decision']} pairs/decision, "
             f"{p['decisions']} decisions in {p['minutes']} min"]
    if p["tier"] == "C":
        lines.append(f"tier C needs twin-platform Spearman >= {SPEARMAN_MIN} (B15), else the twin only screens; "
                     f"the {VETO_PAIRS}-pair platform veto is not built (REVIEW-FINDINGS #9), so a tier C KEEP is "
                     f"twin-only and never auto-promoted")
    credits = ("unmeasured (probe K6)" if c["hr_credits_per_iteration"] is None
               else f"{c['hr_credits_per_iteration']:g}")
    lines.append(f"cost: ${c['usd_per_iteration']:.2f}/iteration (Opus step ${OPUS_STEP_USD} + "
                 f"{CONVS_PER_ITERATION} Haiku conv x ${HAIKU_CONV_USD}"
                 f"{' + twin gate' if p['engine'] == 'twin' else ''}), ${c['usd_per_day']:.2f}/day over "
                 f"{p['decisions']} iterations; HR {c['platform_runs_per_iteration']} runs/iteration, "
                 f"credits {credits}")
    lines.append(f"day cap: ${c['day_cap_usd']:.2f} (DECISIONS M1) -> at most {p['decision_cap']} decisions "
                 f"(time fits {p['decisions_fit']}); the loop stops at the cap or when spend + "
                 f"${c['usd_per_iteration']:.2f} would pass it")
    return "\n".join(lines)


def _hm(ts):
    t = ts if isinstance(ts, _dt.datetime) else _dt.datetime.fromisoformat(str(ts).replace("Z", "+00:00"))
    return (t.hour, t.minute)


def bundle_due(tier, inconclusive_streak, now, keeps):
    """STRATEGY §4 Bundles: 3 INCONCLUSIVE in a row, tier B/C, or at 13:30 with fewer than 2 KEEPs.
    `now` is the event's local wall clock (an ISO string or datetime)."""
    if tier in ("B", "C") or inconclusive_streak >= BUNDLE_INCONCLUSIVE:
        return True
    return now is not None and _hm(now) >= BUNDLE_AT and keeps < BUNDLE_MIN_KEEPS
