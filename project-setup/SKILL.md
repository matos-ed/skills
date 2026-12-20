---
name: project-setup
description: Set up a project's base for AI-assisted development - a "brain" of business rules (nodes, edges, code anchors, generated INDEX), a per-phase ledger with evidence, a phase gate (tests, integration, evals), and token budgets, checked by dependency-free Node scripts. Use for "setup base do projeto", "brain de regras de negócio", "portão de fase", "phase gate", "orçamento de tokens", or to extract rules from an existing spec/code into a graph.
allowed-tools: Read, Grep, Glob, Edit, Write, Bash, Agent
argument-hint: "[new | bootstrap | phase <Fxx> | update]"
---

# Project Setup

Gives a project three things that keep agents accurate and cheap: a **brain** (business rules as a graph the agent loads by id, not the whole spec), a **ledger** (phase state with verifiable evidence) and a **gate** (one command at the end of each phase, summary output, then an independent judge). Scripts are plain Node, no dependencies.

Generalized from a TypeScript reference implementation that stays its project's own; **this skill is the source of truth for new projects**.

Exact CLI, flags and config schema: `modules/contract.md`. Read it before touching config or scripts.

## Layout this skill produces

```
docs/brain/{README.md, brain.config.json, nodes/*.md, INDEX.md*, graph.json*, tokens.json*}   (* generated)
docs/ledger/{README.md, TEMPLATE.md, STATUS.md, phase-NN-slug.md}
docs/TESTING.md
tools/project-setup/{brain,gate,tokens}.mjs + lib/      (copied from this skill's scripts/)
AGENTS.md / CLAUDE.md  (snippet: templates/agents-snippet.md)
.github/workflows/ci.yml, .prettierignore additions
```

## Workflow

1. **Detect the stack** - package manager, monorepo tool, test runner, language, services (Postgres, Redis...), existing spec/roadmap, existing `AGENTS.md`/`CLAUDE.md`. Ask the user only what cannot be read: module names, prefix per node, language of the docs. Done when: you can name the typecheck/lint/test/build commands and the services.
2. **Install scripts** - copy this skill's `scripts/` to `<project>/tools/project-setup/` (include `lib/`, skip `test/`). Add targets, e.g. `brain:build`, `brain:check`, `tokens`, `gate` in `package.json`, or the same in a `Makefile`/`justfile` for non-JS projects. Add the generated files to the formatter ignore (`templates/prettierignore-snippet`). Done when: `brain.mjs version` prints `project-setup 0.1.0`.
3. **Write the config** - copy `templates/brain.config.json` to `docs/brain/brain.config.json`, deep-merge the matching `templates/presets/*.json` (presets are partials: objects merge, arrays replace) (`node-pnpm-turbo`, `python`; for another stack write the steps by hand), then set `modules`, `domainPaths`, `services`, `language`. Leave `format` null: put generated files in the formatter ignore instead (see `modules/testing.md`). For pt-BR set `language: "pt-BR"` and the Portuguese `sections`/`waiver` (see the key list in `contract.md`). Done when: `node tools/project-setup/brain.mjs check` parses the config.
4. **Copy the docs templates** - `brain-README.md` -> `docs/brain/README.md`, `ledger-README.md` -> `docs/ledger/README.md`, `ledger-STATUS.md` -> `docs/ledger/STATUS.md`, `ledger-TEMPLATE.md` -> `docs/ledger/TEMPLATE.md`, `TESTING.md` -> `docs/TESTING.md`, `ci-github.yml` -> `.github/workflows/ci.yml`, and append `agents-snippet.md` to `AGENTS.md` (make `CLAUDE.md` a thin bridge that imports it). Done when: placeholders (`<...>`) are filled.
5. **Bootstrap the brain** - empty project: write nodes as features land. Existing spec/code: follow `modules/bootstrap.md` (parallel extraction, one subagent per module, link edges, judge verifies). Then `brain.mjs build` and `brain.mjs check`. Done when: check exits 0 and INDEX is committed.
6. **Run phases** (repeat), see below.
7. **Measure** - `tokens.mjs` for static budgets; an agent probe only when the savings claim matters (`modules/tokens.md`).

## Per phase

1. **Open** - copy `docs/ledger/TEMPLATE.md` to `phase-NN-slug.md`, write `Base: $(git rev-parse HEAD)`, criteria, state `in progress`; add the STATUS row. Phase size: use `product-developer` (a phase is a deliverable slice with checkable criteria, not a day of tasks). Big decisions: ADR via `domain-modeling`, glossary there too.
2. **Work with T0/T1 only** - nothing, or the touched file's test, per mini-task; `brain.mjs check` plus affected typecheck/lint at commit. Rule changes update the node in the **same commit** or the commit says `Brain: n/a`. Task-level ledgers (`parallel-harness`) may feed the phase ledger; the harness is not used to do the setup itself. Interactive `.env` collection: `wizard`.
3. **Gate (T2)** - `node tools/project-setup/gate.mjs --phase F03` (add `--evals` for LLM features). The console shows only the summary; full logs are in `.gate/logs/`. Fix and rerun; reruns are cheap (affected tests, cache on except integration).
4. **Judge** - invoke `julgador` with: the original request, the acceptance criteria from the phase file, the gate summary (`.gate/report.json`), and `brain.mjs touched --since <Base>` plus `brain.mjs impact <id>` for each touched node. Set `CODEX_JUDGE_MODEL` explicitly (do not rely on the default; if that model is unavailable, record it, do not swap silently). Rule changes without node updates are a rejection reason.
5. **Ledger** - paste the entry the gate prints (type localized: `teste` in pt-BR, `test` in en), then `acceptance` entries per criterion with evidence, then a closing entry listing the brain nodes changed and the judge verdict. Update the STATUS row in the same commit. A phase is `done` only with gate evidence in the ledger.
6. **Handoff** - short summary (what changed, nodes touched, gate and judge result); start the next phase from clean context.

## Update the scripts in a project

Compare `// project-setup vX.Y.Z` in `tools/project-setup/*.mjs` with the skill's. To update: recopy `scripts/` over `tools/project-setup/`, run `brain.mjs version` (scripts print their version), `brain.mjs build --dry-run`, then `brain.mjs check` and `gate.mjs` once. Never edit the copied scripts in place; fix them in the skill and recopy.

## Modules (read on demand)

| Module | Read when |
|---|---|
| `modules/contract.md` | Any config/CLI question. Owned by the skill maintainer. |
| `modules/brain.md` | Writing or reviewing nodes, update protocol, check errors |
| `modules/ledger.md` | Opening, logging or closing a phase |
| `modules/testing.md` | Designing the gate, T0-T3, affected tests, evals, services |
| `modules/tokens.md` | Budgets, static scenarios, agent probes |
| `modules/bootstrap.md` | Extracting a brain from an existing spec/code |

Templates are in `templates/`; `example-node.md` is a tiny invented "orders" node showing the format.

## Rules

- Generated files (INDEX, graph.json, tokens.json) are never hand-edited; change the source and rebuild.
- The gate runs at phase end, not per mini-task. Never paste full test output into the context; read the summary and the failed step's tail.
- Without the `Base:` line, affected steps run full; say so rather than guessing a base.
- Node is a prerequisite for the scripts even when the project is not JS (Node >= 18).
- Anchors by substring are a portability compromise; say so to the user, and offer `anchorMode: "word"`.
