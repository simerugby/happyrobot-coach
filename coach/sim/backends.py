"""Model backends for the twin (L3). A backend opens one Side per conversation role:

    side = backend.open(model, system)
    text, usage = side.reply(messages, max_tokens)    # messages: the full [{role, content}] view of that side
    side.close()

LLMBackend("stub", stub=StubLLM)  coach.llm's stub path, keyed by request hash.
LLMBackend("api", pacer=Pacer())  coach.llm's raw REST body (no sampling parameters, cache_control on the
                                  system block) under a Pacer: concurrency starts low, steps up at most once a
                                  minute, halves on 429 and sleeps Retry-After before the same request again.
CliBackend()                      one persistent stream-json claude process per side (SPIKE.md flags, API key
                                  stripped); only the new user turn is written, earlier turns live in the process.
"""
import json
import os
import shutil
import subprocess
import tempfile
import threading
import time

from .. import llm


class Pacer:
    """Adaptive concurrency for the API backend. events: [(kind, t, limit)], kind in up|down|backoff."""

    def __init__(self, start=2, ceiling=16, floor=1, step_s=60.0, max_retries=6, base_backoff=1.0,
                 clock=time.monotonic, sleep=time.sleep):
        self.limit, self.ceiling, self.floor, self.step_s = start, ceiling, floor, step_s
        self.max_retries, self.base_backoff = max_retries, base_backoff
        self.clock, self.sleep = clock, sleep
        self.inflight, self.cool_until = 0, 0.0
        self.last_change = clock()
        self.events = []
        self._cv = threading.Condition()

    def _acquire(self):
        with self._cv:
            while self.inflight >= self.limit:
                self._cv.wait(0.05)
            self.inflight += 1
            wait = self.cool_until - self.clock()
        if wait > 0:
            self.sleep(wait)

    def _release(self):
        with self._cv:
            self.inflight -= 1
            self._cv.notify_all()

    def _ok(self):
        with self._cv:
            now = self.clock()
            if self.limit < self.ceiling and now - self.last_change >= self.step_s:
                self.limit += 1
                self.last_change = now
                self.events.append(("up", now, self.limit))
                self._cv.notify_all()

    def _transient(self, e, attempt):
        with self._cv:
            now = self.clock()
            if getattr(e, "status", None) == 429:
                self.limit = max(self.floor, self.limit // 2)
                self.last_change = now
                self.events.append(("down", now, self.limit))
            else:
                self.events.append(("backoff", now, self.limit))
            ra = getattr(e, "retry_after", None)
            wait = float(ra) if ra is not None else self.base_backoff * (2 ** attempt)
            self.cool_until = max(self.cool_until, now + wait)
            return wait

    def call(self, fn):
        for attempt in range(self.max_retries + 1):
            self._acquire()
            try:
                out = fn()
            except llm.LLMTransient as e:
                self._release()
                wait = self._transient(e, attempt)
                if attempt >= self.max_retries:
                    raise
                self.sleep(wait)
                continue
            except BaseException:
                self._release()
                raise
            self._release()
            self._ok()
            return out
        raise AssertionError("unreachable")  # pragma: no cover


class _LLMSide:
    def __init__(self, kind, stub, pacer, model, system):
        self.kind, self.stub, self.pacer, self.model, self.system = kind, stub, pacer, model, system

    def reply(self, messages, max_tokens):
        def go():
            r = llm._complete(self.kind, self.stub, self.model, self.system, messages, max_tokens=max_tokens)
            return r["text"], dict(r["usage"])
        return self.pacer.call(go) if self.pacer else go()

    def close(self):
        pass


class LLMBackend:
    def __init__(self, kind="stub", *, stub=None, pacer=None):
        if kind not in ("stub", "api", "cli"):
            raise ValueError(f"backend kind {kind!r}")
        self.kind, self.stub = kind, stub
        self.pacer = pacer if pacer is not None else (Pacer() if kind == "api" else None)

    def open(self, model, system):
        return _LLMSide(self.kind, self.stub, self.pacer, model, system)

    def capacity(self):
        if self.kind == "api":
            return self.pacer.ceiling
        return 16 if self.kind == "cli" else 8


def _render_context(messages):
    """First write of a side that starts mid-conversation (replay): earlier turns as data, then the new turn."""
    if len(messages) == 1:
        return messages[0]["content"]
    lines = ["The conversation so far, for context (you wrote the 'you' lines):"]
    for m in messages[:-1]:
        who = "you" if m["role"] == "assistant" else "them"
        lines.append(f"<{who}>\n{m['content']}\n</{who}>")
    lines.append("Their new message:\n" + messages[-1]["content"])
    return "\n\n".join(lines)


class _CliSide:
    def __init__(self, popen, exe, model, system, timeout):
        self.workdir = tempfile.mkdtemp(prefix="coach-twin-")
        req = {"model": model, "system": system, "messages": [], "schema": None, "effort": "low", "max_tokens": 600}
        argv = llm.cli_argv(req, self.workdir)
        if exe:
            argv[0] = exe
        self.env = llm.cli_env(req)
        self.proc = popen(argv, cwd=self.workdir, env=self.env, text=True, encoding="utf-8", errors="replace",
                          stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        self.sent = 0  # messages of the side's view already inside the process
        self.timeout = timeout

    def reply(self, messages, max_tokens):
        new = messages[self.sent:]
        content = _render_context(messages) if self.sent == 0 else "\n\n".join(
            m["content"] for m in new if m["role"] == "user")
        self.proc.stdin.write(json.dumps({"type": "user", "message": {"role": "user", "content": content}},
                                         ensure_ascii=False) + "\n")
        self.proc.stdin.flush()
        box = {}

        def pump():  # readline blocks, so the wait runs here and the timeout is enforced by join()
            try:
                box["out"] = self._read_result(messages)
            except BaseException as e:  # noqa: BLE001 - re-raised in the caller's thread
                box["err"] = e
        th = threading.Thread(target=pump, daemon=True)
        th.start()
        th.join(self.timeout)
        if th.is_alive():
            self.proc.kill()  # unblocks the reader; the side is dead and the conversation reports env_error
            raise llm.LLMTransient(f"claude stream timed out after {self.timeout:.0f} s")
        if "err" in box:
            raise box["err"]
        return box["out"]

    def _read_result(self, messages):
        while True:
            line = self.proc.stdout.readline()
            if not line:
                raise llm.LLMTransient(f"claude stream closed (rc={self.proc.poll()})")
            try:
                ev = json.loads(line)
            except ValueError:
                continue
            if ev.get("type") != "result":
                continue
            if ev.get("is_error") or ev.get("subtype") != "success":
                msg = str(ev.get("result") or ev.get("subtype"))[:300]
                raise llm.LLMTransient(f"claude CLI: {msg}")
            self.sent = len(messages) + 1  # the reply becomes the next assistant message of the view
            return (ev.get("result") or "").strip(), llm._usage(ev.get("usage") or {})

    def close(self):
        try:
            self.proc.stdin.close()
            self.proc.wait(timeout=20)
        except Exception:  # noqa: BLE001 - a stuck process is killed
            self.proc.kill()
        shutil.rmtree(self.workdir, ignore_errors=True)


class CliBackend:
    kind = "cli"

    def __init__(self, *, popen=subprocess.Popen, exe=None, timeout=300.0, concurrency=16):
        self.popen, self.exe, self.timeout, self.concurrency = popen, exe, timeout, concurrency

    def open(self, model, system):
        return _CliSide(self.popen, self.exe or os.environ.get("COACH_CLAUDE_EXE"), model, system, self.timeout)

    def capacity(self):
        return self.concurrency
