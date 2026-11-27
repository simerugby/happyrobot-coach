"""Single-shot model calls (L0). One function, three backends chosen by COACH_LLM:

    complete(model, system, messages, *, schema=None, effort=None, max_tokens=2000) -> dict
    -> {"text": str, "json": object|None, "usage": {"in", "out", "cache_read"}, "backend": "cli|api|stub"}

COACH_LLM=stub (the default when unset): replies from a StubLLM (set_stub(), or the JSON file named by
                COACH_LLM_STUB). Never touches the network.
COACH_LLM=cli:  the claude CLI with the SPIKE.md flags, ANTHROPIC_API_KEY and ANTHROPIC_AUTH_TOKEN stripped
                (subscription auth), run from an empty temp dir, one stream-json user line in, read to the
                result event. Output cap via CLAUDE_CODE_MAX_OUTPUT_TOKENS.
COACH_LLM=api:  urllib POST {ANTHROPIC_BASE_URL or https://api.anthropic.com}/v1/messages, x-api-key from
                ANTHROPIC_API_KEY, cache_control on the system block, effort in output_config.effort.

No sampling parameters are ever sent (R09). messages: [{"role": "user"|"assistant", "content": str}].
schema: a JSON Schema dict (subset: contracts.schema_errors), a contracts kind name ("Tag", "Card", ...)
or a callable(obj) -> list[str] of errors. On a miss the call is retried once with the validation errors
appended; a second miss raises contracts.SchemaError (factory-loops §8).
"usage.in" counts uncached input plus cache-creation tokens; cache reads are reported apart.
"""
import json
import os
import shutil
import subprocess
import tempfile
import urllib.error
import urllib.request

from . import contracts

MODELS = ("claude-opus-5-5", "claude-sonnet-5-5", "claude-haiku-5-5")
EFFORTS = ("low", "medium", "high", "xhigh", "max")
BACKENDS = ("cli", "api", "stub")
API_VERSION = "2023-06-01"
SAMPLING_PARAMS = ("temperature", "top_p", "top_k")  # never sent; tests assert their absence
_STUB = None


class LLMError(Exception):
    """A model call failed in a way a retry of the same request will not fix."""


class LLMTransient(LLMError):
    """429 / 5xx / overload / timeout: the caller may back off and retry. retry_after in seconds or None."""
    def __init__(self, msg, status=None, retry_after=None):
        self.status, self.retry_after = status, retry_after
        super().__init__(msg)


def set_stub(stub):
    """Install the StubLLM that COACH_LLM=stub serves from (None clears it)."""
    global _STUB
    _STUB = stub


def request_key(model, system, messages, schema=None, effort=None):
    """The request hash a StubLLM keys replies on. max_tokens is excluded: it caps, it does not steer."""
    return contracts.canonical_hash({"model": model, "system": system, "messages": messages,
                                     "schema": schema if not callable(schema) else getattr(schema, "__name__", "fn"),
                                     "effort": effort})


def complete(model, system, messages, *, schema=None, effort=None, max_tokens=2000):
    backend = os.environ.get("COACH_LLM", "stub").strip().lower() or "stub"
    return _complete(backend, None, model, system, messages, schema=schema, effort=effort, max_tokens=max_tokens)


def _complete(backend, stub, model, system, messages, *, schema=None, effort=None, max_tokens=2000):
    if backend not in BACKENDS:
        raise ValueError(f"COACH_LLM={backend!r}; expected one of {BACKENDS}")
    if model not in MODELS:
        raise ValueError(f"model {model!r} is not one of {MODELS}")
    if effort is not None and effort not in EFFORTS:
        raise ValueError(f"effort {effort!r} is not one of {EFFORTS}")
    if not (isinstance(max_tokens, int) and not isinstance(max_tokens, bool) and max_tokens >= 1):
        raise ValueError("max_tokens must be a positive int: every call is capped")
    if not isinstance(system, str):
        raise ValueError("system must be a string")
    msgs = _norm_messages(messages)
    req = {"model": model, "system": system, "messages": msgs, "schema": schema, "effort": effort,
           "max_tokens": max_tokens}
    r = _call(backend, stub, req)
    if schema is None:
        r["json"] = _try_json(r["text"])
        return r
    value, errs = _check_schema(r["text"], schema)
    if not errs:
        r["json"] = value
        return r
    retry = dict(req, messages=msgs + [
        {"role": "assistant", "content": r["text"]},
        {"role": "user", "content": "Your reply failed validation:\n- " + "\n- ".join(errs[:20])
         + "\nReply again with only the corrected JSON value, no prose and no code fences."}])
    r2 = _call(backend, stub, retry)
    r2["usage"] = {k: r["usage"].get(k, 0) + r2["usage"].get(k, 0) for k in ("in", "out", "cache_read")}
    value, errs2 = _check_schema(r2["text"], schema)
    if errs2:
        raise contracts.SchemaError(f"schema miss after 1 retry: {errs2[:5]}", errs2, r2["text"])
    r2["json"] = value
    return r2


