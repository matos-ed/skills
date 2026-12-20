# Contract — scripts and config

Owned by the coordinator. Workers implement against this file and do not change it; propose changes in the report instead.

Generalized from a reference implementation in TypeScript used in a production monorepo; this file is the complete specification.

## Runtime

- Node ≥ 18, ES modules, **no dependencies** (only `node:*` built-ins). Tests use `node:test` + `node:assert`; run from `scripts/` with `node --test "test/*.test.mjs"`.
- Files: `scripts/brain.mjs`, `scripts/gate.mjs`, `scripts/tokens.mjs`, shared code in `scripts/lib/*.mjs`, tests in `scripts/test/*.test.mjs`, fixtures in `scripts/test/fixtures/`.
- Every script starts with `// project-setup v0.1.0` and supports `version` (prints `project-setup 0.1.0`).
- Paths are always normalized to `/` internally and in output.
- Repo root = nearest ancestor containing `docs/brain/brain.config.json`, else `--root <dir>`. All CLIs accept `--config <file>` (with no `--root`, the current directory is the root).
- Presets are merged by the setup step (the agent writes the final config); the scripts read only `brain.config.json`.

## Config — `docs/brain/brain.config.json`

```json
{
  "version": 1,
  "language": "pt-BR",
  "paths": { "brain": "docs/brain", "nodes": "docs/brain/nodes", "ledger": "docs/ledger" },
  "modules": { "scheduling": "Agenda", "ordering": "Pedidos" },
  "prefixPattern": "^[A-Z]{3}$",
  "sections": {
    "rules": "Regras", "integrations": "Integrações",
    "divergences": "Divergências e questões em aberto", "history": "Histórico"
  },
  "waiver": "Brain: n/a",
  "anchorMode": "substring",
  "budgets": { "charsPerToken": 3.4, "node": 1300, "index": 2000, "files": { "CLAUDE.md": 2500, "docs/ledger/STATUS.md": 1500 } },
  "domainPaths": ["packages/core/src"],
  "format": null,
  "tokens": {
    "typical": ["CLAUDE.md", "docs/brain/INDEX.md", "@largestNodes:2", "docs/ledger/STATUS.md", "@largestPhase"],
    "naive": ["CLAUDE.md", "docs/SPEC.md", "docs/ROADMAP.md"]
  },
  "services": [
    { "name": "postgres", "env": "DATABASE_URL", "default": "postgres://localhost:5432/app", "probe": null, "timeoutSec": 30, "retries": 5 }
  ],
  "gate": {
    "fullRunTriggers": ["pnpm-lock.yaml", "turbo.json", "tsconfig.base.json"],
    "steps": [
      { "name": "format", "run": "pnpm prettier --check . --end-of-line auto" },
      { "name": "brain", "run": "@brain-check" },
      { "name": "tokens", "run": "@tokens" },
      { "name": "static", "run": "pnpm turbo run typecheck lint" },
      { "name": "test", "run": "pnpm turbo run test --force", "affected": "pnpm turbo run test --force --affected", "env": { "TURBO_SCM_BASE": "{base}" }, "cache": false, "requires": ["postgres"] },
      { "name": "build", "run": "pnpm turbo run build", "optional": "skip-build" }
    ],
    "evals": [
      { "name": "scheduling", "paths": ["packages/agent/src/scheduling"], "run": "pnpm eval --module scheduling --report {report}", "minScenarios": 1, "maxTokens": 400000, "maxCostUsd": 2 }
    ]
  }
}
```

Presets in `templates/presets/*.json` are **partials**, deep-merged over the base config (objects merged, arrays replaced). `domainPaths: []` is valid (new project).

Defaults when a key is missing: `prefixPattern: "^[A-Z]{3}$"`, `language: "en"` with English section names (`Rules`, `Integrations`, `Divergences and open questions`, `History`), `waiver: "Brain: n/a"`, `anchorMode: "substring"`, budgets `charsPerToken 3.4 / node 1300 / index 2000`, empty lists elsewhere. `@largestNodes:N` and `@largestPhase` are token-scenario macros. `@brain-check` and `@tokens` are built-in steps (run in-process). `{base}` and `{report}` are substituted by the gate.

## Node format

