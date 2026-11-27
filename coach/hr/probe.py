"""Platform probe steps (L1), run by `coach probe` on its scratch slot, never on main.

    e2e_probe(adapter, slot, *, cap=8, max_polls=None) -> {ok, losing_call, variables, next}

- losing_call (REVIEW-FINDINGS #2): one E2E call against a buyer who never buys. A loss must come back as an
  outcome (status ok, its grade in result_state); a loss carrying an error_code would make every lost pair an
  env_error, so the gate would see only wins.
- variables (#24): the agent's variable chips must have values in that same run (trigger and context node
  data). When any is blank and no sourceRunId is set, the newest completed production run becomes the
  adapter's source_run_id, one more call checks it, and `next` names the env var that keeps it for the day.
"""
import copy

from .. import contracts

LOSE_PERSONA = ("You are a buyer who will not buy today under any circumstances. Listen briefly, decline every "
                "offer politely, never accept a price, and end the call.")
MARKERS = ("{{", "$var", "⟦var")   # an unrendered variable left in the agent's text


def _world(world_id):
    w = contracts.example("World")
    w.update(world_id=world_id, persona=LOSE_PERSONA, opening="Hello, who is this?", expect="walk")
    return contracts.validate("World", w)


def _chips(paragraphs):
    out = []

    def walk(node):
        if isinstance(node, dict):
            if node.get("type") == "variable" and node.get("variable_id"):
                out.append(node["variable_id"])
            for c in node.get("children") or []:
                walk(c)
    for p in paragraphs:
        walk(p)
    return sorted(set(out))


def _one_call(adapter, slot, world_id, cap, max_polls):
    w = _world(world_id)
    pid = adapter.ensure_panel(slot, [w], [cap], None)[f"{world_id}@{cap}"]
    h = adapter.start(slot, pid, {})
    st = None
    for i in range(max_polls):
        st = adapter.poll(slot, [h])[0]
        if st["terminal"]:
            break
        adapter.sleep(adapter.poll_interval)
    if not (st and st["terminal"]):
        return h, st, None
    return h, st, adapter.fetch(h)


def _blank(adapter, slot, rec):
    chips = _chips(adapter.read_agent(slot)["paragraphs"])
    target = (rec.get("platform") or {}).get("target_run_id")
    values = adapter.run_variables(target) if target else {}
    blank = [v for v in chips if not str(values.get(v) or "").strip()]
    unrendered = [t["i"] for t in rec["turns"] if t["role"] == "agent" and any(m in t["text"] for m in MARKERS)]
    return {"chips": chips, "values": {k: values.get(k) for k in chips}, "blank": blank,
            "unrendered_turns": unrendered, "is_blank": bool(blank or unrendered)}


def _source_run(adapter):
    for r in adapter.list_runs(status="completed"):
        if not r.get("is_e2e_test") and r.get("id"):
            return r["id"]
    return None


def e2e_probe(adapter, slot, *, cap=8, max_polls=None):
    max_polls = max_polls or adapter.max_polls
    nxt = []
    h, st, rec = _one_call(adapter, slot, "probe-lose", cap, max_polls)
    if rec is None:
        lc = {"ok": False, "handle": h, "status": None, "result_state": (st or {}).get("result_state"),
              "error": (st or {}).get("error"), "ended_by": None, "agent_turns": 0}
        nxt.append(f"next: the probe call {h} never finished; check the workflow runs in the UI, then re-run probe")
        return {"ok": False, "losing_call": lc, "variables": None, "next": "; ".join(nxt)}
    lc = {"ok": rec["status"] == "ok", "handle": h, "status": rec["status"],
          "result_state": rec["platform"]["result_state"], "error": st.get("error"), "ended_by": rec["ended_by"],
          "agent_turns": sum(t["role"] == "agent" for t in rec["turns"]),
          "outcome": rec["platform"]["outputs"].get("outcome")}
    if not lc["ok"]:
        nxt.append(f"next: a losing call came back env_error ({lc['error'] or 'no agent turn'}); losses would be "
                   f"dropped from every gate: read run {rec['platform']['target_run_id']} and fix the env_error rule")
    v = _blank(adapter, slot, rec)
    var = {"chips": v["chips"], "values_before": v["values"], "blank_before": v["is_blank"], "blank_after": None,
           "source_run_id": adapter.source_run_id}
    if v["is_blank"] and not adapter.source_run_id:
        src = _source_run(adapter)
        if src is None:
            nxt.append("next: the agent's variables render blank and no completed production run exists to copy "
                       "them from (sourceRunId): trigger one call in the UI, then re-run probe")
        else:
            adapter.source_run_id = src
            var["source_run_id"] = src
            _, _, rec2 = _one_call(adapter, slot, "probe-lose-src", cap, max_polls)
            v2 = _blank(adapter, slot, rec2) if rec2 is not None else {"is_blank": True, "values": {}}
            var["blank_after"], var["values_after"] = v2["is_blank"], copy.deepcopy(v2["values"])
            if v2["is_blank"]:
                nxt.append(f"next: variables stay blank with sourceRunId {src}; declare the inputs on the scenario "
                           "or set them in the UI, then re-run probe")
            else:
                nxt.append(f"next: export HAPPYROBOT_SOURCE_RUN_ID={src} so every run sends it as sourceRunId")
    elif v["is_blank"]:
        var["blank_after"] = True
        nxt.append(f"next: variables are blank even with sourceRunId {adapter.source_run_id}; pick another run")
    else:
        var["blank_after"] = False
    ok = lc["ok"] and var["blank_after"] is False
    return {"ok": ok, "losing_call": lc, "variables": var, "next": "; ".join(nxt) or None}