def _call(backend, stub, req):
    if backend == "stub":
        text, usage = _stub_call(stub, req)
    elif backend == "cli":
        text, usage = _cli_call(req)
    else:
        text, usage = _api_call(req)
    return {"text": text, "json": None, "usage": usage, "backend": backend}


def _norm_messages(messages):
    if isinstance(messages, str):
        messages = [{"role": "user", "content": messages}]
    if not isinstance(messages, list) or not messages:
        raise ValueError("messages must be a non-empty list of {role, content}")
    out = []
    for m in messages:
        if not (isinstance(m, dict) and m.get("role") in ("user", "assistant") and "content" in m):
            raise ValueError(f"bad message {m!r}")
        out.append({"role": m["role"], "content": m["content"]})
    if out[-1]["role"] != "user":
        raise ValueError("the last message must be a user turn (no assistant prefill)")
    return out


# ------------------------------------------------------------------ schema handling
def _schema_instruction(schema):
    if schema is None or callable(schema):
        return ""
    if isinstance(schema, str):
        return ("\n\nReply with only one JSON object shaped like the coach record '%s', for example:\n%s\n"
                "No prose, no code fences." % (schema, contracts.canonical_json(contracts.example(schema))))
    return ("\n\nReply with only one JSON value that matches this JSON Schema, no prose and no code fences:\n"
            + contracts.canonical_json(schema))


def _system_text(req):
    return req["system"] + _schema_instruction(req["schema"])


def _check_schema(text, schema):
    value = _try_json(text, any_value=True)
    if value is None:
        return None, ["the reply is not a JSON value"]
    if isinstance(schema, str):
        errs = contracts.errors(schema, value)
    elif callable(schema):
        errs = list(schema(value) or [])
    else:
        errs = contracts.schema_errors(schema, value)
    return value, errs


def _try_json(text, any_value=False):
    """Parse a JSON reply: the whole text, a fenced block, or the outermost {...} / [...] span."""
    if not isinstance(text, str):
        return None
    cands = [text.strip()]
    if "```" in text:
        parts = text.split("```")
        for p in parts[1::2]:
            cands.append(p.split("\n", 1)[1] if p.lstrip().lower().startswith("json") and "\n" in p else p)
    for o, c in (("{", "}"), ("[", "]")):
        i, j = text.find(o), text.rfind(c)
        if 0 <= i < j:
            cands.append(text[i:j + 1])
    for s in cands:
        try:
            v = json.loads(s)
        except (ValueError, TypeError):
            continue
        if any_value or isinstance(v, dict):
            return v
    return None


# ------------------------------------------------------------------ stub backend
def _stub_call(stub, req):
    stub = stub or _STUB
    if stub is None and os.environ.get("COACH_LLM_STUB"):
        from .stubs import StubLLM
        stub = StubLLM.load(os.environ["COACH_LLM_STUB"])
        set_stub(stub)
    if stub is None:
        raise LLMError("COACH_LLM=stub but no StubLLM is installed (llm.set_stub or COACH_LLM_STUB=<file>)")
    text = stub.reply_for(req)
    usage = {"in": _est_tokens(_system_text(req)) + sum(_est_tokens(m["content"]) for m in req["messages"]),
             "out": min(_est_tokens(text), req["max_tokens"]), "cache_read": 0}
    return text, usage


