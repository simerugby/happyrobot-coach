"""Print TRAIN transcripts compactly for diagnosis: python -I nimbus/show.py <branch_dir> <test_label>-<n> ... (refuses SELECT/LOCK)."""
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def main(argv):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    d = argv[0]
    names = {x["name"]: x["id"] for x in json.load(open(os.path.join(ROOT, "runs", "nimbus", "tests.json")))}
    pre = json.load(open(os.path.join(ROOT, "nimbus", "prereg.json")))
    train = set(pre["splits"]["TRAIN"])
    for key in argv[1:]:
        label, _, n = key.rpartition("-")
        tid = names[label]
        if tid not in train:
            print(f"## {key}: not TRAIN, not shown")
            continue
        run = json.load(open(os.path.join(d, f"{tid}-{n}.json"), encoding="utf-8"))
        ns = [(x.get("status"), x.get("reason")) for x in run.get("northstars", [])]
        print(f"## {key} ns={ns}")
        for m in run.get("messages", []):
            role = m.get("role")
            if role == "event":
                continue
            if m.get("tool_calls"):
                for c in m["tool_calls"]:
                    if c.get("name") != "get_catalog":
                        print(f"  [call {c.get('name')} {json.dumps(c.get('args'), ensure_ascii=False)}]")
                continue
            if role == "tool":
                c = m.get("content")
                if c != "CATALOG_OMITTED":
                    s = json.dumps(c, ensure_ascii=False)
                    print(f"  [result {s[:200]}]")
                continue
            print(f"  {'P' if role == 'assistant' else 'B'}: {m.get('content')}")


if __name__ == "__main__":
    main(sys.argv[1:])
