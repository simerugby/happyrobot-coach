"""Build fake_hr/spec_ops.json: the operations the fake implements, copied from the vendored
coach-subset.json with descriptions and regex patterns stripped (validation re-checks uuids).

Run from build/prebuilt:  python -I fake_hr/tools/slim_spec.py
"""
import json
import pathlib
import sys

HERE = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE.parent))
from fake_hr.fake import ROUTE_KEYS  # noqa: E402

SRC = HERE.parents[1] / "coach" / "vendor" / "coach-subset.json"


def strip(x, in_props=False):
    """Drop prose keys, but never a property that happens to be named `description`."""
    if isinstance(x, dict):
        return {k: strip(v, k == "properties" and not in_props) for k, v in x.items()
                if in_props or not (k in ("description", "pattern", "summary", "examples") and isinstance(v, str))}
    if isinstance(x, list):
        return [strip(v) for v in x]
    return x


full = json.loads(SRC.read_text(encoding="utf-8"))
missing = [k for k in ROUTE_KEYS if k not in full]
if missing:
    sys.exit(f"not in vendored spec: {missing}")
out = {k: strip(full[k]) for k in ROUTE_KEYS}
(HERE / "spec_ops.json").write_text(json.dumps(out, separators=(",", ":")), encoding="utf-8")
print(f"wrote {len(out)} operations, {(HERE / 'spec_ops.json').stat().st_size} bytes")