def _est_tokens(x):
    s = x if isinstance(x, str) else json.dumps(x, ensure_ascii=False)
    return max(1, len(s) // 4)


# ------------------------------------------------------------------ cli backend (SPIKE.md)
CLI_TIMEOUT_S = float(os.environ.get("COACH_LLM_TIMEOUT", "300"))
_ARGV_SYSTEM_MAX = 20000  # longer system prompts go through --system-prompt-file (Windows argv limit)


def cli_argv(req, workdir):
    """The SPIKE.md command line for one request (exposed for tests and `coach doctor`)."""
    exe = shutil.which("claude") or "claude"
    system = _system_text(req)
    argv = [exe, "-p", "--model", req["model"]]
    if len(system) > _ARGV_SYSTEM_MAX:
        path = os.path.join(workdir, "system.md")
        with open(path, "w", encoding="utf-8") as f:
            f.write(system)
        argv += ["--system-prompt-file", path]
    else:
        argv += ["--system-prompt", system]
    if req["effort"]:
        argv += ["--effort", req["effort"]]
    argv += ["--tools", "", "--strict-mcp-config", "--setting-sources", "", "--disable-slash-commands",
             "--no-session-persistence", "--input-format", "stream-json", "--output-format", "stream-json",
             "--verbose"]
    return argv


def cli_env(req):
    env = dict(os.environ)
    for k in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN"):
        env.pop(k, None)
    env["CLAUDE_CODE_MAX_OUTPUT_TOKENS"] = str(req["max_tokens"])
    return env


def _render_prompt(messages):
    """The CLI takes one user turn: a multi-turn history is rendered as data inside it."""
    if len(messages) == 1:
        c = messages[0]["content"]
        return c if isinstance(c, str) else json.dumps(c, ensure_ascii=False)
    lines = ["Earlier turns of this exchange, for context:"]
    for m in messages[:-1]:
        c = m["content"] if isinstance(m["content"], str) else json.dumps(m["content"], ensure_ascii=False)
        lines.append(f"<{m['role']}>\n{c}\n</{m['role']}>")
    last = messages[-1]["content"]
    lines.append("Now answer this:\n" + (last if isinstance(last, str) else json.dumps(last, ensure_ascii=False)))
    return "\n\n".join(lines)


def _run_process(argv, stdin_text, env, cwd, timeout):
    """Run one CLI process; returns (returncode, stdout, stderr). Tests replace this function."""
    p = subprocess.run(argv, input=stdin_text, capture_output=True, text=True, encoding="utf-8",
                       errors="replace", env=env, cwd=cwd, timeout=timeout)
    return p.returncode, p.stdout, p.stderr


def _cli_call(req):
    workdir = tempfile.mkdtemp(prefix="coach-llm-")
    try:
        line = json.dumps({"type": "user", "message": {"role": "user", "content": _render_prompt(req["messages"])}},
                          ensure_ascii=False) + "\n"
        try:
            rc, out, err = _run_process(cli_argv(req, workdir), line, cli_env(req), workdir, CLI_TIMEOUT_S)
        except subprocess.TimeoutExpired as e:
            raise LLMTransient(f"claude CLI timed out after {CLI_TIMEOUT_S:.0f} s") from e
        except FileNotFoundError as e:
            raise LLMError("claude CLI not found on PATH") from e
    finally:
        shutil.rmtree(workdir, ignore_errors=True)
    result = None
    for raw in (out or "").splitlines():
        raw = raw.strip()
        if not raw.startswith("{"):
            continue
        try:
            ev = json.loads(raw)
        except ValueError:
            continue
        if ev.get("type") == "result":
            result = ev
    if result is None:
        raise LLMTransient(f"claude CLI gave no result event (rc={rc}): {(err or out or '')[-300:]}")
    if result.get("is_error") or not isinstance(result.get("result"), str):
        msg = str(result.get("result") or result.get("subtype") or "error")
        if "rate" in msg.lower() or "overload" in msg.lower() or "limit" in msg.lower():
            raise LLMTransient(f"claude CLI: {msg[:300]}")
        raise LLMError(f"claude CLI: {msg[:300]}")
    return result["result"], _usage(result.get("usage") or {})


def _usage(u):
    return {"in": int(u.get("input_tokens") or 0) + int(u.get("cache_creation_input_tokens") or 0),
            "out": int(u.get("output_tokens") or 0), "cache_read": int(u.get("cache_read_input_tokens") or 0)}


# ------------------------------------------------------------------ api backend (raw REST)
API_TIMEOUT_S = float(os.environ.get("COACH_LLM_API_TIMEOUT", "300"))


def api_body(req):
    """The /v1/messages body for one request (exposed for tests): no sampling parameters, cached system."""
    body = {"model": req["model"], "max_tokens": req["max_tokens"],
            "system": [{"type": "text", "text": _system_text(req), "cache_control": {"type": "ephemeral"}}],
            "messages": req["messages"]}
    if req["effort"]:
        body["output_config"] = {"effort": req["effort"]}
    return body


def _api_call(req):
    key = os.environ.get("ANTHROPIC_API_KEY")
    if not key:
        raise LLMError("COACH_LLM=api needs ANTHROPIC_API_KEY")
    url = os.environ.get("ANTHROPIC_BASE_URL", "https://api.anthropic.com").rstrip("/") + "/v1/messages"
    data = json.dumps(api_body(req)).encode("utf-8")
    hreq = urllib.request.Request(url, data=data, method="POST", headers={
        "content-type": "application/json", "x-api-key": key, "anthropic-version": API_VERSION})
    try:
        with urllib.request.urlopen(hreq, timeout=API_TIMEOUT_S) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        detail = e.read().decode("utf-8", "replace")[:300]
        if e.code == 429 or e.code >= 500:
            ra = e.headers.get("retry-after") if e.headers else None
            raise LLMTransient(f"API {e.code}: {detail}", status=e.code,
                               retry_after=float(ra) if ra and ra.replace(".", "", 1).isdigit() else None) from e
        raise LLMError(f"API {e.code}: {detail}") from e
    except (urllib.error.URLError, TimeoutError, ConnectionError) as e:
        raise LLMTransient(f"API connection error: {e}") from e
    if payload.get("stop_reason") == "refusal":
        raise LLMError(f"API refusal: {payload.get('stop_details')}")
    text = "".join(b.get("text", "") for b in payload.get("content", []) if b.get("type") == "text")
    return text, _usage(payload.get("usage") or {})
