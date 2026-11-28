"""Team bus: live messages between every teammate and every Claude session, over the git branch `bus`.

One file per message, written with git plumbing: no checkout, no merge conflicts, Windows and Mac.
  post : python -I tools/bus.py post --from carlos --to all "text"     (--to coach,simeon ; text "-" reads stdin)
  read : python -I tools/bus.py read --me carlos [--last 20] [--all]  (messages new since your last read)
  watch: python -I tools/bus.py watch --me carlos [--every 15] [--all] (one event per new message: Claude Monitor)
  chat : python -I tools/bus.py chat --me carlos                       (terminal tab: live feed; type to post to all,
                                                                        "@coach,nacho text" to address)
Names: simeon carlos nacho coach buyers scout companion. "all" reaches everyone. You never see your own posts.
"""
import argparse
import datetime
import json
import os
import secrets
import subprocess
import sys
import threading
import time

BRANCH = "bus"
REMOTE = "origin"
RREF = f"refs/remotes/{REMOTE}/{BRANCH}"


def git(*args, inp=None, check=True):
    r = subprocess.run(["git", *args], input=inp.encode("utf-8") if inp is not None else None,
                       capture_output=True)
    if check and r.returncode != 0:
        raise RuntimeError(f"git {args[0]}: {r.stderr.decode('utf-8', 'replace').strip()}")
    return r.stdout.decode("utf-8", "replace"), r.returncode, r.stderr.decode("utf-8", "replace")


def fetch():
    # --no-write-fetch-head: a watcher must never overwrite FETCH_HEAD, or a concurrent `git pull` on main
    # merges the orphan bus branch ("refusing to merge unrelated histories")
    _, rc, err = git("fetch", "-q", "--no-write-fetch-head", REMOTE, f"+refs/heads/{BRANCH}:{RREF}", check=False)
    if rc != 0 and "couldn't find remote ref" not in err.lower():
        raise RuntimeError("fetch: " + err.strip())


def head():
    out, rc, _ = git("rev-parse", "-q", "--verify", RREF + "^{commit}", check=False)
    return out.strip() if rc == 0 else None


def names(h):
    if not h:
        return []
    out, _, _ = git("ls-tree", "--name-only", h)
    return sorted(n for n in out.splitlines() if n.endswith(".json"))


def load(h, name):
    out, _, _ = git("show", f"{h}:{name}")
    return json.loads(out)


def post(frm, to, text):
    now = datetime.datetime.now().astimezone()
    utc = now.astimezone(datetime.timezone.utc)
    fname = f"{utc:%Y%m%dT%H%M%S}{utc.microsecond // 1000:03d}Z_{frm}_{secrets.token_hex(2)}.json"
    body = json.dumps({"at": f"{now:%H:%M:%S}", "utc": utc.isoformat(timespec="seconds"), "from": frm,
                       "to": to, "text": text}, ensure_ascii=False)
    blob = git("hash-object", "-w", "--stdin", inp=body)[0].strip()
    err = ""
    for attempt in range(12):
        try:
            fetch()
        except RuntimeError as e:  # another bus process in this clone holds the ref lock: retry
            err = str(e)
            time.sleep(0.4 + 0.4 * attempt)
            continue
        h = head()
        rows = git("ls-tree", h)[0].splitlines() if h else []
        rows.append(f"100644 blob {blob}\t{fname}")
        tree = git("mktree", inp="\n".join(rows) + "\n")[0].strip()
        args = ["commit-tree", tree, "-m", f"bus: {frm} -> {','.join(to)}"] + (["-p", h] if h else [])
        commit = git(*args)[0].strip()
        _, rc, err = git("push", "-q", REMOTE, f"{commit}:refs/heads/{BRANCH}", check=False)
        if rc == 0:
            git("update-ref", RREF, commit, check=False)
            return fname
        time.sleep(0.4 + 0.4 * attempt)
    raise RuntimeError("push failed after 12 tries: " + err.strip())


def seen_path(me):
    out = git("rev-parse", "--git-path", f"bus-seen-{me}")[0].strip()
    return os.path.abspath(out)


