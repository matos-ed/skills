# Phase ledger

The ledger tracks the phases of the roadmap. The roadmap says **what** each phase delivers; the ledger says **where it stands**, **what is left** and **the proof**. "Code ready" and "phase done" differ: a phase ends only when the acceptance criteria are met, with evidence.

| File | Purpose |
|---|---|
| [STATUS.md](STATUS.md) | Board: state, next step, blocker per phase. Read first. |
| `phase-NN-<name>.md` | One phase: `Base:` sha, criteria, prerequisites, pending, log. |
| [TEMPLATE.md](TEMPLATE.md) | Model to open a new phase. |

## Phase states

| State | When |
|---|---|
| `not started` | No code or plan yet. |
| `in progress` | Plan approved and implementation under way. |
| `code ready` | Delivered with typecheck/lint/tests passing; acceptance not done. |
| `in acceptance` | Acceptance criteria being verified. |
| `blocked` | Stopped by something external; the blocker is written down. |
| `done` | Every criterion has evidence. |

## Rules

1. **Append only.** Never edit or delete old log entries; add a `correction` entry pointing at the old one. The top of the phase file (state, criteria, pending) is the current summary and may be updated.
2. **Every entry has verifiable evidence:** commit hash, PR, command with summarized result, gate report. "It worked" without proof does not count.
3. **State changes only with an entry that justifies it**, and the STATUS row changes in the same commit.
4. **A criterion is done only by citing the entry** with the evidence (e.g. `F03-004`).
5. **Absolute dates** (`YYYY-MM-DD`).
6. **No secrets**: keys, tokens, real phone numbers or customer emails stay out.
7. **A phase is `done` only with gate evidence** (`gate.mjs --phase`) pasted in the log.

## Entry types

`plan`, `code` (one step, with hash), `test` (gate or eval run; the gate prints the entry in the config language: en `test`/Summary/Evidence, pt-BR `teste`/Resumo/Evidência), `acceptance`, `blocker`, `unblock`, `decision`, `correction`, `audit`.

## Entry format

ID = `F<phase 2 digits>-<sequence 3 digits>`, increasing inside the phase file.

```markdown
### F03-004 · 2026-12-21 · test

**Summary:** `pnpm eval --module orders`: 9/10.
**Evidence:** eval report (scenario 07 failed: offered an out-of-hours slot).
**Criteria:** A6
**Next:** adjust the prompt for scenario 07 and rerun.
```

`Criteria` and `Next` are optional. **At most 3 lines of summary and 3 of evidence per entry**: evidence is a pointer (hash, PR, command with its one-line result, gate report), not pasted output. Detail goes to the code, the node History or an ADR.

## Workflow

1. Before a phase: read STATUS and the phase file; copy TEMPLATE, write `Base: <git rev-parse HEAD>`, log a `plan` entry.
2. Each step (one commit): a `code` entry with the hash; update STATUS if state changed.
3. At the end: `node tools/project-setup/gate.mjs --phase Fxx`, paste the entry it prints, then an independent judge (the `julgador` skill, if installed) with the criteria, gate summary and `brain.mjs touched`/`impact`/`stale` output.
4. Acceptance: one `acceptance` entry per criterion with evidence; mark the criterion done citing it.
5. Closing: state `done` in file and STATUS, a final entry listing brain nodes changed and the judge verdict.
6. Blocked by something external: `blocker` entry and state `blocked`; later `unblock` and the previous state back.
