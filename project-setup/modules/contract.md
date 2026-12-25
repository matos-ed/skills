# Contract — scripts and config

Owned by the coordinator. Workers implement against this file and do not change it; propose changes in the report instead.

The node format, the `--staged` check and the hooks follow the brain of the oraculo-astral project (TypeScript devtools, the reference); `where`, rule ↔ test coverage, the per-node waiver trailer, `anchorMode: "declared"` and `tokens --exact` come from the Oizim project. This file is the complete specification of the dependency-free engine.

## Runtime

- Node ≥ 18, ES modules, **no dependencies** (only `node:*` built-ins; `--exact` uses the native `fetch`). Tests use `node:test` + `node:assert`; run from `scripts/` with `node --test "test/*.test.mjs"`.
- Files: `scripts/{brain,gate,tokens,install-hooks,install-skill,recall}.mjs`, shared code in `scripts/lib/*.mjs`, shell in `scripts/hooks/{commit-msg,recall.sh,find-node.sh,find-node.cmd}` and `scripts/bin/{brain,brain.cmd}`, tests in `scripts/test/`.
- Every script starts with `// project-setup v0.4.1` (`# ...` in sh, `rem` in cmd); the command-line ones support `version` (prints `project-setup 0.4.1`).
- Paths are always normalized to `/` internally and in output. Messages are in English, each error and warning with a code.
- Repo root = nearest ancestor containing `docs/brain/brain.config.json`, else `--root <dir>`. All CLIs accept `--config <file>` (with no `--root`, the current directory is the root).
- Presets are merged by the setup step (the agent writes the final config); the scripts read only `brain.config.json`.
- Exit codes of every CLI: **0** ok; **1** the command ran and found problems (check errors, a failed gate step, a budget over, a manual step left by an installer); **2** usage or config error (bad flag, invalid `brain.config.json`, a config path outside the repo); **3** unexpected failure (`error: unexpected failure: <message>` plus the stack on stderr: a bug or a broken environment, never a finding about the project). Code 1 is the only one a hook may block on.

## Config — `docs/brain/brain.config.json`

