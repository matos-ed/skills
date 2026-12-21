# Testing layers and the gate

Cheap checks always, expensive checks once per phase. Output is a summary, so reruns do not flood the context.

| Layer | When | Runs |
|---|---|---|
| T0 | mini-task | nothing, or the touched file's test |
| T1 | commit / end of step | the `commit-msg` hook (`check --staged`), `brain.mjs check`, typecheck/lint, affected tests with cache (optional) |
| T2 | **end of phase** | `gate.mjs --phase Fxx`, mandatory; result pasted into the ledger |
| T3 | phase acceptance | `gate.mjs --phase Fxx --evals` plus manual checks logged as `acceptance` entries |

Pyramid or trophy, either way: static checks always (cheap), integration at the phase end, e2e only at milestones or releases.

## Rule ids in test names

Name the test that proves a rule after the rule: `[ORD-001] rejects an empty order` (`it(...)`, `def test_...` with the id in a docstring or comment, any language: the scan is textual). With `tests.patterns` set in the config (globs of the test files), the brain links both ways:

- `brain.mjs where <file>` lists, per rule anchored in the file, the test files that cite it: the T0 test to run after an edit.
- `brain.mjs check` prints "N of M active rules are cited in tests" as a notice (`--json`: `ruleCoverage.untested`). It is a report, not a gate: decide per project which rules must have a test.

## Gate config (`gate` in `brain.config.json`)

- `steps[]`: `{name, run, affected?, env?, cache?, requires?, optional?}`, run in order, stop at first failure (rest marked skipped). `@brain-check` and `@tokens` are built-in steps.
- **Affected tests**: `affected` replaces `run` when a base exists. Turbo: `turbo run test --affected` with `TURBO_SCM_BASE={base}`; Nx: `nx affected -t test --base={base}`; Vitest: `vitest --changed {base}`; Jest `--changedSince`; pytest `pytest --testmon` (pytest-testmon plugin; if not installed, drop `affected` and the full run is the fallback). Shallow clones make everything "changed": CI needs `fetch-depth: 0`.
- **`fullRunTriggers`**: lockfile, build/tsconfig base, tool config. If any changed since base, affected steps run their full `run`.
- **Integration with `cache: false`**: DB-backed tests must really run (Turbo `--force`; otherwise a cached green hides a broken DB).
- **Services**: `requires: ["postgres"]` makes the gate check the service before the step: TCP connect to host:port from `env` (or `default`), then optional `probe` command, `timeoutSec` is the total deadline, up to `retries` attempts, `intervalSec` (default 1) between attempts. Failure reads "service X not reachable at host:port", not a cryptic test error.
- **Base**: `--since` wins; with `--phase`, `Base:` from the phase file; else none (full).
- `optional` steps (e.g. build) are skipped with `--skip <flag>`.

## Evals (LLM features)

`gate.evals[]`: `{name, paths[], run, minScenarios, maxTokens, maxCostUsd}`. They run when changed files match `paths`, or always with `--evals`. The command must write the JSON report to `{report}` (`.gate/evals/<name>.json`): `{selected, ran, passed, tokens, costUsd}`. The gate fails on a missing/invalid report, `ran < minScenarios` (an empty selection that was required is a failure, not a pass), `tokens > maxTokens`, `costUsd > maxCostUsd`, or unknown cost when a cost ceiling is set. Set ceilings from a first measured run plus margin.

## Formatting generated files

Put `INDEX.md`, `GRAPH.md`, `graph.json`, `tokens.json` in the formatter ignore (`templates/prettierignore-snippet`) and leave `format` null. The snippet also ignores `tools/project-setup/` (a copy, not edited in the project) and the brain skill copies (`.claude/skills/brain/`, `.agents/skills/brain/`: formatting them changes their sha and `check` warns `SKILL_COPY_EDITED`). `format` is only for formatters that leave INDEX.md byte-identical: `check` compares INDEX textually (graph.json is compared semantically).

## Summary output

Per step stdout+stderr go to `.gate/logs/<step>.log`. The console prints `✓|✗|– step time` and the last 40 lines of the failed step only. `--verbose` streams live. `.gate/report.json` records date, commit, base, steps, evals and the waiver range, and the gate prints a ready ledger entry. Add `.gate/` to `.gitignore`.

## Same script in CI

The CI workflow runs the same checks (`templates/ci-github.yml`): `brain.mjs check --since` with `fetch-depth: 0` on every PR and every push to `main`, in a PR on the PR head with the merge-base as the base, on a push with `before`; a base missing from the clone after a force-push is fetched, and only without a usable base it falls back to `HEAD~1` with a warning (then only the last commit is checked). CI is the final net for what the commit hook does not see (`modules/hooks.md`). Contract and integration tests (Pact, Testcontainers) belong in the gate for the contexts touched, not on every commit.