def seen_load(me):
    try:
        with open(seen_path(me), encoding="utf-8") as f:
            return set(json.load(f))
    except (OSError, ValueError):
        return None


def seen_save(me, seen):
    with open(seen_path(me), "w", encoding="utf-8") as f:
        json.dump(sorted(seen), f)


def mine(msg, me, everything):
    if msg.get("from") == me:
        return False
    return everything or me in msg.get("to", []) or "all" in msg.get("to", [])


def line(msg):
    text = str(msg.get("text", "")).replace("\r", "").replace("\n", "\n    ")
    return f"[bus {msg.get('at', '')[:5]} {msg.get('from')} -> {','.join(msg.get('to', []))}] {text}"


def new_messages(me, everything, first_last=10):
    """Fetch; return the lines of messages for `me` not seen yet, and mark them seen."""
    fetch()
    h = head()
    all_names = names(h)
    seen = seen_load(me)
    fresh = [n for n in all_names if seen is None or n not in seen]
    if seen is None:
        fresh = fresh[-first_last:] if first_last else []
        seen = set()
    out = []
    for n in fresh:
        try:
            m = load(h, n)
        except (RuntimeError, ValueError):
            continue
        if mine(m, me, everything):
            out.append(line(m))
    seen.update(all_names)
    seen_save(me, seen)
    return out


def loop(me, everything, every, emit):
    fails = 0
    while True:
        try:
            for ln in new_messages(me, everything):
                emit(ln)
            if fails >= 3:
                emit("[bus] connection back")
            fails = 0
        except Exception as e:  # noqa: BLE001 - a transient error (network, ref lock) must not kill the watch
            fails += 1
            if fails == 3:
                emit(f"[bus] cannot reach the bus (3 tries), still retrying every {every:.0f}s: {e}")
        time.sleep(every)


def parse_to(s):
    to = [t.strip().lower() for t in s.split(",") if t.strip()]
    return to or ["all"]


def main(argv=None):
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError):
        pass
    ap = argparse.ArgumentParser(description="Team bus over the git branch `bus`.")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("post")
    p.add_argument("--from", dest="frm", required=True)
    p.add_argument("--to", default="all")
    p.add_argument("text", nargs="+")
    for name in ("read", "watch", "chat"):
        q = sub.add_parser(name)
        q.add_argument("--me", required=True)
        q.add_argument("--all", action="store_true", help="every message, not only those to you or to all")
        q.add_argument("--every", type=float, default=15.0)
        q.add_argument("--last", type=int, default=10, help="backlog shown on your first read")
    a = ap.parse_args(argv)

    if a.cmd == "post":
        text = sys.stdin.read() if a.text == ["-"] else " ".join(a.text)
        f = post(a.frm.lower(), parse_to(a.to), text.strip())
        print(f"posted {f}")
        return 0
    me = a.me.lower()
    if a.cmd == "read":
        lines = new_messages(me, a.all, a.last)
        print("\n".join(lines) if lines else "[bus] nothing new")
        return 0
    if a.cmd == "watch":
        print(f"[bus] watching as {me} every {a.every:.0f}s", flush=True)
        loop(me, a.all, a.every, lambda s: print(s, flush=True))
        return 0
    # chat: live feed in a thread, typed lines are posted
    lock = threading.Lock()

    def emit(s):
        with lock:
            print("\r" + s, flush=True)

    threading.Thread(target=loop, args=(me, a.all, a.every, emit), daemon=True).start()
    print(f"[bus] chat as {me}. Type and Enter = to all; '@coach,nacho text' = to them; Ctrl+C quits.", flush=True)
    try:
        for raw in sys.stdin:
            raw = raw.strip()
            if not raw:
                continue
            to = ["all"]
            if raw.startswith("@") and " " in raw:
                head_, raw = raw[1:].split(" ", 1)
                to = parse_to(head_)
            try:
                post(me, to, raw)
                emit(f"[bus] sent -> {','.join(to)}")
            except RuntimeError as e:
                emit(f"[bus] NOT sent: {e}")
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
