# fake_hr: an in-memory HappyRobot API v2

A stdlib fake of the 42 operations the coach calls (R20). Responses are built from the vendored schemas and validated against them; bad requests get 400.

## Run

```python
import sys; sys.path.insert(0, "build/prebuilt")
from fake_hr import FakeHappyRobot
f = FakeHappyRobot(mode="branches")   # or "versions"; engine="v2"
r = f.request("GET", "/workflows/")   # r.status, r.json, r.headers
f.simulate_call("production")         # one live call
f.inject("rate_limit", times=2, retry_after=3)
```

- Faults: `rate_limit` (429 plus `Retry-After`), `server_error` (500 or 503), `latency`, `publish_refusal`, `conflict` (a forced 409). `chaos(rate, seed)` injects them at random.
- Buyer: deterministic and scripted by default (`buyers.py`), or `conversation=fn(agent, scenario, rng)`.
- HTTP: `cd build/prebuilt && python -I fake_hr/server.py --port 8787` (`-I` drops the cwd from `sys.path`, so `-I -m fake_hr.server` cannot find the package; without `-I`, `python -m fake_hr.server` also works). Base URL `/api/v2`, any `sk_test_` key. Admin: `/__fake__/{faults,traffic,log}`.
- `tools/slim_spec.py` rebuilds `spec_ops.json`.

## Check

`python -I -m unittest discover -s tests -v`: 42 tests covering every route and every fault.

## Where the spec was silent (`CHOICE:` in `fake.py`)

1. `main` is protected: edits on it return 403, so the coach forks (`protect_main`).
2. `expected_node_counters` must include the edited node. A stale counter returns 409; a successful edit adds 1 to that node's counter and to `graph_counter`.
3. A node gets a new `id` on its first edit after a commit.
4. Plate is the source of truth. A `prompt_md`-only edit is parsed into Plate.
5. E2E runs move `waiting`, then `generating`, then terminal, one step per list call. Any failed remark gives `audit_failed`; nothing graded gives `inconclusive`; an exception gives `failed`.
6. `limit` defaults to 20; commit pages hold 20.
7. The E2E transcript lives under `target_run_id`. Adversarial messages accept either run id.
8. The prompt node and its parent are both accepted as the "agent node".
9. A fork copies no scenarios.
10. A split onto an inactive deployment needs `acknowledge_warnings`.
11. Each poll of `deployments/latest` advances the checks one step.
12. Version mode lists one branch with null commits. The other mode's routes return 409.
13. A locked version cannot be edited (409). Publishing locks it. An engine-v2 publish returns 400, with the reason in `message` only.
14. The outcome `{outcome, amount, objections, handled}` sits in the prompt node output and run `data`.
15. Triggered runs complete synchronously.
16. Plate items are untyped in the spec. The fake requires `{type: "paragraph", children[]}` and writes a `{{group.var}}` ref as `{type: "variable", group_id, variable_id}`.
17. An empty commit is allowed. Live traffic picks a deployment by a seeded draw weighted by `traffic_split`.
18. Each version has its own node `id`; `persistent_id` is shared. The PUT node path takes that per-version `id`.
19. Unlocking a live version returns 400 (the spec declares no 409 there).
20. `maxAdversaryMessages` counts the buyer's opening message. The scripted buyer keeps one message for its verdict and sends none once the cap is reached.

## Known limits

- Not implemented: test suites, northstar CRUD, experiments, pull requests, SSE, and 30 of the 32 op types.
- The buyer is a keyword toy, not the hidden set. A typed bank persona (`assets/buyers`, rendered or as JSON) is soft: it raises only its lead objection, so one edit that handles it can win the call (the fake world can KEEP); a free-text persona raises every keyword family it names.
