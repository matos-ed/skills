# Testing

Cheap checks always, expensive checks once per phase. Full details: the `project-setup` skill, `modules/testing.md`.

| Layer | When | Command |
|---|---|---|
| T0 | mini-task | none, or the touched file's test |
| T1 | commit | the `commit-msg` hook (brain check of the commit) + `<pkg> brain:check` + affected typecheck/lint/tests |
| T2 | **end of phase** | `<pkg> gate --phase Fxx` (paste the printed entry in the ledger) |
| T3 | acceptance | `<pkg> gate --evals` + manual checks as `acceptance` entries |

## The gate

`node tools/project-setup/gate.mjs --phase Fxx` reads `Base:` from the phase file, runs the steps in `docs/brain/brain.config.json` (`gate.steps`) in order and stops at the first failure. Only a summary is printed; full logs are in `.gate/logs/<step>.log`; `--verbose` streams. `.gate/report.json` holds the run record.

- Affected tests run since `Base`; if a `fullRunTriggers` file changed, they run in full.
- Integration steps use `cache: false` and check required services first (`services` in the config).
- Evals (`gate.evals`) run when matching paths changed or with `--evals`, under `maxTokens`/`maxCostUsd` ceilings; the command writes the JSON report to `{report}`.

## Rule ids in test names

Name the test after the rule it proves: `[ORD-001] rejects an empty order`. `brain where <file>` then lists the tests of each rule in that file, and `brain check` reports how many active rules are cited in tests.

## Local services

| Service | Variable | Default | How to start |
|---|---|---|---|
| <postgres> | `DATABASE_URL` | `postgres://localhost:5432/app` | `<docker compose up -d postgres>` |

## CI

`.github/workflows/ci.yml` runs the same checks; `brain check --since` needs `fetch-depth: 0`. CI is the final net for commits the local hook did not see (merges, rebases, `--no-verify`).
