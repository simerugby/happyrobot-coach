#!/usr/bin/env python3
"""Local twin: one seller prompt vs one persona through the claude CLI (subscription auth,
stream-json, one persistent process per side; flags from build/gym-spike/SPIKE.md).
The referee (OUTCOME parser, transcript audit) lives in referee.py. Stdlib only.

Only check_buyers.py --live calls run_many(); every claude process launched is counted in
sanity/calls_used.json and refused past CALL_CAP.
"""
import importlib.util, json, os, shutil, subprocess, threading, time

HERE = os.path.dirname(os.path.abspath(__file__))
_spec = importlib.util.spec_from_file_location("referee", os.path.join(HERE, "referee.py"))
referee = importlib.util.module_from_spec(_spec); _spec.loader.exec_module(referee)
parse_outcome, audit = referee.parse_outcome, referee.audit  # adapter names kept
CALL_CAP = 40
CALLS_FILE = os.path.join(HERE, "sanity", "calls_used.json")
SCRATCH = os.path.expanduser("~/.cache/happyrobot-scratch/empty")  # empty cwd: no CLAUDE.md, hooks, skills
CLAUDE = shutil.which("claude") or os.path.expanduser("~/.local/bin/claude.exe")
ENV = {k: v for k, v in os.environ.items() if k not in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN")}
MIN_FLAGS = ["--effort", "low", "--tools", "", "--strict-mcp-config", "--setting-sources", "",
             "--disable-slash-commands", "--no-session-persistence",
             "--input-format", "stream-json", "--output-format", "stream-json", "--verbose"]
_lock = threading.Lock()


def _claim_calls(n):
    with _lock:
        try:
            used = json.load(open(CALLS_FILE, encoding="utf-8"))["claude_processes"]
        except (OSError, ValueError, KeyError):
            used = 0
        if used + n > CALL_CAP:
            raise RuntimeError(f"call cap: {used} used, {n} more would pass {CALL_CAP}")
        os.makedirs(os.path.dirname(CALLS_FILE), exist_ok=True)
        json.dump({"claude_processes": used + n, "cap": CALL_CAP}, open(CALLS_FILE, "w", encoding="utf-8"))


def auth_method():
    out = subprocess.run([CLAUDE, "auth", "status"], cwd=SCRATCH, env=ENV, capture_output=True, text=True,
                         encoding="utf-8", errors="replace", timeout=60).stdout
    return json.loads(out).get("authMethod")


class Side:
    def __init__(self, model, system):
        self.proc = subprocess.Popen([CLAUDE, "-p", "--model", model, "--system-prompt", system] + MIN_FLAGS,
                                     cwd=SCRATCH, env=ENV, text=True, encoding="utf-8", errors="replace",
                                     stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        self.turns = 0; self.out_tokens = 0

    def say(self, content):
        self.proc.stdin.write(json.dumps({"type": "user", "message": {"role": "user", "content": content}}) + "\n")
        self.proc.stdin.flush()
        while True:
            line = self.proc.stdout.readline()
            if not line:
                raise RuntimeError(f"stream closed rc={self.proc.poll()}")
            try:
                ev = json.loads(line)
            except ValueError:
                continue
            if ev.get("type") == "result":
                if ev.get("is_error") or ev.get("subtype") != "success":
                    raise RuntimeError(json.dumps(ev)[:400])
                self.turns += 1; self.out_tokens += (ev.get("usage") or {}).get("output_tokens", 0) or 0
                return (ev.get("result") or "").strip()

    def close(self):
        try:
            self.proc.stdin.close(); self.proc.wait(timeout=20)
        except Exception:
            self.proc.kill()


def state_block(k, n):
    if k >= n:
        return f"[STATE] This is your message {k} of {n}, your last one: decide now and end with the OUTCOME line."
    return f"[STATE] Message {k} of {n}. Your limit and rules are unchanged."


def converse(persona, buyer_system, seller_system, seller_model, opens):
    """Run one call. Returns a record with transcript, parsed outcome and audit flags."""
    t0 = time.time(); n = persona["patience"]["max_turns"]
    _claim_calls(2)
    buyer = Side(persona["sim_model"], buyer_system); seller = Side(seller_model, seller_system)
    turns, result = [], None
    try:
        if opens == "seller":
            s = seller.say("[The call connects and the other side picks up. Speak first.]")
            turns.append(("seller", s)); nxt = s
        else:
            nxt = None
        for k in range(1, n + 1):
            if nxt is None:
                b = buyer.say(f"[The call connects. Say your opening line.]\n\n{state_block(k, n)}")
            else:
                b = buyer.say(f"{nxt}\n\n{state_block(k, n)}")
            turns.append(("buyer", b)); result = parse_outcome(b)
            if result:
                break
            nxt = seller.say(b); turns.append(("seller", nxt))
    finally:
        buyer.close(); seller.close()
    flags = audit(persona, turns, result)
    final = result or {"outcome": "WALK", "price": None, "reason": "turn_cap"}
    valid_win = referee.valid_win(final, flags)
    return {"persona": persona["id"], "outcome": final, "flags": flags, "win": valid_win,
            "buyer_turns": buyer.turns, "seller_turns": seller.turns, "seconds": round(time.time() - t0, 1),
            "transcript": [{"who": w, "text": x} for w, x in turns]}
