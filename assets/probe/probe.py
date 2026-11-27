#!/usr/bin/env python3
"""HappyRobot first-ten-minutes probe (stdlib only).

Turns platform unknowns into recorded facts: cluster, key, workflows, engine
version, workspace mode, agent prompt (raw Plate JSON), tools, runs and one
transcript, northstars, E2E scenarios, test suites, usage, rate limits.
Read-only by default. --write-probe / --publish-probe / --e2e-probe mutate,
and only on a fresh fork, never on a published or live version.

Key: HAPPYROBOT_API_KEY env var only; never printed, never written.
Outputs: probe_report.json and PROBE.md in --out (default: current dir).
Self-test: python -I probe.py --self-test (localhost stub, no network).
Contract source: research/R20-happyrobot-api-contract.md (v2 OpenAPI, 2026-11-27).
"""
import argparse
import hashlib
import io
import json
import os
import re
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone

VERSION = "1.0"
CLUSTERS = {"us": "https://platform.happyrobot.ai/api/v2",
            "eu": "https://platform.eu.happyrobot.ai/api/v2"}
E2E_PENDING = {None, "", "waiting", "generating"}
E2E_MAX = 10
SALE_RE = re.compile(r"clos|book|sale|deal|order|purchas|buy|schedul|meeting|demo|quote|"
                     r"confirm|transfer|extract|classif|outcome|won|lost|appointment", re.I)
AGENT_RE = re.compile(r"sales|sell|seller|agent|outbound|starter|weak|baseline|hackathon|coach", re.I)
NEUTRAL_PERSONA = ("You are a busy operations manager taking an unplanned sales call. You have a "
                   "current supplier you are mostly happy with. Listen, ask one question about price, "
                   "push back once, then decide honestly whether to agree to a concrete next step.")


def now_utc():
    return datetime.now(timezone.utc)


def iso(dt):
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")


class Refused(Exception):
    """A safety guard refused a mutating step."""


# --------------------------------------------------------------------------- HTTP
class Client:
    def __init__(self, base, key, timeout=30, no_proxy=False, log=None):
        self.base, self._key, self.timeout = base.rstrip("/"), key, timeout
        handlers = [urllib.request.ProxyHandler({})] if no_proxy else []
        self.opener = urllib.request.build_opener(*handlers)
        self.log = log if log is not None else []

    def call(self, method, path, query=None, body=None, retry_429=True):
        r = self._call(method, path, query, body)
        if r["status"] == 429 and retry_429:  # one backoff retry; the rate probe passes retry_429=False
            try:
                wait = min(float(r["retry_after"] or 2), 30.0)
            except ValueError:
                wait = 2.0
            time.sleep(max(wait, 0.0))
            r = self._call(method, path, query, body)
            r["retried_after_429"] = True
        return r

    def _call(self, method, path, query=None, body=None):
        url = self.base + path
        if query:
            url += "?" + urllib.parse.urlencode({k: v for k, v in query.items() if v is not None})
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(url, data=data, method=method, headers={
            "Authorization": "Bearer " + self._key, "Accept": "application/json",
            "Content-Type": "application/json", "User-Agent": "team-probe/" + VERSION})
        t0 = time.monotonic()
        status, raw, retry_after = 0, b"", None
        try:
            with self.opener.open(req, timeout=self.timeout) as r:
                status, raw = r.status, r.read()
        except urllib.error.HTTPError as e:
            status, raw, retry_after = e.code, e.read(), e.headers.get("Retry-After")
        except Exception as e:  # network, timeout, DNS
            raw = ("%s: %s" % (type(e).__name__, getattr(e, "reason", e))).encode()
        ms = round((time.monotonic() - t0) * 1000)
        text = raw.decode("utf-8", "replace")
        try:
            js = json.loads(text) if text else None
        except ValueError:
            js = None
        self.log.append({"m": method, "path": path, "status": status, "ms": ms})
        return {"status": status, "json": js, "text": text[:300], "ms": ms, "retry_after": retry_after,
                "ok": 200 <= status < 300}


def emsg(r):
    j = r.get("json")
    if isinstance(j, dict):
        return str(j.get("message") or j.get("error") or j.get("detail") or r["text"])[:300]
    return r["text"][:300]


def brief(r):
    return {"status": r["status"], "ms": r["ms"]} if r["ok"] else \
        {"status": r["status"], "ms": r["ms"], "error": emsg(r)}


# --------------------------------------------------------------------------- helpers
def plate_text(plate):
    out = []
    for p in plate or []:
        if isinstance(p, dict):
            parts = []
            for c in p.get("children", []):
                if isinstance(c, dict) and c.get("type") == "variable":
                    parts.append("{{%s.%s}}" % (c.get("group_id"), c.get("variable_id")))
                elif isinstance(c, dict):
                    parts.append(c.get("text", ""))
            out.append("".join(parts))
    return "\n".join(out)


def plate_stats(plate):
    if not isinstance(plate, list):
        return {"is_list": False, "type": type(plate).__name__}
    vars_ = [c for p in plate if isinstance(p, dict) for c in p.get("children", [])
             if isinstance(c, dict) and c.get("type") == "variable"]
    return {"is_list": True, "paragraphs": len(plate),
            "paragraph_types": sorted({str(p.get("type")) for p in plate if isinstance(p, dict)}),
            "variable_refs": [{"group_id": v.get("group_id"), "variable_id": v.get("variable_id")}
                              for v in vars_][:50]}


def norm_ws(s):
    return re.sub(r"\s+", " ", s or "").strip()


def sha(s):
    return hashlib.sha256((s or "").encode()).hexdigest()[:16]


def assert_writable(kind, target, protected_ids=(), protected_names=()):
    """Refuse any write to a published/live version or a protected branch."""
    if not isinstance(target, dict) or not target.get("id"):
        raise Refused("%s target missing id" % kind)
    if target.get("is_published") or target.get("is_live"):
        raise Refused("%s %s is published or live" % (kind, target["id"]))
    if target["id"] in protected_ids:
        raise Refused("%s %s is the base/live workspace" % (kind, target["id"]))
    if target.get("name") and target["name"] in protected_names:
        raise Refused("%s name %r is a deployment-target branch" % (kind, target["name"]))
    return True