```json
{
  "version": 1,
  "language": "pt-BR",
  "project": "Shop",
  "paths": { "brain": "docs/brain", "nodes": "docs/brain/nodes", "ledger": "docs/ledger" },
  "modules": { "scheduling": "Agenda", "ordering": "Pedidos" },
  "prefixPattern": "^[A-Z]{3}$",
  "sections": {
    "rules": "Regras", "integrations": "Integrações",
    "divergences": "Divergências e questões em aberto", "history": "Histórico"
  },
  "waiver": "Brain: n/a",
  "anchorMode": "substring",
  "commands": { "build": "pnpm brain:build", "check": "pnpm brain:check", "where": "pnpm brain:where", "stale": "pnpm brain:stale", "impact": "pnpm brain:impact", "gate": "pnpm gate", "tokens": "pnpm tokens" },
  "index": { "mermaid": "overview" },
  "tests": { "patterns": ["**/*.test.ts", "**/*.test.tsx"] },
  "impact": { "hubs": ["platform-auth"] },
  "budgets": { "charsPerToken": 2.1, "node": 2105, "index": 3240, "typical": 19430, "divergences": 5, "files": { "CLAUDE.md": 4050, "docs/ledger/STATUS.md": 2430 } },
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

Keys added in v0.2:

| Key | Meaning | Default when missing |
|---|---|---|
| `project` | Name used in the session text and the brain skill | folder name of the repo |
| `commands.{build,check,where,stale,impact,gate,tokens,installHooks}` | How this project calls each script. Printed in the INDEX comment, error hints, session text and brain skill. Unknown key = config error | `node tools/project-setup/brain.mjs <cmd>` (`gate.mjs`, `tokens.mjs`, `install-hooks.mjs`) |
| `index.mermaid` | `inline` (diagram inside INDEX.md), `overview` (diagram in generated `GRAPH.md`, INDEX links it), `none` | `overview` |
| `index.subgraphPrefix` | Prefix of the mermaid subgraph id of a module | `mod_` |
| `anchorMode` | `substring`, `word` (word boundaries), `declared` (the file must declare the symbol: `function`/`class`/`interface`/`type`/`enum`/`const`/`let`/`var`/`def`/`fn`/`func`/`struct`/`trait` name, a member or assignment `name(`, `name:`, `name =`, an `export { name }` list or an SQL `constraint name`; `a.b` needs both identifiers) | `substring` |
| `tests.patterns` | Globs (`**`, `*`, `?`, `{a,b}`) of test files scanned for `[PFX-NNN]` citations. Empty = coverage off | `[]` |
| `tests.ignore` | Extra path prefixes to skip (always skipped: `.git`, `.gate`, `node_modules`, `dist`, `.next`, `.turbo`, `coverage`, `.venv`, `venv`, `__pycache__`, `.tox`) | `[]` |
| `impact.hubs` | Node ids left out of `impact` (and not walked through) unless `--include-hubs` | `[]` |
| `budgets.typical` | Token ceiling of the `typical` scenario | none (unchecked) |
| `budgets.divergences` | Items under Divergences per node before the `DIVERGENCES_OVER_BUDGET` warning | `5` |
| `skillCopies` | Folders that receive the brain skill copy | `.claude/skills/brain`, `.agents/skills/brain` |

`paths.*` and `skillCopies` must be paths inside the repo, relative to its root (absolute or `..` = config error, exit 2). Other defaults: `prefixPattern: "^[A-Z]{3}$"`, `language: "en"` with English section names (`Rules`, `Integrations`, `Divergences and open questions`, `History`; Portuguese names when `language` starts with `pt`), `waiver: "Brain: n/a"`, budgets `charsPerToken 2.1 / node 2105 / index 3238` (the last two are 4420 and 6800 characters in the ratio in use), empty lists elsewhere. `@largestNodes:N` and `@largestPhase` are token-scenario macros. `@brain-check` and `@tokens` are built-in steps (run in-process). `{base}` and `{report}` are substituted by the gate.

## Node format

Frontmatter (YAML subset, see below), strict keys: `id` (`^[a-z][a-z0-9-]*$`, equals file name), `title`, `module` (key of `modules`), `prefix` (matches `prefixPattern`, unique), `depends_on[]`, `emits[]`, `code[]`, `tests[]`, `spec[]`, and optional `verified` (7 to 40 hex digits: the commit at which every rule was last confirmed against the code).
Sections `## <rules>`, `## <integrations>`, `## <history>` required; `## <divergences>` optional (its top-level `- ` items are counted).
Rule line (paths in code/tests/anchors are normalized: `/`, no leading `./`, no trailing `/`): `- **PFX-NNN** text → \`path#symbol\`` (one or more backtick anchors after the last `→`). Removed rule: `- ~~PFX-NNN~~ (removida em YYYY-MM-DD: motivo)` (any word before the date; `**~~PFX-NNN~~**` is also accepted). A `- **X**`/`- ~~X~~` line in the rules section whose id is not `PFX-NNN` or whose markers do not close = `RULE_MALFORMED`. Integration lines: `- → target` per depends_on, `- ⇢ target` per emits. History ≤ 5 entries.

**YAML subset**: `key: scalar`, `key: [a, 'b', "c"]`, `key:` followed by `  - item` lines; scalars plain or single/double quoted (`''` escape in single quotes, `\"` and `\\` in double); `#` preceded by whitespace (or at line start) and outside quotes starts a comment; empty list `[]`. Anything else = parse error with line number.

## Waiver grammar

A waiver is a **trailer on its own line** of a commit message, starting at column 0, nothing else on the line:

```
<waiver>                    every node, and domain orphans (bare)
<waiver> (id, other-id)     only those nodes (separated by comma or space)
```

Regex: `^<waiver>[ \t]*(\([^)\n]*\))?[ \t]*$`, multiline, case-sensitive, with `<waiver>` = config `waiver` (whitespace after `:` optional). The same words inside a sentence, indented, quoted (`> `), commented (`# `) or after the scissors line of `commit -v` do **not** count. Scope:

- `--staged`: the trailer of the message covers the commit being made.
- `--since`: a changed file is waived for a node only when it has no uncommitted change and **every** commit of `<ref>..HEAD` that touched it carries a waiver covering that node. An uncommitted change is never waived. A merge commit counts only for the files it changed itself: out of those that differ from every parent (`git log --cc`), the ones whose recorded content is not the automatic re-merge of its two parents (`git merge-tree --write-tree`, git >= 2.38, run against a throwaway object directory: nothing is written to the repo). That is edits made in the merge and conflict resolutions; a waiver in a merged side commit does not cover them. A file git merged automatically from edits on both sides is not the merge's change. With an older git, an octopus merge or a failed re-merge, every file of the combined diff counts (stricter, never looser). Ways out when a merge is flagged: the trailer on the merge commit itself, or rebase instead of merging. Renames are not followed: a moved file counts at its old and at its new path.
- Domain orphans need the bare form. An id that is not a node: `WAIVER_UNKNOWN_NODE` (error in `--staged`, warning in `--since`), and it covers nothing.

## `brain.mjs`

```
brain.mjs build   [--out-dir <dir>] [--dry-run] [--json]
brain.mjs check   [--since <ref>] [--phase] [--json] [--quiet]
brain.mjs check   --staged [--message-file <file> | --message <text>] [--amend] [--json] [--quiet]
brain.mjs where   <path>... [--json]
brain.mjs stale   [<id>...] [--json]
brain.mjs impact  <id> [--depth 1] [--budget 4857] [--exclude <id,id>]... [--include-hubs] [--json]
brain.mjs touched --since <ref> [--json]
brain.mjs version
```

- **build**: writes `INDEX.md`, `graph.json` and, in `overview` mode, `GRAPH.md` into `paths.brain` (or `--out-dir`); in the other modes a leftover generated `GRAPH.md` is removed. `--dry-run` writes nothing. INDEX shape: title, do-not-edit comment naming `commands.build`, "N nodes, M active rules" line in the config language, (inline: legend line; overview: link to GRAPH.md), table id|title|module|active rules|deps ordered by module then id, (inline: mermaid `graph LR`, one subgraph `<subgraphPrefix><module>` per module, `-->` depends_on, `-.->` emits). graph.json = `{nodes:[{id,title,module,prefix,file,rules[],removedRules[]}], edges:[{from,to,type}]}`, keys sorted recursively, 2 spaces, trailing `\n`. `--json`: `{ok, dryRun, files:[{path, status: new|changed|unchanged|removed}]}`. If `format` is set, it runs on the written files (only for formatters that leave INDEX.md byte-identical: `check` compares INDEX/GRAPH textually with normalized line endings and graph.json semantically).
- **check** (always): schema/parse, id≠file, missing section, wrong prefix, malformed rule, active rule without anchor, empty `#`, missing path, `#symbol` on a folder, symbol not found (per `anchorMode`), self/unknown edge, frontmatter↔integration mismatch both ways, missing code/tests path, history > 5, node over budget, duplicate prefix/rule id, generated files missing or differing from a build made now, INDEX over budget. Warnings: `CYCLE`, `DIVERGENCES_OVER_BUDGET`, `SKILL_COPY_EDITED`/`SKILL_COPY_VERSION` (a brain skill copy whose files differ from its `MANIFEST.json`, whose `MANIFEST.json` is not valid JSON or has another shape, or whose stamp is older than the scripts), `TOKENS_STALE` (the committed `tokens.json` no longer matches the files; CLI only, not with `--staged`). Notice: rule ↔ test coverage when `tests.patterns` is set. Codes with cause and fix: `templates/brain-skill/modules/errors.md`.
- **check --since `<ref>`**: coupling. Changed = `git diff --name-only <ref>` + uncommitted and untracked files. A node is stale (`COUPLING_STALE`) when a changed file equals or is inside its `code`, `tests` or active anchor paths and the node was not **really updated**: the non-blank lines of its Rules or History section differ from the node at `<ref>` (a new node counts; frontmatter-only or cosmetic edits do not). Waivers per the grammar above. Domain orphans (changed files under `domainPaths` matching no node, `DOMAIN_ORPHAN`): warning, or **error with `--phase`**. Empty/all-zeros ref → notice and skip; unresolvable ref → `REF_INVALID`.
- **check --staged**: the same checks on **what the commit records**: nodes, generated files and `brain.config.json` are read from the git index (a config that is not in the index falls back to the worktree file with a notice that is printed even with `--quiet`; `--config <file>` reads that file; anchors, `code` and `tests` paths are still resolved in the worktree), coupling compares the index with `HEAD` (`--amend`: with `HEAD~1`, i.e. the whole amended commit), the waiver comes from `--message-file`/`--message`. Brain files changed in the worktree but not staged get a notice and a "stage the brain files" hint. No `HEAD` (first commit): coupling skipped. Domain orphans are a warning. Skill-copy and coverage checks do not run. `--quiet` prints only errors and warnings.
- **where**: for each path (relative to the root, or to `INIT_CWD`/cwd), the nodes that cover it, most specific first: `via.code`, `via.tests`, `via.rules[] = {id, tests[]}` (rules anchored in that path, each with the test files that cite `[id]`). `--json`: `{ok, paths:[{path, nodes:[{node, file, title, via}]}]}`. A path no node covers is reported, exit 0.
- **stale**: per node, did its mapped code (`code`, `tests`, anchor paths) change since the baseline? Baseline = `verified` when set, else the last commit that touched the node file. A `verified` sha that is not in the repo (squash, shallow clone) = stale, with the reason. Uncommitted and untracked files count. Always exits 0 (a hint, not a gate). `--json`: `{ok, stale:[ids], nodes:[{node, file, baseline, baselineKind: verified|last-commit|none, stale, files, reason}]}`.
- **impact** (`--budget` defaults to 10200 characters in the ratio in use: 4857 at 2.1, 3000 at 3.4): the target node first and whole (active rules, then its Divergences in full: every item with its continuation lines, i.e. indented lines and lines that follow with no blank line), then neighbours up to `--depth` in this order: `depends_on`, `emits`, dependents, emitters (ties by id; nearer depth first). A neighbour prints `id — title (module)`, `· N divergence(s), see <file>` when it has any, and its active rules. Ids in `impact.hubs` and `--exclude` are left out and not walked through (the target is never excluded); `--include-hubs` ignores the config list. Never prints a node partially: what the budget cuts is listed in `omitted:`; the target is always printed. `--json`: `{ok, nodes:[{id, depth, via: self|depends_on|emits|dependent|emitter, divergences, text}], omitted, excluded}`.
- **touched**: changed files → affected node ids (same matching as coupling), plus domain orphans.
- **Output**: human text by default (`x [CODE] file: message` errors, `! [CODE] ...` warnings, `i ...` notices); `--json` prints `{ok, errors:[{node,code,message}], warnings:[...], notices:[...], ruleCoverage?:{total, tested[], untested[]}}`.

## Hooks and installers

```
install-hooks.mjs [--apply] [--targets git,claude,codex] [--recall] [--json]      (run the copy inside the project)
install-skill.mjs [--apply] [--force] [--templates <dir>] [--json]     (run from the skill, with --root <project>)
sh tools/project-setup/bin/brain <command> [args]                      (tools\project-setup\bin\brain.cmd on Windows)
```

- **`hooks/commit-msg`** (sh, LF): skips when `MERGE_HEAD`, `CHERRY_PICK_HEAD`, `REVERT_HEAD`, `rebase-merge` or `rebase-apply` exists in the git dir; finds Node with `find-node.sh` (PATH, `NVM_SYMLINK`, newest version under `NVM_HOME`/`%LOCALAPPDATA%\nvm`, `~/.nvm`, Homebrew, `/usr/local`); runs `brain.mjs check --staged --quiet --message-file "$1"` and repeats its output on stderr. It blocks **only** when the check exits 1 **and** printed its `brain:check failed` summary, i.e. it ran and found problems. Everything else lets the commit through with a warning that says the commit was not checked and that CI still checks it: Node not found or `find-node.sh` missing, exit 2 (usage/config), exit 3 (unexpected failure), or a script that does not load (Node itself exits 1, without the summary).
- **`recall.mjs`** (Claude Code PreToolUse, input on stdin; `hooks/recall.sh` runs it when node is not on PATH): after a `compact_boundary` in the transcript of the editing context, prints `{"hookSpecificOutput":{"hookEventName":"PreToolUse","additionalContext":"..."}}` with the rules that cover the edited file; otherwise prints nothing. Always exit 0, never a `permissionDecision`. Behaviour and limits: `hooks.md`.
- **`install-hooks.mjs`**: dry run by default; `--apply` writes. Default targets: `git`, `claude`, and `codex` when `.codex/` exists. Idempotent; exit 1 when a manual step is left. It:
  - creates `<brain>/session.txt` from the session template when missing (never overwrites it);
  - adds the LF/CRLF lines of `templates/gitattributes-snippet` to `.gitattributes` (the sh and cmd scripts of `<scripts>`, plus `text eol=lf` for the generated `<brain>/INDEX.md`, `GRAPH.md`, `graph.json` and `tokens.json`, with the paths of the config), converts CRLF hook scripts and CRLF generated files to LF (a generated file whose content did not change gets its index entry refreshed, so it does not show as modified) and sets the exec bit of the hook scripts (in the git index too, verified by reading it back);
  - sets `core.hooksPath` to `<scripts>/hooks` **only** when it is unset and `.git/hooks` has no active hook, then reads the value back (a failed write is a manual step, not "installed"). A value already set **in this repo** (local or worktree scope, as `git config --show-scope` reports), or active hooks in `.git/hooks`: nothing is changed and it prints the line to chain, guarded so the existing hook keeps working where the scripts are absent: `if [ -f <scripts>/hooks/commit-msg ]; then sh <scripts>/hooks/commit-msg "$1" || exit 1; fi`. A value from the **global or system** config applies to every repo: nothing is changed, nothing is chained there, and it prints how to set a value for this repo only;
  - merges a `SessionStart` entry (`cat "${CLAUDE_PROJECT_DIR:-.}/<brain>/session.txt"`) into `.claude/settings.json` and, only with `--recall` or when the project already has it, a `PreToolUse` entry (matcher `Edit|Write|MultiEdit|NotebookEdit`, runs `<scripts>/recall.mjs`), keeping every other key and hook; invalid JSON is left alone and reported;
  - writes `.codex/hooks.json` for this clone (`command` with `git rev-parse --show-toplevel`, `commandWindows` with the absolute path) and adds it to `.gitignore`; it is never versioned.
- **`install-skill.mjs`**: renders `templates/brain-skill/**` with `{{project}}`, `{{version}}`, `{{brain}}`, `{{nodes}}`, `{{ledger}}`, `{{index}}`, `{{waiver}}`, `{{domainPaths}}`, `{{cmd.<name>}}`, `{{sec.<name>}}` into every `skillCopies` folder, plus `MANIFEST.json` = `{skill, generator, version, files:{path: sha256 of the LF-normalized text}}`. A copy edited in place is not overwritten without `--force`.
- **`bin/brain`**: finds Node like the hook; `gate`, `tokens`, `install-hooks`, `install-skill` run their script, anything else goes to `brain.mjs`.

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
- **Report**: `.gate/report.json` = `{date, commit, base, command, ok, totalMs, steps:[{name, status, ms, log}], evals:[...], waiver:{used, range, commits:[{commit, global, nodes[]}]}}` (the commits of the range that carry a waiver trailer); then print a ready-to-paste ledger entry: `### Fxx-??? · YYYY-MM-DD · <type>` with summary and evidence lines, localized by `language`: pt-BR → type `teste`, labels `Resumo`/`Evidência`; en → type `test`, labels `Summary`/`Evidence`.

## `tokens.mjs`

```
tokens.mjs [--json] [--out-dir <dir>] [--dry-run] [--check] [--exact [--model <id>]]
```

- Estimates `ceil(chars / charsPerToken)` for: config `budgets.files`, INDEX, every node, every ledger phase file, files in scenarios.
- Scenarios `typical` vs `naive` → `{typical, naive, savingPct}` (macros expanded). `budgets.typical` adds the result `scenario:typical`.
- Writes `paths.brain/tokens.json` (unless `--dry-run` or `--check`) (`{files:{path:{chars,tokens}}, scenarios, budgets:{limits,results,pass}, method}`, sorted keys, 2 spaces). `--check` writes nothing: exit 1 if a budget fails, and a warning on stderr (exit unchanged) when the committed file is out of date. The gate's `@tokens` does the same and repeats the warning in its summary.
- `--exact` (optional, needs `ANTHROPIC_API_KEY`; model from `--model`, `BRAIN_COUNT_MODEL` or the built-in default): adds an `API~` column from the count_tokens endpoint, **printed only**; tokens.json and the budgets keep the estimates. It sends the content of each measured file to the API. Without the key, or on any failure, it prints a notice and shows the estimates.

## Ledger (templates)

Phase file `phase-NN-slug.md` with a `Base: <sha>` line under the title, state line, acceptance-criteria table, `## Registro` with entries `### FNN-NNN · YYYY-MM-DD · tipo`. STATUS.md (table of open phases: state, acceptance N/M, next step, blocker; table of closed phases) and README.md (states, append-only rules, entry types), language from config.
