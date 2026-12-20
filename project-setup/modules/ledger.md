# Ledger

The ledger tracks phases of the roadmap: the roadmap says what a phase delivers, the ledger says where it stands and the proof. "Code ready" and "phase done" differ: a phase finishes only when acceptance criteria have evidence.

## Files

`STATUS.md` (board, read first), `phase-NN-slug.md` (one phase), `TEMPLATE.md`, `README.md` (rules). Templates in `templates/ledger-*.md`.

## Phase file

Title, then `Base: <sha>` (HEAD when the phase opens; `gate --phase` reads it for `--since` and affected tests), state line, acceptance table (criterion, status, evidence entry id), external prerequisites, code pending, then `## Registro` (Log) with entries `### FNN-NNN · YYYY-MM-DD · type`. The gate resolves `Fxx` to `phase-NN-*.md`.

## States

`not started` -> `in progress` -> `code ready` (typecheck/lint/tests pass, acceptance pending) -> `in acceptance` -> `done`; `blocked` (external, with who resolves) from any. State changes only with a log entry that justifies it, and the STATUS row changes in the same commit.

## Entry types

`plan`, `code` (one step/commit, with hash), `test` (gate or eval run; the gate prints the entry localized: en `test`/Summary/Evidence, pt-BR `teste`/Resumo/Evidência), `acceptance` (one per criterion), `blocker`, `unblock`, `decision`, `correction` (cites the wrong entry id), `audit`.

## Rules

1. Append-only log. Never edit or delete old entries; add a `correction`. The top of the phase file (state, criteria, pending) may be updated.
2. Every entry has verifiable evidence: commit hash, PR, command with summarized result, gate report. "It worked" is not evidence.
3. A criterion becomes done only citing the entry id with evidence.
4. Absolute dates (`YYYY-MM-DD`). No secrets in the ledger.
5. Close a phase with: the pasted gate entry, `acceptance` entries, a final entry listing brain nodes changed (`brain.mjs touched --since <Base>`) and the judge verdict.

## Handoff

On close, write a short handoff (changes, nodes touched, gate/judge result) and start the next phase from clean context. Task-level ledgers from `parallel-harness` can be summarized into `code` entries; they are not a substitute for the phase ledger.
