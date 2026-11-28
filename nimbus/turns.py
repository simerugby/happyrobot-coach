"""Turn-length guardrail (DEPTH S13): TRAIN + own TRAIN (OT) runs only.

python -I nimbus/turns.py <champion_dir> <cand_dir> ...
Per branch: median words per Pablo turn after the greeting, median words in the first offer turn (the first Pablo turn
after a price_quote result), share of Pablo turns over 3 sentences, and buyer turns complaining about length.
A candidate is 'length-risk' when its median words per turn is more than 20% above the champion's (FINDINGS 19).
"""
import json
import os
import re
import statistics
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
COMPLAIN = re.compile(r"too long|long speech|get to the point|shorter|too much (talk|info)|stop talking|monologue|más corto|al grano", re.I)


def readable_ids():
    pre = json.load(open(os.path.join(ROOT, "nimbus", "prereg.json")))
    ids = set(pre["splits"]["TRAIN"])
    own = json.load(open(os.path.join(ROOT, "nimbus", "own_buyers.json"), encoding="utf-8"))
    return ids | {b["id"] for b in own if str(b.get("key", "")).startswith("OT")}


def stats(d, ids):
    words, offers, long_, turns, complain, runs = [], [], 0, 0, 0, 0
    for f in os.listdir(d):
        if not f.endswith(".json") or f.rsplit("-", 1)[0] not in ids:
            continue
        msgs = json.load(open(os.path.join(d, f), encoding="utf-8")).get("messages", [])
        runs += 1
        said = [m for m in msgs if m.get("role") == "assistant" and isinstance(m.get("content"), str) and m["content"].strip()]
        for m in said[1:]:
            t = m["content"]
            words.append(len(t.split()))
            turns += 1
            long_ += len([s for s in re.split(r"(?<=[.!?])\s+", t.strip()) if s]) > 3
        quoted = False
        for m in msgs:
            if m.get("role") == "tool" and "final_monthly_fee" in str(m.get("content")):
                quoted = True
            elif quoted and m.get("role") == "assistant" and isinstance(m.get("content"), str) and m["content"].strip():
                offers.append(len(m["content"].split()))
                break
        complain += sum(1 for m in msgs if m.get("role") == "user" and COMPLAIN.search(str(m.get("content") or "")))
    med = statistics.median(words) if words else float("nan")
    off = statistics.median(offers) if offers else float("nan")
    return runs, med, off, (100 * long_ / turns if turns else float("nan")), complain


def main(argv):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    ids = readable_ids()
    base = None
    print("branch | runs | median words/turn | first offer words | turns > 3 sentences | buyer length complaints | flag")
    for d in argv:
        n, med, off, pct, comp = stats(d, ids)
        if base is None:
            base = med
            flag = "champion"
        else:
            flag = "LENGTH-RISK" if med > 1.2 * base else "ok"
        print(f"{os.path.basename(d)} | {n} | {med:.0f} | {off:.0f} | {pct:.0f}% | {comp} | {flag}")


if __name__ == "__main__":
    main(sys.argv[1:])