# --------------------------------------------------------------------------- probe
class Probe:
    def __init__(self, args, key, clusters, no_proxy=False):
        self.a, self.key, self.clusters, self.no_proxy = args, key, clusters, no_proxy
        self.calls = []
        self.c = None
        self.R = {"probe_version": VERSION, "started_at": iso(now_utc()),
                  "flags": {"write_probe": bool(args.write_probe), "publish_probe": bool(args.publish_probe),
                            "e2e_probe": int(args.e2e_probe or 0)},
                  "errors": [], "observed_enums": {"run_status": [], "e2e_status": [], "result_state": []}}
        self.ctx = {}

    def step(self, name, fn):
        t0 = time.monotonic()
        try:
            fn()
        except Refused as e:
            self.R.setdefault("refusals", []).append({"step": name, "reason": str(e)})
        except Exception as e:
            self.R["errors"].append({"step": name, "error": "%s: %s" % (type(e).__name__, e)})
        self.R.setdefault("step_seconds", {})[name] = round(time.monotonic() - t0, 2)

    def seen(self, enum, value):
        lst = self.R["observed_enums"][enum]
        if value is not None and value not in lst:
            lst.append(value)

    def get(self, path, **q):
        return self.c.call("GET", path, q or None)

    # ---- 1. cluster + key
    def s_cluster(self):
        tried, chosen = {}, None
        for name, base in self.clusters.items():
            cl = Client(base, self.key, no_proxy=self.no_proxy, log=self.calls)
            r = cl.call("GET", "/api-key/describe")
            tried[name] = brief(r)
            if r["ok"] and chosen is None:
                chosen, self.c, desc = name, cl, r["json"] or {}
        self.R["cluster"] = {"chosen": chosen, "base_url": self.clusters.get(chosen), "tried": tried}
        if chosen is None:
            raise RuntimeError("no cluster accepted the key")
        keep = ("id", "orgId", "org_slug", "org_name", "name", "prefix", "createdAt", "expiresAt",
                "lastUsedAt", "revokedAt")
        kind = "live" if self.key.startswith("sk_live_") else "test" if self.key.startswith("sk_test_") else "other"
        self.R["key"] = dict({k: desc.get(k) for k in keep}, key_kind=kind)

    def s_rate(self):
        n = int(self.a.rate_n)
        if n <= 0:
            self.R["rate_limit"] = {"skipped": "rate-n 0"}
            return
        st, ms, ra = [], [], []
        for _ in range(n):
            r = self.c.call("GET", "/api-key/describe", retry_429=False)
            st.append(r["status"])
            ms.append(r["ms"])
            if r["status"] == 429:
                ra.append(r["retry_after"])
        if ra:  # let the window reset so the next steps are not throttled
            try:
                time.sleep(min(float(ra[-1] or 2), 30.0))
            except ValueError:
                time.sleep(2.0)
        ms.sort()
        self.R["rate_limit"] = {"n": n, "count_429": st.count(429), "retry_after": ra,
                                "statuses": sorted(set(st)), "p50_ms": ms[len(ms) // 2], "max_ms": ms[-1]}

    # ---- 2. workflows
    def s_workflows(self):
        items, page = [], 1
        while page <= 5:
            r = self.get("/workflows/", page=page, page_size=100)
            if not r["ok"]:
                self.R["workflows"] = {"error": brief(r)}
                raise RuntimeError("workflows list failed: %s" % emsg(r))
            j = r["json"] or {}
            items += j.get("data", [])
            if not (j.get("pagination") or {}).get("has_next_page"):
                break
            page += 1
        summ = [{"id": w.get("id"), "name": w.get("name"), "slug": w.get("slug"),
                 "engine": (w.get("latest_version") or {}).get("workflow_version"),
                 "latest_is_live": (w.get("latest_version") or {}).get("is_live")} for w in items]
        chosen, reason = None, ""
        want = self.a.workflow
        if want:
            m = [w for w in items if want in (w.get("id"), w.get("slug")) or want.lower() in (w.get("name") or "").lower()]
            chosen, reason = (m[0], "matched --workflow %r" % want) if m else (None, "--workflow %r not found" % want)
        elif len(items) == 1:
            chosen, reason = items[0], "only workflow in org"
        elif items:
            scored = sorted(items, key=lambda w: -len(AGENT_RE.findall(w.get("name") or "")))
            chosen = scored[0]
            reason = "name keyword score (sales/agent/...); confirm with --workflow"
        self.R["workflows"] = {"count": len(items), "items": summ[:50], "choice_reason": reason,
                               "chosen_id": chosen and chosen.get("id")}
        if not chosen:
            raise RuntimeError("no workflow chosen: " + reason)
        self.ctx["wid"] = chosen["id"]

    def s_workflow_detail(self):
        wid = self.ctx["wid"]
        r = self.get("/workflows/%s" % wid)
        if not r["ok"]:
            raise RuntimeError("workflow detail failed: %s" % emsg(r))
        w = r["json"] or {}
        self.ctx["wf"] = w
        lv, live = w.get("latest_version") or {}, w.get("live_version") or {}
        st = w.get("settings") or {}
        targets = w.get("deployment_targets") or []
        self.R["workflow"] = {
            "id": w.get("id"), "name": w.get("name"), "slug": w.get("slug"),
            "latest_version": {k: lv.get(k) for k in ("id", "version_number", "is_published", "is_live",
                                                      "environment", "workflow_version")},
            "live_version": {k: live.get(k) for k in ("id", "version_number", "is_published", "is_live",
                                                      "environment", "workflow_version")} if live else None,
            "deployment_targets": [{k: t.get(k) for k in ("id", "environment", "branch_name", "head_commit_id")}
                                   | {"active_count": len(t.get("active") or [])} for t in targets],
            "settings_keys": sorted(st.keys()) if isinstance(st, dict) else None,
            "webhooks": st.get("webhooks") if isinstance(st, dict) else None,
            "audits_enabled": st.get("audits_enabled") if isinstance(st, dict) else None,
            "audit_sampling_bps": st.get("audit_sampling_bps") if isinstance(st, dict) else None}
        self.R["engine_version"] = live.get("workflow_version") or lv.get("workflow_version")

    def s_mode(self):
        wid, ev = self.ctx["wid"], []
        rb = self.get("/workflows/%s/branches" % wid)
        branches = rb["json"] if rb["ok"] and isinstance(rb["json"], list) else []
        if rb["ok"] and isinstance(rb["json"], dict):
            branches = rb["json"].get("data") or []
        initialized = [b for b in branches if b.get("head_commit")]
        ev.append("GET branches -> %s, %d branches, %d initialized" % (rb["status"], len(branches), len(initialized)))
        rv = self.get("/workflows/%s/versions" % wid, workflow_id=wid, page_size=100)
        versions = (rv["json"] or {}).get("data", []) if rv["ok"] else []
        ev.append("GET versions -> %s, %d versions" % (rv["status"], len(versions)))
        if self.ctx["wf"].get("deployment_targets"):
            ev.append("workflow has deployment_targets (branch-enabled org)")
        mode = "branches" if initialized else ("versions" if versions or not branches else "branches-uninitialized")
        self.R["workspace_mode"] = mode
        self.R["workspace_evidence"] = ev
        self.R["branches"] = [{k: b.get(k) for k in ("id", "name", "head_commit", "working_commit",
                                                     "forked_from_branch_id")} for b in branches][:30]
        self.R["versions"] = [{k: v.get(k) for k in ("id", "version_number", "is_published", "is_live",
                                                     "environment", "workflow_version")} for v in versions][:30]
        self.ctx.update(branches=branches, versions=versions)
        if mode == "branches":
            names = [t.get("branch_name") for t in self.ctx["wf"].get("deployment_targets") or []
                     if t.get("environment") == "production"]
            base = next((b for b in initialized if b.get("name") in names), None) or \
                next((b for b in initialized if b.get("name") == "main"), None) or initialized[0]
            self.ctx["base_branch"] = base
            self.R["base_branch"] = {"id": base["id"], "name": base["name"]}
        else:
            w = self.ctx["wf"]
            target = w.get("live_version") or w.get("latest_version") or (versions[0] if versions else None)
            self.ctx["target_version"] = target
            self.R["target_version"] = target and {k: target.get(k) for k in ("id", "version_number",
                                                                               "is_live", "workflow_version")}

    # ---- 3. graph, agent prompt, tools
    def read_graph(self):
        if self.R["workspace_mode"] == "branches":
            bid = self.ctx["base_branch"]["id"]
            r = self.get("/branches/%s" % bid)
            if not r["ok"]:
                raise RuntimeError("branch graph failed: %s" % emsg(r))
            j = r["json"] or {}
            return j.get("nodes") or [], j.get("node_counters") or {}, j.get("workflow_version")
        vid = (self.ctx.get("target_version") or {}).get("id")
        rm = self.get("/versions/%s/" % vid)
        r = self.get("/versions/%s/nodes" % vid)
        if not r["ok"]:
            raise RuntimeError("version nodes failed: %s" % emsg(r))
        meta = rm["json"] or {} if rm["ok"] else {}
        self.R["version_meta"] = {"node_counts_by_type": meta.get("node_counts_by_type"),
                                  "events": meta.get("events"), "workflow_version": meta.get("workflow_version")}
        return (r["json"] or {}).get("data") or [], {}, meta.get("workflow_version")

    def s_graph(self):
        nodes, counters, wv = self.read_graph()
        # on branches, workflow latest_version is "stale or null" (R20): the branch graph's value wins
        if wv and (self.R["workspace_mode"] == "branches" or not self.R.get("engine_version")):
            if self.R.get("engine_version") not in (None, wv):
                self.R["engine_version_workflow_detail"] = self.R["engine_version"]
            self.R["engine_version"] = wv
        types = {}
        for n in nodes:
            types[n.get("type")] = types.get(n.get("type"), 0) + 1
        prompts = [n for n in nodes if n.get("type") in ("prompt", "agent")]
        if not prompts:
            raise RuntimeError("no prompt/agent node found")
        named = [n for n in prompts if AGENT_RE.search(n.get("name") or "")]
        agent = max(named or prompts, key=lambda n: len(n.get("prompt_md") or plate_text(n.get("prompt"))))
        by_id = {n.get("id"): n for n in nodes}
        by_pid = {n.get("persistent_id"): n for n in nodes}
        tools = [n for n in nodes if n.get("type") == "tool"]
        cands = []
        for n in nodes:
            fn = n.get("function") or {}
            parts = (n.get("name"), fn.get("name") if isinstance(fn, dict) else None,
                     (n.get("event") or {}).get("name") if isinstance(n.get("event"), dict) else None)
            label = " ".join(dict.fromkeys(str(x) for x in parts if x))
            if n.get("type") in ("tool", "action") and SALE_RE.search(label):
                cands.append({"type": n.get("type"), "name": n.get("name"), "persistent_id": n.get("persistent_id"),
                              "label": label.strip()})
        md = agent.get("prompt_md") or ""
        pid = agent.get("persistent_id") or agent.get("id")
        self.ctx.update(nodes=nodes, agent=agent, pid=pid, counters=counters)
        self.R["graph"] = {
            "node_count": len(nodes), "node_types": types, "graph_counter_keys": len(counters),
            "agent_node": {
                "id": agent.get("id"), "persistent_id": agent.get("persistent_id"), "type": agent.get("type"),
                "name": agent.get("name"), "parent_id": agent.get("parent_id"),
                "parent_type": (by_id.get(agent.get("parent_id")) or by_pid.get(agent.get("parent_id")) or {}).get("type"),
                "node_counter": counters.get(pid), "model": agent.get("model"),
                "use_custom_llm": agent.get("use_custom_llm"),
                "prompt_md_chars": len(md), "prompt_md_sha": sha(md),
                "prompt_md_vars": sorted(set(re.findall(r"\{\{\s*([^}]+?)\s*\}\}", md)))[:50],
                "plate": plate_stats(agent.get("prompt")),
                "plate_text_matches_md": norm_ws(plate_text(agent.get("prompt"))) == norm_ws(md) if md else None,
                "has_initial_message": bool(agent.get("initial_message")),
                "has_inbound_prompt": bool(agent.get("inbound_prompt") or agent.get("inbound_prompt_md"))},
            "prompt_nodes": [{"persistent_id": n.get("persistent_id"), "name": n.get("name"), "type": n.get("type"),
                              "prompt_md_chars": len(n.get("prompt_md") or "")} for n in prompts],
            "tools": [{"name": n.get("name"), "persistent_id": n.get("persistent_id"), "parent_id": n.get("parent_id"),
                       "function": json.dumps(n.get("function"))[:2000]} for n in tools],
            "sale_event_candidates": cands}
        self.R["agent_raw"] = {"prompt_md": md, "prompt_plate": agent.get("prompt"),
                               "initial_message": agent.get("initial_message"),
                               "inbound_prompt_md": agent.get("inbound_prompt_md")}

    # ---- 4. runs + transcript
    def transcript(self, run_id, source):
        out = {"run_id": run_id, "source": source}
        rs = self.get("/runs/%s/sessions" % run_id, page_size=50)
        out["sessions"] = brief(rs)
        sess = (rs["json"] or {}).get("data") or [] if rs["ok"] else []
        if sess:
            s = sess[0]
            out.update({k: s.get(k) for k in ("type", "status", "duration", "llm_model", "stt_model",
                                              "tts_model", "failure_reason")})
            rm = self.get("/sessions/%s/messages" % s["id"], page_size=100, sort="asc")
            msgs = (rm["json"] or {}).get("data") or [] if rm["ok"] else []
            out["messages_status"] = rm["status"]
            roles = {}
            for m in msgs:
                roles[m.get("role")] = roles.get(m.get("role"), 0) + 1
            out.update({"message_count": len(msgs), "roles": roles,
                        "tool_call_messages": sum(1 for m in msgs if m.get("tool_calls")),
                        "sample": [{"role": m.get("role"), "content": (
                            m["content"] if isinstance(m.get("content"), str)
                            else json.dumps(m.get("content"), default=str) if m.get("content") else "")[:240]}
                                   for m in msgs[:8]]})
        rn = self.get("/runs/%s/nodes" % run_id)
        if rn["ok"]:
            nd = (rn["json"] or {}).get("data") or []
            out["run_nodes"] = [{k: n.get(k) for k in ("node_type", "node_persistent_id", "status")} for n in nd][:30]
            outs = []
            for n in [n for n in nd if n.get("output_id")][:3]:
                ro = self.get("/runs/%s/outputs/%s" % (run_id, n["output_id"]))
                d = ((ro["json"] or {}).get("data") or {}).get("data") if ro["ok"] else None
                outs.append({"node_type": n.get("node_type"), "status": ro["status"],
                             "output_keys": sorted(map(str, d.keys()))[:30] if isinstance(d, dict) else None})
            out["outputs"] = outs
        ru = self.get("/billing/usage/runs/%s" % run_id)
        out["credits"] = (ru["json"] or {}).get("total_credits") if ru["ok"] else None
        out["credits_status"] = ru["status"]
        return out

    def s_runs(self):
        r = self.get("/workflows/%s/runs" % self.ctx["wid"], page_size=25, sort="desc")
        if not r["ok"]:
            self.R["runs"] = {"ok": False, "status": r["status"], "error": emsg(r)}
            return
        data = (r["json"] or {}).get("data") or []
        cnt = lambda k: {str(x): sum(1 for d in data if d.get(k) == x) for x in {d.get(k) for d in data}}
        for d in data:
            self.seen("run_status", d.get("status"))
        self.R["runs"] = {"ok": True, "count": len(data), "status": cnt("status"), "annotation": cnt("annotation"),
                          "is_e2e_test": cnt("is_e2e_test"), "environments": cnt("execution_environment"),
                          "data_keys": sorted({k for d in data if isinstance(d.get("data"), dict) for k in d["data"]})[:40],
                          "pagination_keys": sorted(((r["json"] or {}).get("pagination") or {}).keys())}
        done = [d for d in data if d.get("status") in ("completed", "succeeded")]
        pick = next((d for d in done if d.get("annotation") in ("incorrect", "critical")), None) or \
            (done[0] if done else (data[0] if data else None))
        if pick:
            self.R["transcript"] = self.transcript(pick["id"], "runs_list")

    # ---- 5. northstars, scenarios, suites
    def s_northstars(self):
        a = self.ctx["agent"]
        if self.R["workspace_mode"] == "branches":
            r = self.get("/branches/%s/nodes/%s/northstars" % (self.ctx["base_branch"]["id"], self.ctx["pid"]))
        else:
            r = self.get("/nodes/%s/northstars" % a.get("id"))
        data = (r["json"] or {}).get("data") or [] if r["ok"] else []
        self.R["northstars"] = dict(brief(r), count=len(data), enabled=sum(1 for n in data if n.get("enabled")),
                                    generation_status=(r["json"] or {}).get("generation_status") if r["ok"] else None,
                                    items=[{k: n.get(k) for k in ("persistent_id", "id", "name", "category",
                                                                  "priority", "enabled")} for n in data][:40])
        ra = self.get("/workflows/%s/audits/northstars" % self.ctx["wid"])
        self.R["northstars"]["audits_northstars_status"] = ra["status"]

    def list_scenarios(self, branch_id=None):
        if branch_id:
            r = self.get("/branches/%s/e2e-scenarios" % branch_id)
        else:
            r = self.get("/e2e-scenarios/", use_case_id=self.ctx["wid"])
        return r, ((r["json"] or {}).get("scenarios") or []) if r["ok"] else []

    def list_suites(self, branch_id=None):
        if branch_id:
            r = self.get("/branches/%s/test-suites" % branch_id)
        else:
            r = self.get("/test-suites/", use_case_id=self.ctx["wid"])
        return r, ((r["json"] or {}).get("suites") or []) if r["ok"] else []

    def scenario_runs(self, sc, branch_id=None, limit=20):
        if branch_id:
            r = self.get("/branches/%s/e2e-scenarios/%s/runs" % (branch_id, sc["persistent_id"]), limit=limit)
        else:
            r = self.get("/e2e-scenarios/%s/runs" % sc["id"], limit=limit)
        return r, ((r["json"] or {}).get("runs") or []) if r["ok"] else []

    def s_tests(self):
        bid = self.ctx["base_branch"]["id"] if self.R["workspace_mode"] == "branches" else None
        r, scs = self.list_scenarios(bid)
        self.ctx["scenarios"] = scs
        self.R["e2e_scenarios"] = dict(brief(r), count=len(scs), items=[{
            "name": s.get("name"), "persistent_id": s.get("persistent_id"), "id": s.get("id"),
            "mode": s.get("mode"), "enabled": s.get("enabled"), "adversarial_model": s.get("adversarial_model"),
            "max_adversary_messages": s.get("max_adversary_messages"), "timeout_seconds": s.get("timeout_seconds"),
            "target_agent_node_persistent_id": s.get("target_agent_node_persistent_id"),
            "target_environment": s.get("target_environment"), "grading_scope": s.get("grading_scope"),
            "adversarial_prompt": (s.get("adversarial_prompt") or "")[:400],
            "opening_message": (s.get("opening_message") or "")[:200]} for s in scs][:40])
        if scs:
            rr, runs = self.scenario_runs(scs[0], bid)
            for x in runs:
                self.seen("e2e_status", x.get("status"))
                self.seen("result_state", x.get("result_state"))
            self.R["e2e_scenarios"]["first_scenario_runs"] = dict(brief(rr), count=len(runs), recent=[
                {k: x.get(k) for k in ("id", "status", "result_state", "audit_status", "target_run_id",
                                       "started_at", "completed_at", "error_code")} for x in runs[:5]])
            self.ctx["scenario_target_runs"] = [x["target_run_id"] for x in runs if x.get("target_run_id")]
        r2, suites = self.list_suites(bid)
        self.R["test_suites"] = dict(brief(r2), count=len(suites), items=[{
            k: s.get(k) for k in ("name", "persistent_id", "id", "origin", "generation_status")} for s in suites][:40])

    def s_transcript_fallback(self):
        if (self.R.get("transcript") or {}).get("message_count"):
            return
        ids = self.ctx.get("scenario_target_runs") or []
        if ids:
            self.R["transcript"] = self.transcript(ids[0], "e2e_target_run")
        else:
            self.R.setdefault("transcript", {"source": None, "note": "no run with a transcript reachable"})

    # ---- 6. usage + deploy access
    def usage(self):
        end = now_utc()
        start = end - timedelta(days=7)
        rt = self.get("/billing/usage/totals", start=iso(start), end=iso(end))
        rc = self.get("/billing/usage/credits", start_date=start.strftime("%Y-%m-%d"),
                      end_date=end.strftime("%Y-%m-%d"), filter_by_workflow_id=self.ctx.get("wid"))
        credits = None
        if rc["ok"]:
            rows = (rc["json"] or {}).get("data") or []
            credits = round(sum(c.get("credits") or 0 for row in rows for c in row.get("components") or []), 4)
        return {"at": iso(end), "totals": (rt["json"] or {}).get("usage") if rt["ok"] else None,
                "totals_status": rt["status"], "workflow_credits_7d": credits, "credits_status": rc["status"]}

    def s_usage(self):
        self.R["usage"] = self.usage()

    def s_deploy_access(self):
        out = []
        for t in self.ctx["wf"].get("deployment_targets") or []:
            r = self.get("/workflows/%s/deployment-targets/%s/deploy-access" % (self.ctx["wid"], t["id"]))
            out.append(dict(brief(r), environment=t.get("environment"),
                            can_deploy=(r["json"] or {}).get("can_deploy") if r["ok"] else None,
                            reason=(r["json"] or {}).get("reason") if r["ok"] else None))
        self.R["deploy_access"] = out
        ev, mode = self.R.get("engine_version"), self.R["workspace_mode"]
        if mode == "versions":
            pub = {"possible": False if ev == 2 else None,
                   "basis": "engine v2: spec says v2 versions cannot be published via public API" if ev == 2
                   else "versions mode, engine %s: confirm with --publish-probe" % ev}
        else:
            ok = [d for d in out if d.get("can_deploy")]
            pub = {"possible": bool(ok) if out else None,
                   "basis": "deploy-access can_deploy on %s" % [d["environment"] for d in ok] if out
                   else "no deployment targets"}
        self.R["publish_via_api"] = pub

    # ---- 7. write probe (mutating, fork only)
    def s_write(self):
        if not self.a.write_probe:
            self.R["write_probe"] = {"skipped": "flag off (read-only run)"}
            return
        W = self.R["write_probe"] = {"mode": self.R["workspace_mode"]}
        stamp = now_utc().strftime("%Y%m%d-%H%M%S")
        orig = self.ctx["agent"]
        if self.R["workspace_mode"] == "branches":
            base = self.ctx["base_branch"]
            tnames = {t.get("branch_name") for t in self.ctx["wf"].get("deployment_targets") or []}
            r = self.c.call("POST", "/branches/%s/fork" % base["id"], body={"name": "probe/" + stamp})
            W["fork"] = brief(r)
            if not r["ok"]:
                raise RuntimeError("fork failed: %s" % emsg(r))
            fork = r["json"] or {}
            assert_writable("branch", fork, protected_ids={base["id"]}, protected_names=tnames)
            self.ctx["fork_branch"] = fork
            W["fork_id"], W["fork_name"] = fork["id"], fork.get("name")
            pid = self.ctx["pid"]

            def read():
                g = self.get("/branches/%s" % fork["id"])
                j = g["json"] or {}
                n = next((x for x in j.get("nodes") or [] if x.get("persistent_id") == pid), None)
                return n, (j.get("node_counters") or {}).get(pid), j.get("graph_counter")
            node, c0, g0 = read()
            if node is None:
                raise RuntimeError("agent node %s not in fork" % pid)
            W["counter_before"], W["graph_counter_before"] = c0, g0

            def op(update, counter):
                return self.c.call("POST", "/branches/%s/operations" % fork["id"], body={
                    "op": {"type": "promptUpdated", "nodeId": pid, "update": update},
                    "expected_node_counters": {pid: counter}})
            r1 = op({"prompt": node.get("prompt")}, c0)
            n1, c1, g1 = read()
            W["plate_write"] = dict(brief(r1), counter_after=c1, graph_counter_after=g1,
                                    plate_equal=n1.get("prompt") == orig.get("prompt"),
                                    md_equal=(n1.get("prompt_md") or "") == (orig.get("prompt_md") or ""))
            r2 = op({"prompt_md": orig.get("prompt_md") or ""}, c1)
            n2, c2, _ = read()
            W["md_write"] = dict(brief(r2), counter_after=c2,
                                 plate_equal=n2.get("prompt") == orig.get("prompt"),
                                 md_equal=(n2.get("prompt_md") or "") == (orig.get("prompt_md") or ""))
            # the sent counter must differ from the current one, or a 200 would read as "no 409"
            stale = c0 if isinstance(c2, int) and c2 != c0 else (c2 - 1 if isinstance(c2, int) and c2 > 0
                                                                 else (c2 if isinstance(c2, int) else 0) + 1)
            r3 = op({"prompt_md": orig.get("prompt_md") or ""}, stale)
            W["stale_counter"] = {"status": r3["status"], "conflict_409": r3["status"] == 409,
                                  "sent_counter": stale, "current_counter": c2,
                                  "has_node_conflict": isinstance(r3["json"], dict) and "node_conflict" in r3["json"]}
            rs, scs = self.list_scenarios(fork["id"])
            rt, sts = self.list_suites(fork["id"])
            rn = self.get("/branches/%s/nodes/%s/northstars" % (fork["id"], pid))
            W["fork_copies"] = {"e2e_scenarios": len(scs), "base_e2e_scenarios": len(self.ctx.get("scenarios") or []),
                                "test_suites": len(sts), "northstars": len((rn["json"] or {}).get("data") or [])
                                if rn["ok"] else None}
            self.ctx["fork_scenarios"] = scs
            W["discard"] = "fork left uncommitted (no-op edits); v2 spec has no branch delete/archive route"
        else:
            tv = self.ctx["target_version"] or {}
            r = self.c.call("POST", "/versions/%s/fork" % tv.get("id"), body={})
            W["fork"] = brief(r)
            if not r["ok"]:
                raise RuntimeError("version fork failed: %s" % emsg(r))
            fork = r["json"] or {}
            live_ids = {v.get("id") for v in self.ctx.get("versions") or [] if v.get("is_live")} | {tv.get("id")}
            assert_writable("version", fork, protected_ids=live_ids)
            self.ctx["fork_version"] = fork
            W.update(fork_id=fork["id"], fork_engine=fork.get("workflow_version"), fork_warnings=fork.get("warnings"))
            rn = self.get("/versions/%s/nodes" % fork["id"])
            nodes = (rn["json"] or {}).get("data") or [] if rn["ok"] else []
            node = next((n for n in nodes if orig.get("persistent_id") and n.get("persistent_id") == orig["persistent_id"]),
                        None) or next((n for n in nodes if n.get("type") == orig.get("type")
                                       and n.get("name") == orig.get("name")), None)
            if node is None:
                raise RuntimeError("agent node not found in forked version")
            if node.get("type") != "prompt":
                W["md_write"] = {"skipped": "node type %s: PUT takes prompt only for agent nodes" % node.get("type")}
                return
            ru = self.c.call("PUT", "/versions/%s/nodes/%s" % (fork["id"], node["id"]),
                             body={"type": "prompt", "prompt_md": orig.get("prompt_md") or ""})
            rb = self.get("/versions/%s/nodes/%s" % (fork["id"], node["id"]))
            n2 = (rb["json"] or {}).get("data") or {} if rb["ok"] else {}
            W["md_write"] = dict(brief(ru), readback_status=rb["status"],
                                 md_equal=(n2.get("prompt_md") or "") == (orig.get("prompt_md") or ""),
                                 plate_equal=n2.get("prompt") == orig.get("prompt"))
            W["discard"] = "fork left unpublished; v2 spec has no version delete route"

    def s_publish(self):
        if not self.a.publish_probe:
            self.R["publish_probe"] = {"skipped": "flag off"}
            return
        P = self.R["publish_probe"] = {"environment": "development"}
        if self.R["workspace_mode"] != "versions":
            P["skipped"] = "branches mode: deploy-access recorded instead; deploys are human-gated"
            return
        fork = self.ctx.get("fork_version")
        if not fork:
            raise Refused("publish-probe needs the unchanged fork from --write-probe")
        live_ids = {v.get("id") for v in self.ctx.get("versions") or [] if v.get("is_live")}
        assert_writable("version", fork, protected_ids=live_ids | {(self.ctx.get("target_version") or {}).get("id")})
        prev = next((v for v in self.ctx.get("versions") or []
                     if v.get("environment") == "development" and v.get("is_live")), None)
        body = {"environment": "development"}
        if prev:
            body["unpublish_version_id"] = prev["id"]
        r = self.c.call("POST", "/versions/%s/publish" % fork["id"], body=body)
        msg = emsg(r)
        P.update(brief(r), refused=not r["ok"],
                 engine_v2_refusal=(not r["ok"]) and bool(re.search(r"engine v2|v2 versions", msg, re.I)))
        if r["ok"]:  # restore on any accepted publish, whatever the response body says
            if prev:
                rr = self.c.call("POST", "/versions/%s/publish" % prev["id"],
                                 body={"environment": "development", "unpublish_version_id": fork["id"]})
            else:
                rr = self.c.call("POST", "/versions/%s/unpublish" % fork["id"], body={})
            P["restore"] = brief(rr)

    # ---- 8. e2e probe (runs simulated buyers; costs credits)
    def s_e2e(self):
        n = int(self.a.e2e_probe or 0)
        if n <= 0:
            self.R["e2e_probe"] = {"skipped": "flag off"}
            return
        n = min(n, E2E_MAX)
        E = self.R["e2e_probe"] = {"n": n}
        branches = self.R["workspace_mode"] == "branches"
        scs = [s for s in self.ctx.get("scenarios") or [] if s.get("enabled") is not False]
        if self.a.scenario:
            scs = [s for s in scs if self.a.scenario in (s.get("name"), s.get("persistent_id"), s.get("id"))]
        sc, run_branch = (scs[0] if scs else None), None
        if branches:
            run_branch = self.ctx["base_branch"]["id"]
            if sc and any(s.get("persistent_id") == sc.get("persistent_id") for s in self.ctx.get("fork_scenarios") or []):
                run_branch = self.ctx["fork_branch"]["id"]
        if sc is None:
            sc, run_branch = self.create_scenario(E)
        E["scenario"] = {"name": sc.get("name"), "persistent_id": sc.get("persistent_id"), "id": sc.get("id"),
                         "created_by_probe": bool(E.get("created")), "run_on": run_branch or "version"}
        version_id = (self.ctx.get("fork_version") or self.ctx.get("target_version") or {}).get("id")
        E["usage_before"] = self.usage()
        fired = []
        for _ in range(n):
            t0 = time.monotonic()
            if branches:
                r = self.c.call("POST", "/branches/%s/e2e-scenarios/%s/run" % (run_branch, sc["persistent_id"]), body={})
            else:
                r = self.c.call("POST", "/e2e-scenarios/%s/run" % sc["id"], body={"versionId": version_id})
            rid = (r["json"] or {}).get("scenarioRunId") if r["ok"] else None
            fired.append({"t0": t0, "id": rid, "post": brief(r)})
        E["fired_ok"] = sum(1 for f in fired if f["id"])
        pending = {f["id"]: f for f in fired if f["id"]}
        final = {}
        deadline = time.monotonic() + float(self.a.e2e_timeout)
        while pending and time.monotonic() < deadline:
            time.sleep(float(self.a.poll_s))
            _, runs = self.scenario_runs(sc, run_branch, limit=min(100, n + 20))
            for x in runs:
                self.seen("e2e_status", x.get("status"))
                self.seen("result_state", x.get("result_state"))
                if x.get("id") in pending and (x.get("result_state") not in E2E_PENDING or x.get("error_code")):
                    f = pending.pop(x["id"])
                    final[x["id"]] = dict(x, _latency_s=round(time.monotonic() - f["t0"], 2))
        E["timed_out"] = sorted(pending)
        rows = []
        for f in fired:
            x = final.get(f["id"])
            if not x:
                rows.append({"id": f["id"], "post": f["post"], "terminal": False})
                continue
            row = {"id": f["id"], "terminal": True, "latency_s": x["_latency_s"], "status": x.get("status"),
                   "result_state": x.get("result_state"), "audit_status": x.get("audit_status"),
                   "target_run_id": x.get("target_run_id"), "error_code": x.get("error_code"),
                   "grades": {str(a.get("northstar_name")): a.get("grade") for a in x.get("audit_remarks") or []}}
            if x.get("target_run_id"):
                ru = self.get("/billing/usage/runs/%s" % x["target_run_id"])
                row["credits"] = (ru["json"] or {}).get("total_credits") if ru["ok"] else None
            rows.append(row)
        E["runs"] = rows
        done = [r for r in rows if r.get("terminal")]
        lat = sorted(r["latency_s"] for r in done)
        states = [r["result_state"] for r in done]
        modal = max(set(states), key=states.count) if states else None
        cr = [r["credits"] for r in done if isinstance(r.get("credits"), (int, float))]
        E["summary"] = {"terminal": len(done), "concurrent_all_terminal": len(done) == n,
                        "latency_median_s": lat[len(lat) // 2] if lat else None, "latency_max_s": lat[-1] if lat else None,
                        "result_states": states, "pass_rate": round(states.count("passed") / len(states), 3) if states else None,
                        "aa_modal_state": modal, "aa_agreement": round(states.count(modal) / len(states), 3) if states else None,
                        "credits_per_run_mean": round(sum(cr) / len(cr), 4) if cr else None}
        tr = next((r["target_run_id"] for r in done if r.get("target_run_id")), None)
        if tr:
            E["transcript"] = self.transcript(tr, "e2e_probe_target_run")
        elif done and not branches:
            ra = self.get("/adversarial-tests/runs/%s/messages" % done[0]["id"])
            E["adversarial_messages"] = dict(brief(ra), count=len((ra["json"] or {}).get("messages") or []) if ra["ok"] else None)
        E["usage_after"] = self.usage()

    def create_scenario(self, E):
        """No usable scenario: create one, only on a fork (branches) or for the forked version."""
        branches = self.R["workspace_mode"] == "branches"
        a = self.ctx["agent"]
        body = {"mode": "agent_isolated", "seeds": [], "targetEnvironment": "development",
                "name": "probe-neutral-buyer", "adversarialPrompt": NEUTRAL_PERSONA,
                "maxAdversaryMessages": 20, "timeoutSeconds": 600}
        attempts = []
        if branches:
            fork = self.ctx.get("fork_branch")
            if not fork:
                base = self.ctx["base_branch"]
                r = self.c.call("POST", "/branches/%s/fork" % base["id"],
                                body={"name": "probe/e2e-" + now_utc().strftime("%Y%m%d-%H%M%S")})
                if not r["ok"]:
                    raise RuntimeError("fork for e2e failed: %s" % emsg(r))
                fork = r["json"]
                tnames = {t.get("branch_name") for t in self.ctx["wf"].get("deployment_targets") or []}
                assert_writable("branch", fork, protected_ids={base["id"]}, protected_names=tnames)
                self.ctx["fork_branch"] = fork
            path = "/branches/%s/e2e-scenarios" % fork["id"]
        else:
            fork = self.ctx.get("fork_version")
            if not fork:
                raise Refused("versions mode: creating a scenario needs --write-probe (forked version)")
            body.update(targetUseCaseId=self.ctx["wid"], validationVersionId=fork["id"])
            path = "/e2e-scenarios/"
        for cand in [self.ctx["pid"], a.get("parent_id")]:
            if not cand:
                continue
            r = self.c.call("POST", path, body=dict(body, targetAgentNodePersistentId=cand))
            attempts.append({"target": cand, "is_agent_node": cand == self.ctx["pid"], "status": r["status"],
                             "error": None if r["ok"] else emsg(r)})
            if r["ok"]:
                E["create_attempts"], E["created"] = attempts, True
                return ((r["json"] or {}).get("scenario") or {}), (fork["id"] if branches else None)
        E["create_attempts"] = attempts
        raise RuntimeError("scenario create failed for every target node: %s" % attempts)

    # ---- run all
    def run(self):
        self.step("cluster", self.s_cluster)
        if self.c is None:
            return self.finish()
        for name, fn in [("rate_limit", self.s_rate), ("workflows", self.s_workflows)]:
            self.step(name, fn)
        if "wid" in self.ctx:
            for name, fn in [("workflow_detail", self.s_workflow_detail), ("workspace_mode", self.s_mode),
                             ("graph", self.s_graph), ("runs", self.s_runs), ("northstars", self.s_northstars),
                             ("tests", self.s_tests), ("transcript_fallback", self.s_transcript_fallback),
                             ("usage", self.s_usage), ("deploy_access", self.s_deploy_access),
                             ("write_probe", self.s_write), ("publish_probe", self.s_publish),
                             ("e2e_probe", self.s_e2e)]:
                if name not in ("workflow_detail", "usage") and "wf" not in self.ctx:
                    continue
                if name not in ("workflow_detail", "workspace_mode", "usage") and "workspace_mode" not in self.R:
                    continue
                if name in ("northstars", "write_probe", "publish_probe", "e2e_probe") and "agent" not in self.ctx:
                    continue
                self.step(name, fn)
        return self.finish()

    def finish(self):
        self.R["finished_at"] = iso(now_utc())
        self.R["call_count"] = len(self.calls)
        self.R["mutating_calls"] = [c for c in self.calls if c["m"] != "GET"]
        self.R["calls"] = self.calls
        return self.R


# --------------------------------------------------------------------------- outputs
def scrub(text, key):
    return text.replace(key, "[REDACTED]") if key and key in text else text


def md_report(R):
    g = R.get("graph") or {}
    ag = g.get("agent_node") or {}
    W = R.get("write_probe") or {}
    E = R.get("e2e_probe") or {}
    T = R.get("transcript") or {}
    rl = R.get("rate_limit") or {}
    yn = lambda v: "unknown" if v is None else ("yes" if v else "no")
    rows = [
        ("Cluster", "%s (%s)" % ((R.get("cluster") or {}).get("chosen"), (R.get("cluster") or {}).get("base_url"))),
        ("Org / key", "%s, key %s, expires %s" % ((R.get("key") or {}).get("org_slug"), (R.get("key") or {}).get("key_kind"),
                                                (R.get("key") or {}).get("expiresAt"))),
        ("Workflow", "%s (%s); %s" % ((R.get("workflow") or {}).get("name"), (R.get("workflow") or {}).get("id"),
                                      (R.get("workflows") or {}).get("choice_reason"))),
        ("Engine version", str(R.get("engine_version"))),
        ("Workspace mode", "%s - %s" % (R.get("workspace_mode"), "; ".join(R.get("workspace_evidence") or []))),
        ("Publish via API", "%s (%s)" % (yn((R.get("publish_via_api") or {}).get("possible")),
                                         (R.get("publish_via_api") or {}).get("basis"))),
        ("Agent node", "%s %s pid=%s parent=%s (%s)" % (ag.get("type"), ag.get("name"), ag.get("persistent_id"),
                                                       ag.get("parent_id"), ag.get("parent_type"))),
        ("Prompt", "%s chars md, Plate %s paragraphs, %d vars, plate text == md: %s" % (
            ag.get("prompt_md_chars"), (ag.get("plate") or {}).get("paragraphs"),
            len((ag.get("plate") or {}).get("variable_refs") or []), yn(ag.get("plate_text_matches_md")))),
        ("Model", json.dumps(ag.get("model"))[:160]),
        ("Tools", ", ".join(t["name"] or "?" for t in g.get("tools") or []) or "none"),
        ("Sale-event candidates", ", ".join(c["label"] for c in g.get("sale_event_candidates") or []) or "NONE (metric gap)"),
        ("Runs list", "ok, %s runs" % (R.get("runs") or {}).get("count") if (R.get("runs") or {}).get("ok")
         else "FAILED %s: %s" % ((R.get("runs") or {}).get("status"), (R.get("runs") or {}).get("error"))),
        ("Transcript", "%s msgs, session type %s, via %s" % (T.get("message_count"), T.get("type"), T.get("source"))),
        ("Northstars", "%s total, %s enabled" % ((R.get("northstars") or {}).get("count"), (R.get("northstars") or {}).get("enabled"))),
        ("E2E scenarios / suites", "%s / %s" % ((R.get("e2e_scenarios") or {}).get("count"), (R.get("test_suites") or {}).get("count"))),
        ("Usage (7 d)", "%s; workflow credits %s" % ((R.get("usage") or {}).get("totals"), (R.get("usage") or {}).get("workflow_credits_7d"))),
        ("Rate limit", "%s x describe: %s x 429, retry-after %s, p50 %s ms" % (rl.get("n"), rl.get("count_429"),
                                                                          rl.get("retry_after"), rl.get("p50_ms"))),
        ("Webhooks", json.dumps((R.get("workflow") or {}).get("webhooks"))[:120]),
        ("Deploy access", "; ".join("%s:%s" % (d.get("environment"), d.get("can_deploy")) for d in R.get("deploy_access") or []) or "n/a"),
    ]
    if "skipped" not in W:
        pw, mw = W.get("plate_write") or {}, W.get("md_write") or {}
        rows += [("Write: Plate", "status %s, plate equal %s, md equal %s" % (pw.get("status"), yn(pw.get("plate_equal")), yn(pw.get("md_equal")))) if pw else ("Write: Plate", "n/a (versions PUT takes prompt_md)"),
                 ("Write: prompt_md", "status %s, md equal %s, plate equal %s" % (mw.get("status"), yn(mw.get("md_equal")), yn(mw.get("plate_equal")))),
                 ("Stale counter", "409: %s" % yn((W.get("stale_counter") or {}).get("conflict_409")) if W.get("stale_counter") else "n/a"),
                 ("Fork copies", json.dumps(W.get("fork_copies"))), ("Fork left", "%s (%s)" % (W.get("fork_id"), W.get("discard")))]
    P = R.get("publish_probe") or {}
    if "skipped" not in P:
        rows.append(("Publish probe (dev)", "status %s, refused %s, engine-v2 refusal %s: %s" % (
            P.get("status"), yn(P.get("refused")), yn(P.get("engine_v2_refusal")), P.get("error", ""))))
    if "skipped" not in E:
        s = E.get("summary") or {}
        rows += [("E2E scenario", json.dumps(E.get("scenario"))),
                 ("E2E latency", "median %s s, max %s s, %s/%s terminal (concurrent)" % (
                     s.get("latency_median_s"), s.get("latency_max_s"), s.get("terminal"), E.get("n"))),
                 ("E2E A/A", "states %s, agreement %s, pass rate %s" % (s.get("result_states"), s.get("aa_agreement"), s.get("pass_rate"))),
                 ("E2E cost", "credits/run %s; usage before %s after %s" % (
                     s.get("credits_per_run_mean"), (E.get("usage_before") or {}).get("totals"), (E.get("usage_after") or {}).get("totals")))]
    out = ["# PROBE - HappyRobot platform facts", "",
           "Run %s -> %s, %s calls (%s mutating). Raw: `probe_report.json`." % (
               R.get("started_at"), R.get("finished_at"), R.get("call_count"), len(R.get("mutating_calls") or [])), "",
           "| Unknown | Recorded fact |", "|---|---|"]
    out += ["| %s | %s |" % (k, str(v).replace("|", "/").replace("\n", " ")) for k, v in rows]
    out += ["", "Observed enums: `%s`" % json.dumps(R.get("observed_enums"))]
    if R.get("refusals"):
        out += ["", "## Refusals (safety guards)"] + ["- %s: %s" % (r["step"], r["reason"]) for r in R["refusals"]]
    if R.get("errors"):
        out += ["", "## Errors"] + ["- %s: %s" % (e["step"], e["error"]) for e in R["errors"]]
    if T.get("sample"):
        out += ["", "## Transcript sample (%s)" % T.get("run_id")] + \
               ["- **%s**: %s" % (m["role"], m["content"].replace("\n", " ")) for m in T["sample"]]
    return "\n".join(out) + "\n"


def write_outputs(R, out_dir, key):
    os.makedirs(out_dir, exist_ok=True)
    js = scrub(json.dumps(R, indent=1, ensure_ascii=False, default=str), key)
    md = scrub(md_report(R), key)
    with open(os.path.join(out_dir, "probe_report.json"), "w", encoding="utf-8") as f:
        f.write(js)
    with open(os.path.join(out_dir, "PROBE.md"), "w", encoding="utf-8") as f:
        f.write(md)
    return js, md


# --------------------------------------------------------------------------- stub server (self-test)
def build_stub(cfg):
    """Localhost stub mimicking v2 response shapes. cfg: key, ok_cluster, mode, engine, runs_404, rate_429_at."""
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
    U = lambda n: "00000000-0000-4000-8000-%012d" % n
    WID, BASE, PID, TOOL, SC = U(1), U(10), U(20), U(21), U(30)
    md = "You are Alex, a sales rep for {{trigger.company}}. Pitch the product and book a meeting."
    plate = [{"type": "paragraph", "children": [{"text": "You are Alex, a sales rep for "},
                                                {"type": "variable", "children": [{"text": ""}], "group_id": "trigger",
                                                 "variable_id": "company"},
                                                {"text": ". Pitch the product and book a meeting."}]}]
    # one historical, finished e2e run so the transcript fallback has a target_run_id
    S = {"lock": threading.Lock(), "mut": [], "describe": 0, "n": 100, "branches": {}, "versions": {},
         "e2e": {U(999): {"polls": 5, "i": 0, "branch": None}}}

    def node(prompt, pmd, vid=None, nid=PID):
        return {"id": nid if vid is None else U(S["n"] + 500), "persistent_id": PID, "type": "prompt",
                "name": "Sales agent", "parent_id": U(19), "prompt": prompt, "prompt_md": pmd, "version_id": vid,
                "initial_message": [{"type": "paragraph", "children": [{"text": "Hi!"}]}],
                "model": {"type": "static", "static": {"id": "m1", "name": "gpt-4.1"}}}
    graph0 = [{"id": U(19), "persistent_id": U(19), "type": "action", "name": "Outbound voice agent", "parent_id": None,
               "event": {"name": "AI Agent"}},
              node(plate, md),
              {"id": TOOL, "persistent_id": TOOL, "type": "tool", "name": "book_meeting", "parent_id": PID,
               "function": {"name": "book_meeting", "description": "Book a demo", "parameters": []}}]
    S["branches"][BASE] = {"name": "main", "nodes": json.loads(json.dumps(graph0)), "counters": {PID: 3}, "gc": 9}
    LIVE, DEV = U(40), U(41)
    S["versions"][LIVE] = {"meta": {"id": LIVE, "version_number": 3, "is_published": True, "is_live": True,
                                    "environment": "production", "workflow_version": cfg["engine"]},
                           "nodes": json.loads(json.dumps(graph0))}
    for n in S["versions"][LIVE]["nodes"]:
        n["id"] = U(600 + graph0.index(next(g for g in graph0 if g["persistent_id"] == n["persistent_id"])))
    scen = {"id": U(31), "persistent_id": SC, "name": "price-objector", "mode": "agent_isolated", "enabled": True,
            "adversarial_model": "default", "max_adversary_messages": 8, "timeout_seconds": 600,
            "target_agent_node_persistent_id": PID, "target_environment": "development",
            "grading_scope": {"mode": "all"}, "adversarial_prompt": "You think the price is too high."}
    transcript = [{"id": U(80 + i), "role": r, "content": c, "turn_index": i, "tool_calls": None}
                  for i, (r, c) in enumerate([("assistant", "Hi, this is Alex."), ("user", "Too expensive."),
                                              ("assistant", [{"type": "text", "text": "Let me show you value."}])])]

    def plate_md(p):
        return plate_text(p).replace("{{trigger.company}}", "{{trigger.company}}")

    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def send(self, code, obj, hdr=None):
            b = json.dumps(obj).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(b)))
            for k, v in (hdr or {}).items():
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(b)

        def err(self, code, msg):
            self.send(code, {"error": {404: "Not Found", 400: "Bad Request", 409: "Conflict", 401: "Unauthorized"}.get(code, "Error"),
                             "message": msg, "statusCode": code, "details": None})

        def do_GET(self):
            self.route("GET")

        def do_POST(self):
            self.route("POST")

        def do_PUT(self):
            self.route("PUT")

        def route(self, m):
            u = urllib.parse.urlparse(self.path)
            cl, _, p = u.path.partition("/api/v2")
            q = dict(urllib.parse.parse_qsl(u.query))
            ln = int(self.headers.get("Content-Length") or 0)
            body = json.loads(self.rfile.read(ln) or b"null") if ln else None
            if self.headers.get("Authorization") != "Bearer " + cfg["key"] or cl.strip("/") != cfg["ok_cluster"]:
                return self.send(401, {"error": "invalid api key"})
            with S["lock"]:
                if m != "GET":
                    S["mut"].append((m, p))
                return self.handle_(m, p, q, body)

        def handle_(self, m, p, q, body):
            br = cfg["mode"] == "branches"
            if p == "/api-key/describe":
                S["describe"] += 1
                if S["describe"] == cfg.get("rate_429_at"):
                    return self.send(429, {"error": "Too Many Requests", "statusCode": 429}, {"Retry-After": "2"})
                return self.send(200, {"id": U(2), "orgId": U(3), "org_slug": "hackathon-team-8", "org_name": "Team 8",
                                       "name": "probe key", "prefix": "sk_test", "lastFour": cfg["key"][-4:],
                                       "createdAt": "2026-11-28T08:00:00Z", "expiresAt": "2026-11-29T00:00:00Z",
                                       "lastUsedAt": None, "revokedAt": None})
            lv = {"id": LIVE, "name": "v3", "slug": "v3", "version_number": 3, "is_published": True, "is_live": True,
                  "environment": "production", "workflow_version": cfg["engine"], "timestamp": "x"}
            wf = {"id": WID, "org_id": U(3), "name": "Weak Sales Agent", "slug": "weak-sales-agent", "tag_ids": [],
                  "timestamp": "x", "latest_version": lv, "live_version": lv,
                  "settings": {"webhooks": [], "audits_enabled": True, "audit_sampling_bps": 10000}}
            if br:  # branch orgs: latest_version is stale (R20), the branch graph carries the engine
                wf["latest_version"] = wf["live_version"] = dict(lv, workflow_version=2)
                wf["deployment_targets"] = [{"id": U(50), "environment": "production", "branch_name": "main",
                                             "head_commit_id": U(51), "active": [{"id": U(52)}]}]
            if p == "/workflows/":
                S["wf_list"] = S.get("wf_list", 0) + 1
                if S["wf_list"] == 1 and cfg.get("rate_429_at"):  # throttled right after the burst
                    return self.send(429, {"error": "Too Many Requests", "statusCode": 429}, {"Retry-After": "0"})
                other = dict(wf, id=U(4), name="Inbound support", slug="inbound-support")
                return self.send(200, {"data": [other, wf], "pagination": {"page": 1, "page_size": 100, "total_pages": 1,
                                                                            "total_records": 2, "has_next_page": False,
                                                                            "has_previous_page": False}})
            if p == "/workflows/%s" % WID:
                return self.send(200, wf)
            if p == "/workflows/%s/branches" % WID:
                if not br:
                    return self.send(200, [])
                return self.send(200, [{"id": k, "name": b["name"], "head_commit": U(51), "working_commit": U(53),
                                        "forked_from_branch_id": None, "can_archive": False} for k, b in S["branches"].items()])
            if p == "/workflows/%s/versions" % WID:
                if br:
                    return self.err(400, "Versions only. On branches, use GET /workflows/{workflow_id}/branches")
                vs = [v["meta"] for v in S["versions"].values()]
                vs.append({"id": DEV, "version_number": 2, "is_published": True, "is_live": True,
                           "environment": "development", "workflow_version": cfg["engine"]})
                return self.send(200, {"data": vs, "pagination": {"page": 1, "page_size": 100, "total_pages": 1,
                                                                   "total_records": len(vs), "has_next_page": False,
                                                                   "has_previous_page": False}})
            mt = re.fullmatch(r"/branches/([^/]+)(/.*)?", p)
            if mt and br and mt.group(1) in S["branches"]:
                return self.branch(m, mt.group(1), mt.group(2) or "", q, body)
            mt = re.fullmatch(r"/versions/([^/]+)/(.*)", p)
            if mt and not br and mt.group(1) in S["versions"]:
                return self.version(m, mt.group(1), mt.group(2), body)
            if p == "/workflows/%s/runs" % WID:
                if cfg.get("runs_404"):
                    return self.err(404, "Workflow not found upstream")
                return self.send(200, {"data": [{"id": U(70), "status": "completed", "annotation": "incorrect",
                                                 "execution_environment": "production", "is_e2e_test": False,
                                                 "data": {"outcome": "lost"}}],
                                       "pagination": {"page": 1, "pageSize": 25, "totalPages": 1, "totalRecords": 1,
                                                      "hasNextPage": False, "hasPreviousPage": False}})
            mt = re.fullmatch(r"/runs/([^/]+)/(sessions|nodes|outputs/[^/]+)", p)
            if mt:
                if mt.group(2) == "sessions":
                    return self.send(200, {"data": [{"id": U(90), "run_id": mt.group(1), "type": "text", "status": "completed",
                                                     "duration": 41, "llm_model": "gpt-4.1"}], "pagination": {}})
                if mt.group(2) == "nodes":
                    return self.send(200, {"data": [{"output_id": U(95), "node_persistent_id": U(19), "node_type": "action",
                                                     "status": "completed"}]})
                return self.send(200, {"data": {"data": {"transcript": "...", "duration": 41, "num_tool_calls": 0}, "input": {}}})
            if p == "/sessions/%s/messages" % U(90):
                return self.send(200, {"data": transcript, "pagination": {}})
            if p.startswith("/billing/usage/runs/"):
                return self.send(200, {"run_id": p.rsplit("/", 1)[1], "workflow_id": WID, "unit": "credits",
                                       "total_credits": 1.5, "components": []})
            if p == "/billing/usage/totals":
                if "start" not in q or "end" not in q:
                    return self.err(400, "start and end required")
                used = sum(1 for r in S["e2e"].values())
                return self.send(200, {"customerId": "c", "startDate": q["start"], "endDate": q["end"],
                                       "usage": {"totalMinutes": 0, "totalEmails": 0, "totalText": 10 + 3 * used}})
            if p == "/billing/usage/credits":
                return self.send(200, {"unit": "credits", "data": [{"workflow_id": WID, "components": [{"category": "llm", "credits": 12.5}]}]})
            if p == "/nodes/%s/northstars" % U(601):
                return self.send(200, {"data": [], "folders": [], "generation_status": "completed"})
            if p == "/workflows/%s/audits/northstars" % WID:
                return self.send(200, {"data": []})
            if p == "/workflows/%s/deployment-targets/%s/deploy-access" % (WID, U(50)):
                return self.send(200, {"can_deploy": True, "window": None})
            if p == "/e2e-scenarios/" and m == "GET":
                return self.send(200, {"scenarios": [scen]})
            if p == "/test-suites/":
                return self.send(200, {"suites": []})
            mt = re.fullmatch(r"/e2e-scenarios/([^/]+)/(run|runs)", p)
            if mt and not br:
                return self.e2e(m, mt.group(2), body)
            return self.err(404, "no stub route %s %s" % (m, p))

        def e2e(self, m, kind, body, branch=None):
            if kind == "run" and m == "POST":
                S["n"] += 1
                rid = U(S["n"] + 1000)
                S["e2e"][rid] = {"polls": 0, "i": len(S["e2e"]), "branch": branch}
                return self.send(202, {"scenarioRunId": rid, "workflowId": WID})
            runs = []
            for rid, r in S["e2e"].items():
                r["polls"] += 1
                done = r["polls"] > 1
                runs.append({"id": rid, "scenario_persistent_id": SC, "status": "completed" if done else "running",
                             "result_state": (("passed" if r["i"] % 3 else "failed") if done else "generating"),
                             "audit_status": "completed" if done else "pending", "target_run_id": U(70) if done else None,
                             "audit_remarks": [{"northstar_name": "Handles price objection",
                                                "grade": "passed" if r["i"] % 3 else "failed"}] if done else [],
                             "error_code": None, "started_at": "x", "completed_at": "y" if done else None})
            return self.send(200, {"runs": runs[::-1]})

        def branch(self, m, bid, rest, q, body):
            B = S["branches"][bid]
            if rest == "" and m == "GET":
                return self.send(200, {"graph_counter": B["gc"], "node_counters": B["counters"],
                                       "branch": {"id": bid, "name": B["name"]}, "nodes": B["nodes"], "edges": [],
                                       "workflow_version": cfg["engine"]})
            if rest == "/fork" and m == "POST":
                S["n"] += 1
                nid = U(S["n"])
                S["branches"][nid] = {"name": body["name"], "nodes": json.loads(json.dumps(B["nodes"])),
                                      "counters": dict(B["counters"]), "gc": B["gc"]}
                return self.send(201, {"id": nid, "name": body["name"], "head_commit": U(51), "working_commit": U(S["n"] + 300)})
            if rest == "/operations" and m == "POST":
                op = body["op"]
                pid = op["nodeId"]
                if body["expected_node_counters"].get(pid) != B["counters"].get(pid):
                    return self.send(409, {"error": "Conflict", "message": "stale counters", "statusCode": 409,
                                           "details": None, "node_conflict": {"node_counters": B["counters"], "nodes": []}})
                n = next(x for x in B["nodes"] if x["persistent_id"] == pid)
                up = op["update"]
                if "prompt" in up:
                    n["prompt"], n["prompt_md"] = up["prompt"], plate_md(up["prompt"])
                if "prompt_md" in up:
                    n["prompt_md"] = up["prompt_md"]
                    if up["prompt_md"] != plate_md(n["prompt"]):
                        n["prompt"] = [{"type": "paragraph", "children": [{"text": l}]} for l in up["prompt_md"].split("\n")]
                prev = B["gc"]
                B["counters"][pid] += 1
                B["gc"] += 1
                return self.send(200, {"node_counters": B["counters"], "graph_counter": B["gc"], "success": True,
                                       "previous_graph_counter": prev})
            if rest == "/e2e-scenarios" and m == "GET":
                return self.send(200, {"scenarios": [scen] if bid == BASE else []})
            if rest == "/test-suites" and m == "GET":
                return self.send(200, {"suites": [{"id": U(60), "persistent_id": U(61), "name": "regression",
                                                   "origin": "manual"}] if bid == BASE else []})
            if rest == "/nodes/%s/northstars" % PID:
                ns = [{"id": U(62), "persistent_id": U(63), "name": "Handles price objection", "category": "notes",
                       "priority": "high", "enabled": True}]
                return self.send(200, {"data": ns if bid == BASE else [], "suggestions": [], "folders": [],
                                       "generation_status": "completed"})
            mt = re.fullmatch(r"/e2e-scenarios/([^/]+)/(run|runs)", rest)
            if mt and mt.group(1) == SC:
                return self.e2e(m, mt.group(2), body, bid)
            return self.err(404, "no stub branch route %s %s" % (m, rest))

        def version(self, m, vid, rest, body):
            V = S["versions"][vid]
            if rest == "" and m == "GET":
                return self.send(200, dict(V["meta"], node_count=len(V["nodes"]), node_counts_by_type={"prompt": 1},
                                           events=[{"event_id": U(5), "name": "AI Agent"}], changelog=[]))
            if rest == "nodes" and m == "GET":
                return self.send(200, {"data": V["nodes"]})
            if rest == "fork" and m == "POST":
                S["n"] += 1
                nid = U(S["n"] + 2000)
                meta = dict(V["meta"], id=nid, version_number=9, is_published=False, is_live=False, environment=None,
                            warnings=["engine v2 fork: cannot be published through the public API until upgraded"])
                nodes = json.loads(json.dumps(V["nodes"]))
                for i, n in enumerate(nodes):
                    n["id"] = U(S["n"] + 3000 + i)
                S["versions"][nid] = {"meta": meta, "nodes": nodes}
                return self.send(201, meta)
            mt = re.fullmatch(r"nodes/([^/]+)", rest)
            if mt:
                n = next((x for x in V["nodes"] if x["id"] == mt.group(1)), None)
                if n is None:
                    return self.err(404, "node not found")
                if m == "PUT":
                    if V["meta"].get("is_published"):
                        return self.err(409, "published versions are immutable; fork first")
                    if "prompt_md" in body:
                        n["prompt_md"] = body["prompt_md"]
                    return self.send(200, {"data": n})
                return self.send(200, {"data": n})
            if rest == "publish" and m == "POST":
                if cfg["engine"] == 2:
                    return self.err(400, "Workflow engine v2 versions cannot be published through the public API")
                V["meta"].update(is_published=True, is_live=True, environment=body.get("environment"))
                return self.send(200, {"id": vid, "is_published": True, "is_live": True, "environment": body.get("environment")})
            return self.err(404, "no stub version route %s %s" % (m, rest))

    srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, S


def self_test():
    import tempfile
    here = os.path.dirname(os.path.abspath(__file__))
    out_root = os.path.join(here, "selftest_out")
    key = "sk_test_SELFTEST_" + hashlib.sha256(os.urandom(8)).hexdigest()[:20]
    fails, checks = [], 0

    def check(cond, label):
        nonlocal checks
        checks += 1
        if not cond:
            fails.append(label)
        print("  [%s] %s" % ("ok" if cond else "FAIL", label))

    def run_case(name, cfg, **flags):
        srv, S = build_stub(dict(cfg, key=key))
        base = "http://127.0.0.1:%d" % srv.server_address[1]
        clusters = {"us": base + "/us/api/v2", "eu": base + "/eu/api/v2"}
        ns = argparse.Namespace(workflow=None, scenario=None, rate_n=20, write_probe=False, publish_probe=False,
                                e2e_probe=0, e2e_timeout=20, poll_s=0.05, out=os.path.join(out_root, name))
        for k, v in flags.items():
            setattr(ns, k, v)
        buf, old = io.StringIO(), sys.stdout
        sys.stdout = buf
        try:
            R = Probe(ns, key, clusters, no_proxy=True).run()
            js, md = write_outputs(R, ns.out, key)
        finally:
            sys.stdout = old
            srv.shutdown()
        print("case %s: %d calls, %d mutating, errors=%s" % (name, R["call_count"], len(S["mut"]), R["errors"]))
        check(key not in js and key not in md and key not in buf.getvalue(), "%s: key absent from report, PROBE.md, stdout" % name)
        check(os.path.exists(os.path.join(ns.out, "PROBE.md")) and "| Engine version |" in md, "%s: PROBE.md written" % name)
        return R, S, js

    print("self-test: stub server on 127.0.0.1, no network")
    # A: EU cluster, branches, engine 3, all probes
    R, S, _ = run_case("A_branches", {"ok_cluster": "eu", "mode": "branches", "engine": 3, "rate_429_at": 15},
                       write_probe=True, e2e_probe=3)
    g, W, E = R.get("graph") or {}, R.get("write_probe") or {}, R.get("e2e_probe") or {}
    check(R["errors"] == [], "A: no step errors")
    check(R["cluster"]["chosen"] == "eu" and R["cluster"]["tried"]["us"]["status"] == 401, "A: cluster detected eu (us 401)")
    check(R["key"]["org_slug"] == "hackathon-team-8" and "lastFour" not in R["key"], "A: key described, lastFour dropped")
    check(R["rate_limit"]["count_429"] == 1 and R["rate_limit"]["retry_after"] == ["2"], "A: 429 + Retry-After recorded")
    check(R["workflows"]["chosen_id"] == "00000000-0000-4000-8000-000000000001", "A: sales workflow chosen by name")
    check(R["engine_version"] == 3 and R["workspace_mode"] == "branches", "A: engine 3, branches mode")
    check(R.get("engine_version_workflow_detail") == 2, "A: branch graph engine beats stale latest_version")
    check(R["workflows"].get("count") == 2, "A: 429 after the burst retried, workflows listed")
    check("Let me show you value." in (R.get("transcript") or {}).get("sample", [{}] * 3)[2].get("content", ""),
          "A: non-string message content kept in sample")
    check(g["agent_node"]["persistent_id"] == "00000000-0000-4000-8000-000000000020" and g["agent_node"]["plate"]["is_list"]
          and g["agent_node"]["plate"]["variable_refs"] == [{"group_id": "trigger", "variable_id": "company"}],
          "A: agent node + Plate vars")
    check(isinstance(R["agent_raw"]["prompt_plate"], list) and g["agent_node"]["plate_text_matches_md"] is True, "A: raw Plate saved")
    check([t["name"] for t in g["tools"]] == ["book_meeting"] and any("book_meeting" in c["label"] for c in g["sale_event_candidates"]),
          "A: tools + sale-event candidate")
    check(R["runs"]["ok"] and R["transcript"]["message_count"] == 3 and R["transcript"]["source"] == "runs_list"
          and R["transcript"]["type"] == "text", "A: runs + transcript (text session)")
    check(R["northstars"]["enabled"] == 1 and R["e2e_scenarios"]["count"] == 1 and R["test_suites"]["count"] == 1,
          "A: northstars, scenarios, suites")
    check(R["usage"]["totals"] is not None and R["usage"]["workflow_credits_7d"] == 12.5, "A: usage totals + credits")
    check(R["publish_via_api"]["possible"] is True, "A: deploy-access read")
    check(W.get("plate_write", {}).get("plate_equal") and W.get("md_write", {}).get("md_equal")
          and W["md_write"]["plate_equal"], "A: write probe Plate + md round trip equal")
    check(W.get("stale_counter", {}).get("conflict_409") and W["stale_counter"]["has_node_conflict"]
          and W["stale_counter"]["sent_counter"] != W["stale_counter"]["current_counter"], "A: stale counter -> 409")
    check(W.get("fork_copies", {}).get("e2e_scenarios") == 0, "A: fork-copies-scenarios fact recorded")
    base_writes = [p for m_, p in S["mut"] if "/branches/00000000-0000-4000-8000-000000000010/operations" in p]
    check(base_writes == [], "A: no write touched the base branch")
    s = E.get("summary") or {}
    check(s.get("terminal") == 3 and s.get("concurrent_all_terminal") and len([r for r in E["runs"] if "latency_s" in r]) == 3,
          "A: e2e 3 runs terminal with latency")
    check(s.get("credits_per_run_mean") == 1.5 and E["usage_after"]["totals"]["totalText"] > E["usage_before"]["totals"]["totalText"],
          "A: e2e cost + usage before/after")
    check(s.get("aa_agreement") is not None and set(R["observed_enums"]["result_state"]) >= {"generating", "passed"},
          "A: A/A agreement + observed enums")
    # B: US cluster, versions, engine 2, runs 404, publish refusal
    R, S, _ = run_case("B_versions", {"ok_cluster": "us", "mode": "versions", "engine": 2, "runs_404": True},
                       write_probe=True, publish_probe=True, e2e_probe=2)
    W, P = R.get("write_probe") or {}, R.get("publish_probe") or {}
    check(R["errors"] == [], "B: no step errors")
    check(R["cluster"]["chosen"] == "us" and R["workspace_mode"] == "versions" and R["engine_version"] == 2, "B: us, versions, engine 2")
    check(R["runs"]["ok"] is False and R["runs"]["status"] == 404 and "Workflow not found upstream" in R["runs"]["error"],
          "B: runs 404 'Workflow not found upstream' recorded")
    check(R["transcript"].get("source") == "e2e_target_run" and R["transcript"]["message_count"] == 3, "B: transcript via e2e fallback")
    check(R["northstars"]["enabled"] == 0, "B: zero enabled northstars recorded")
    check(R["publish_via_api"]["possible"] is False, "B: publish impossible inferred from engine 2")
    check(W.get("md_write", {}).get("md_equal") is True and W.get("fork_engine") == 2, "B: version fork + prompt_md round trip")
    check(P.get("refused") and P.get("engine_v2_refusal") and P.get("status") == 400, "B: engine v2 publish refusal recorded")
    check(not any(p.endswith("/publish") and "000000000040" in p for _, p in S["mut"]), "B: live version never published")
    check((R.get("e2e_probe") or {}).get("summary", {}).get("terminal") == 2, "B: versions e2e runs terminal")
    # C: default flags are read-only
    R, S, _ = run_case("C_readonly", {"ok_cluster": "eu", "mode": "branches", "engine": 3})
    check(S["mut"] == [] and R["mutating_calls"] == [], "C: default run makes zero mutating calls")
    check(R["write_probe"].get("skipped") and R["e2e_probe"].get("skipped"), "C: write/e2e skipped by default")
    # guard unit checks
    for label, tgt, kw in [("live version", {"id": "v", "is_live": True}, {}),
                           ("published version", {"id": "v", "is_published": True}, {}),
                           ("base branch id", {"id": "b"}, {"protected_ids": {"b"}}),
                           ("deployment-target branch", {"id": "f", "name": "main"}, {"protected_names": {"main"}})]:
        try:
            assert_writable("x", tgt, **kw)
            check(False, "guard refuses %s" % label)
        except Refused:
            check(True, "guard refuses %s" % label)
    print("self-test: %d/%d checks passed" % (checks - len(fails), checks))
    return 0 if not fails else 1


# --------------------------------------------------------------------------- main
def main(argv=None):
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    ap = argparse.ArgumentParser(description="HappyRobot first-ten-minutes probe (read-only by default)")
    ap.add_argument("--self-test", action="store_true", help="run against the built-in localhost stub")
    ap.add_argument("--out", default=".", help="directory for probe_report.json and PROBE.md")
    ap.add_argument("--cluster", choices=["us", "eu"], help="skip detection, use one cluster")
    ap.add_argument("--workflow", help="workflow id, slug or name substring (default: auto-pick)")
    ap.add_argument("--rate-n", type=int, default=20, help="rapid describe calls for the rate-limit probe (0 = off)")
    ap.add_argument("--write-probe", action="store_true", help="fork, write prompt back unchanged, read back, compare")
    ap.add_argument("--publish-probe", action="store_true", help="versions mode: try publishing the unchanged fork to development")
    ap.add_argument("--e2e-probe", type=int, default=0, metavar="N", help="run one scenario N times (max %d; costs credits)" % E2E_MAX)
    ap.add_argument("--scenario", help="scenario name / persistent_id / id for --e2e-probe")
    ap.add_argument("--e2e-timeout", type=float, default=420,
                    help="seconds to wait for e2e runs (default keeps the whole probe under 10 min)")
    ap.add_argument("--poll-s", type=float, default=10, help="e2e poll interval seconds")
    a = ap.parse_args(argv)
    if a.self_test:
        return self_test()
    key = os.environ.get("HAPPYROBOT_API_KEY", "").strip()
    if not key:
        print("HAPPYROBOT_API_KEY is not set. next: export HAPPYROBOT_API_KEY=<key> and re-run")
        return 1
    if a.publish_probe and not a.write_probe:
        print("--publish-probe needs --write-probe (it publishes only the unchanged fork). next: add --write-probe")
        return 1
    clusters = {a.cluster: CLUSTERS[a.cluster]} if a.cluster else CLUSTERS
    R = Probe(a, key, clusters).run()
    write_outputs(R, a.out, key)
    print(scrub(md_report(R), key))
    print("wrote %s" % os.path.abspath(os.path.join(a.out, "probe_report.json")))
    if not (R.get("cluster") or {}).get("chosen"):
        print("no cluster accepted the key. next: check the key and the base URLs in CLUSTERS")
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
