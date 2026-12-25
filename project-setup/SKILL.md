---
name: project-setup
description: Set up, update or migrate a project's base for AI-assisted development - a "brain" of business rules (nodes, edges, code anchors, generated INDEX), a git commit-msg hook and session hooks that keep the brain in step with the code, a stamped copy of the day-to-day `brain` skill, a per-phase ledger with evidence, a phase gate and token budgets, checked by dependency-free Node scripts (also for Python or other non-JS projects). Use for "setup base do projeto", "brain de regras de negócio", "instalar os hooks do brain", "migrar o brain", "atualizar o brain do projeto", "portão de fase", "phase gate", "orçamento de tokens", or to extract rules from an existing spec/code into a graph.
allowed-tools: Read, Grep, Glob, Edit, Write, Bash, Agent
argument-hint: "[new | bootstrap | hooks | migrate | phase <Fxx> | update]"
---

# Project Setup

Gives a project four things that keep agents accurate and cheap: a **brain** (business rules as a graph the agent loads by id, not the whole spec), **hooks** (a commit that leaves the brain behind is blocked), a **ledger** (phase state with verifiable evidence) and a **gate** (one command at the end of each phase, summary output, then an independent judge). Scripts are plain Node (>= 18), no dependencies. Version 0.4.0.

The brain format, the `--staged` check and the hooks follow the brain of the oraculo-astral project (the reference); **this skill is the source of truth for new projects**. A project that already has a brain built another way: `modules/migrate.md`.

Exact CLI, flags and config schema: `modules/contract.md`. Read it before touching config or scripts.

## Layout this skill produces

```
docs/brain/{README.md, brain.config.json, session.txt, nodes/*.md, INDEX.md*, GRAPH.md*, graph.json*, tokens.json*}   (* generated)
docs/ledger/{README.md, TEMPLATE.md, STATUS.md, phase-NN-slug.md}
docs/TESTING.md
tools/project-setup/{brain,gate,tokens,install-hooks,install-skill,recall}.mjs + lib/ hooks/ bin/   (copied from scripts/)
.claude/skills/brain/ and .agents/skills/brain/   (stamped copy of the day-to-day skill + MANIFEST.json)
.claude/settings.json (SessionStart and PreToolUse hooks), .codex/hooks.json (per clone, gitignored), .gitattributes
AGENTS.md / CLAUDE.md  (snippet: templates/agents-snippet.md)
.github/workflows/ci.yml, .prettierignore additions
```

## Workflow