Frontmatter (YAML subset, see below), strict keys: `id` (`^[a-z][a-z0-9-]*$`, equals file name), `title`, `module` (key of `modules`), `prefix` (matches `prefixPattern`, unique), `depends_on[]`, `emits[]`, `code[]`, `tests[]`, `spec[]`.
Sections `## <rules>`, `## <integrations>`, `## <history>` required; `## <divergences>` optional.
Rule line (paths in code/tests/anchors are normalized: `/`, no leading `./`, no trailing `/`; a `- **X**` or `- ~~X~~` line in the rules section that doesn't match `PFX-NNN` is error `RULE_MALFORMED`): `- **PFX-NNN** text → \`path#symbol\`` (one or more backtick anchors after the last `→`). Removed rule: `- ~~PFX-NNN~~ (removida em YYYY-MM-DD: motivo)` (any language word before the date is accepted). Integration lines: `- → target` per depends_on, `- ⇢ target` per emits. History ≤ 5 entries.

**YAML subset**: `key: scalar`, `key: [a, 'b', "c"]`, `key:` followed by `  - item` lines; scalars plain or single/double quoted (`''` escape in single quotes, `\"` and `\\` in double); `#` preceded by whitespace (or at line start) and outside quotes starts a comment; empty list `[]`. Anything else = parse error with line number.

## `brain.mjs`

```
brain.mjs build   [--out-dir <dir>] [--dry-run]
brain.mjs check   [--since <ref>] [--phase] [--json]
brain.mjs impact  <id> [--depth 1] [--budget 3000]
brain.mjs touched --since <ref> [--json]
brain.mjs version
```

- **build**: writes `INDEX.md` and `graph.json` into `paths.brain` (or `--out-dir`). `--dry-run` prints what would change, writes nothing. INDEX shape: (do-not-edit comment, "N nós, M regras ativas" line in config language, table id|title|module|active rules|deps, mermaid `graph LR` with one subgraph per module, `-->` depends_on, `-.->` emits). graph.json = `{nodes:[{id,title,module,prefix,file,rules[],removedRules[]}], edges:[{from,to,type}]}`, keys sorted recursively, 2 spaces, trailing `\n`. If `format` is set, run it on the two files after writing (only for formatters that leave INDEX.md byte-identical: `check` compares INDEX textually and graph.json semantically).
- **check**: errors (schema/parse, id≠file, missing section, wrong prefix, active rule without anchor, empty `#`, missing path, `#symbol` on folder, symbol not found, self/unknown edge, frontmatter↔integration mismatch both ways, missing code/tests path, history > 5, node over budget, duplicate prefix/rule ID, INDEX/graph missing or differing from a fresh in-memory build with normalized line endings, INDEX over budget). Warning: cycle in depends_on. With `--since`: coupling (changed = `git diff --name-only <ref>` + `git status --porcelain -z -uall`; node stale when it did not change but a changed file equals/is inside its code, tests or active anchor paths; waiver searched in `git log <ref>..HEAD`; empty/all-zeros ref → notice and skip; unresolvable ref → error) **plus** domain-orphans: changed files under `domainPaths` matching no node → warning, or **error when `--phase`** unless waived. `anchorMode: "word"` requires word boundaries around the symbol.
- **impact**: node + neighbours up to `--depth` (both directions + emits), printed as compact text: per node `id — title (module)`, its active rules one per line, then `omitted: <ids>` if the budget cut anything. Never prints a node partially.
- **touched**: changed files → affected node ids (same matching as coupling), plus domain orphans.
- **Output**: human text by default; `--json` prints `{ok, errors:[{node,code,message}], warnings:[...], notices:[...]}`. Exit 0 ok, 1 errors, 2 usage error.

## `gate.mjs`

```
gate.mjs [--phase <Fxx>] [--since <ref>] [--evals] [--skip <optional-flag>]... [--verbose] [--json]
```

- **Base**: `--since` wins; else with `--phase`, read `Base: <sha>` from the phase file `paths.ledger/phase-<NN>-*.md` (`Fxx` → `NN`); else no base (affected steps run full).
- **Full run**: if any `fullRunTriggers` file changed since base, steps with `affected` run their full `run`.
- **Services**: before the first step that `requires` a service, check it (TCP connect to the URL host:port from `env` or `default`, then `probe` command if set) within a total deadline of `timeoutSec`, up to `retries` attempts, `intervalSec` (default 1) apart; the failure message reports the attempts made and names only the env var, never the URL. Failure = step fails with a clear message.
- **Steps**: in order, stop at first failure, remaining marked skipped. `optional` steps skipped when `--skip <flag>` given. Built-ins run in-process (`@brain-check` = `check --since base [--phase]`, `@tokens` = tokens budgets).
- **Evals** (`--evals` or any eval whose `paths` matched changed files since base): run with `{report}` = `.gate/evals/<name>.json`. Fail if report missing/invalid (`selected`, `ran`, `passed` integers ≥ 0, `ran ≤ selected`, `passed === ran`; `tokens`/`costUsd` ≥ 0 when present), `ran < minScenarios`, `tokens > maxTokens`, `costUsd > maxCostUsd`, or cost unknown when `maxCostUsd` set. Report shape: `{selected, ran, passed, tokens, costUsd}`.
- **Output** (token economy): each step's stdout+stderr go to `.gate/logs/<step>.log`; the console shows only a summary table `✓|✗|– step  time` and, for the failed step, its last 40 log lines. `--verbose` streams live instead.
- **Report**: `.gate/report.json` = `{date, commit, base, command, ok, totalMs, steps:[{name, status, ms, log}], evals:[...], waiver:{used, range}}`; then print a ready-to-paste ledger entry: `### Fxx-??? · YYYY-MM-DD · <type>` with summary and evidence lines, localized by `language`: pt-BR → type `teste`, labels `Resumo`/`Evidência`; en → type `test`, labels `Summary`/`Evidence`.
- Exit 0 pass, 1 fail, 2 usage.

## `tokens.mjs`

```
tokens.mjs [--json] [--out-dir <dir>] [--dry-run] [--check]
```

- Estimates `ceil(chars / charsPerToken)` for: config `budgets.files`, INDEX, every node, every ledger phase file, files in scenarios.
- Scenarios `typical` vs `naive` → `{typical, naive, savingPct}` (macros expanded).
- Writes `paths.brain/tokens.json` (unless `--dry-run` or `--check`) (`{files:{path:{chars,tokens}}, scenarios, budgets:{limits,results,pass}, method}`, sorted keys, 2 spaces) `--check` only checks budgets: exit 1 if any fails (used by the gate's `@tokens`).
- Exit 0 ok, 1 budget failure, 2 usage.

## Ledger (templates)

Phase file `phase-NN-slug.md` with a `Base: <sha>` line under the title (new), state line, acceptance-criteria table, `## Registro` with entries `### FNN-NNN · YYYY-MM-DD · tipo`. STATUS.md (table of open phases: state, acceptance N/M, next step, blocker; table of closed phases) and README.md (states, append-only rules, entry types), language from config.
