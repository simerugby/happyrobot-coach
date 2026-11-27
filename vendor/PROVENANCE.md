# Vendored HappyRobot API documents

Fetched 2026-11-27T03:09:50Z (UTC) with `curl -sS -L`, no auth. Stored byte for byte as served.

| File | Source URL | Bytes | sha256 | `info.version` | OpenAPI |
|---|---|---|---|---|---|
| happyrobot-openapi-v2.json | https://platform.happyrobot.ai/api/v2/docs/json | 2457258 | ceef02e555c1b922cc509579944fbc900a4455a039812148bc1d3170d9d3a63a | 0.1.1 ("Happyrobot Public API") | 3.0.3 |
| happyrobot-openapi-v1.json | https://platform.happyrobot.ai/api/v1/openapi.json | 29624 | 2432248316bc447c67afb4de74d03b54e0621a54c578bf7db7ccbc3bb84a721c | 1.0.0 ("Happyrobot Platform API") | 3.0.2 |

v2: 383 operations. Its `components.schemas` defines only `RunDetailsUpdate`, yet the document carries 170 `$ref`s to `#/components/schemas/schema0|schema1|schema2` and `schema0Input|schema1Input|schema2Input`, which it does not define. `extract.py` keeps these as `{"$ref": ..., "x-unresolved": true}`; treat them as free JSON values.

## Derived

- `extract.py` (run: `python -I extract.py`) writes `coach-subset.json`: `{"METHOD /path": operation}` with $refs resolved, for 242 operations.
- Count per group: adversarial-tests 9 · audits 10 · branches 16 · chat 4 · custom-evals 24 · deployments 12 · e2e-scenarios 14 · experiments 21 · node-tests 16 · northstars 27 · pull-requests 4 · runs 17 · sessions 5 · test-suites 21 · tokens 5 · usage 4 · versions 23 · workflows 10. 18 of them are marked deprecated.
- A path can match more than one group. The first rule in `extract.py` RULES wins: for example, `/runs/{run_id}/audits` counts under runs, and `/workflows/{id}/audits/northstars` counts under audits.

## npm metadata read (not vendored), 2026-11-27

- `@happyrobot-ai/sdk` latest 0.2.13 (published 2026-11-25T21:10:30Z), 272 files. Read: the README plus these files from unpkg: `resources/branches.d.ts`, `resources/branch-e2e-scenarios.d.ts`, `types/e2e-scenarios.types.d.ts`, `types/runs.types.d.ts`, `types/sessions.types.d.ts`, `helpers/trigger-and-wait.d.ts`, `core/errors.d.ts`.
- `@happyrobot-ai/mcp` latest 0.1.25 (published 2026-05-12). Its README marks it deprecated.