1. **Detect the stack** - package manager, monorepo tool, test runner, language, services, existing spec/roadmap, `AGENTS.md`/`CLAUDE.md`, existing git hooks (`git config core.hooksPath`, husky, lefthook). Ask the user only what cannot be read: module names, prefix per node, language of the docs. Done when: you can name the typecheck/lint/test/build commands and the services.
2. **Install scripts** - copy this skill's `scripts/` to `<project>/tools/project-setup/` (with `lib/`, `hooks/`, `bin/`; skip `test/`). JS project: add targets `brain:build`, `brain:check`, `brain:where`, `brain:stale`, `brain:impact`, `tokens`, `gate` to `package.json`. No `package.json` (Python, Go...): call `sh tools/project-setup/bin/brain <command>` (it finds Node even off PATH; `bin\brain.cmd` on Windows cmd). Append `templates/gitattributes-snippet` to `.gitattributes` (LF for the sh scripts and for the generated brain files; adjust `docs/brain/` if `paths.brain` differs, or let the hooks installer of step 7 add the lines from the config) and `templates/prettierignore-snippet` to the formatter ignore (generated files, `tools/project-setup/` and the brain skill copies). Done when: `brain.mjs version` prints `project-setup 0.4.0`.
3. **Write the config** - copy `templates/brain.config.json` to `docs/brain/brain.config.json`, deep-merge the matching preset in `templates/presets/` (`node-pnpm-turbo`, `python`; presets are partials: objects merge, arrays replace), then set `project`, `modules`, `domainPaths`, `commands` (how this project calls the scripts: they are printed in the INDEX, in error hints, in the session text and in the brain skill), `tests.patterns`, `services`, `language`. Leave `format` null. For pt-BR set `language: "pt-BR"` and the Portuguese `waiver` if wanted (keys in `contract.md`). Done when: `brain.mjs check` parses the config.
4. **Copy the docs templates** - `brain-README.md` -> `docs/brain/README.md`, `ledger-README.md`, `ledger-STATUS.md`, `ledger-TEMPLATE.md` -> `docs/ledger/`, `TESTING.md` -> `docs/TESTING.md`, `ci-github.yml` -> `.github/workflows/ci.yml`, and append `agents-snippet.md` to `AGENTS.md` (make `CLAUDE.md` a thin bridge that imports it). Done when: placeholders (`<...>`) are filled.
5. **Bootstrap the brain** - empty project: write nodes as features land. Existing spec/code: `modules/bootstrap.md`. Then `brain.mjs build` and `brain.mjs check`. Done when: check exits 0 and the generated files are committed.
6. **Install the `brain` skill in the project** - `node <this skill>/scripts/install-skill.mjs --root <project>` (dry run), then `--apply`. It renders `templates/brain-skill/` with the project's commands into `.claude/skills/brain/` and `.agents/skills/brain/`, stamped with the version, plus a `MANIFEST.json` (sha256 per file). Commit the copies. `check` warns when a copy was edited in place or is older than the scripts. Done when: the dry run says "nothing to change".
7. **Install the hooks** - with `tools/project-setup/` already committed, `node tools/project-setup/install-hooks.mjs` shows what would change; show it to the user, then run it with `--apply`. It sets `core.hooksPath` (git `commit-msg` hook), merges a SessionStart hook and a PreToolUse hook on file edits (the rules again after a context compaction) into `.claude/settings.json` and writes `.codex/hooks.json` for this clone. It never overwrites existing hooks or an existing `core.hooksPath`: it prints the line to chain instead (exit 1 = a manual step is left). Every clone runs it once. Commit what it changed (settings, session text, `.gitattributes`, the hook's executable bit). Coverage and threat model: `modules/hooks.md`. Done when: a second run reports no change, and a test commit that changes mapped code without the node is blocked.
8. **Run phases** (repeat), see below.
9. **Measure** - `tokens.mjs` for static budgets; an agent probe only when the savings claim matters (`modules/tokens.md`).

## Per phase

1. **Open** - copy `docs/ledger/TEMPLATE.md` to `phase-NN-slug.md`, write `Base: $(git rev-parse HEAD)`, criteria, state `in progress`; add the STATUS row. Phase size: a deliverable slice with checkable criteria, not a day of tasks (`product-developer`, if installed). Big decisions: ADR and glossary (`domain-modeling`, if installed).
2. **Work with T0/T1 only** - before editing a file, `brain.mjs where <file>`; a node is a hint, the code wins. Per mini-task: nothing, or the touched file's test. A rule change updates the node in the **same commit**; mapped code changed without a rule change carries the trailer `Brain: n/a (<node-id>)` on its own line. The commit hook checks both. Day-to-day steps: the project's `brain` skill. Task-level ledgers (`parallel-harness`, if installed) may feed the phase ledger. Interactive `.env` collection: `wizard`, if installed.
3. **Gate (T2)** - `gate.mjs --phase F03` (add `--evals` for LLM features). The console shows only the summary; full logs are in `.gate/logs/`. Fix and rerun.
4. **Judge** - with the `julgador` skill, if installed (otherwise a fresh subagent that sees only the inputs): the original request, the acceptance criteria from the phase file, the gate summary (`.gate/report.json`), `brain.mjs touched --since <Base>` plus `brain.mjs impact <id>` per touched node, and `brain.mjs stale`. Rule changes without node updates are a rejection reason.
5. **Ledger** - paste the entry the gate prints, then `acceptance` entries per criterion with evidence, then a closing entry listing the brain nodes changed and the judge verdict. At most 3 summary and 3 evidence lines per entry (`modules/ledger.md`). Update the STATUS row in the same commit.
6. **Handoff** - short summary (what changed, nodes touched, gate and judge result); start the next phase from clean context.

## Update the scripts in a project

Compare `// project-setup vX.Y.Z` in `tools/project-setup/*.mjs` with the skill's. To update: recopy `scripts/` over `tools/project-setup/`, then `brain.mjs version`, `brain.mjs build --dry-run`, `brain.mjs check`, `install-skill.mjs --root <project> --apply` (from the skill), `install-hooks.mjs` (dry run) and `gate.mjs` once. From v0.1: `modules/migrate.md` lists what changed. Never edit the copied scripts or the skill copy in place; fix them in the skill and recopy.

## Modules (read on demand)

| Module | Read when |
|---|---|
| `modules/contract.md` | Any config/CLI question. Owned by the skill maintainer. |
| `modules/brain.md` | Node format, what `check` enforces, waiver grammar |
| `modules/hooks.md` | Installing hooks, what they cover and what is left to CI |
| `modules/migrate.md` | A project with an older or different brain (v0.1, TypeScript devtools) |
| `modules/ledger.md` | Opening, logging or closing a phase |
| `modules/testing.md` | Designing the gate, T0-T3, rule ids in test names, evals, services |
| `modules/tokens.md` | Budgets, static scenarios, `--exact`, agent probes |
| `modules/bootstrap.md` | Extracting a brain from an existing spec/code |

Templates are in `templates/`; `example-node.md` is a tiny invented "orders" node showing the format; `brain-skill/` is the skill copied into each project.

## Rules

- Generated files (INDEX, GRAPH, graph.json, tokens.json) are never hand-edited; change the source and rebuild.
- The hook catches whoever forgot the brain; it is not a security control. CI (`check --since`) is the final net.
- The gate runs at phase end, not per mini-task. Never paste full test output into the context; read the summary and the failed step's tail.
- Without the `Base:` line, affected steps run full; say so rather than guessing a base.
- Hooks and settings change only with `--apply`, after the user saw the dry run.
- Anchors by substring are a portability compromise; say so to the user, and offer `anchorMode: "word"` or `"declared"`.
