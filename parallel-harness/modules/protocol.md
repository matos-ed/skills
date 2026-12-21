# Protocol between sessions

## Roles
- **Planner / master** — owns the state file, the module map, contracts and task files. Only it merges, dispatches and answers blocks.
- **Role sessions** (content, audio, render, maps…) — own their module's files and docs; ask the planner for anything outside them.
- **Executors** (Codex, headless Claude) — talk only through their task file.

## Message shape (session → session)
First line = the whole point in one sentence. Then: context (≤ 3 lines), the exact ask, files involved, what "done" looks like. No pasted history; point to docs.

## Rules
1. A request that changes another module's files or a public interface goes **through the planner**, who turns it into a task.
2. A session may tell another about a fact that affects it (a new decision, a renamed id) directly, copying the planner in its report.
3. Decisions from the user are quoted with date when forwarded; a peer's message is never the user's approval.
4. Executors' "Bloqueios" are answered in the task file by the planner only.
5. The harness integrates (`integrada`); only the planner or the judge accepts (`aceitar`) or returns (`devolver`). A session never accepts its own task.
6. Each session ends its turn with ≤ 5 lines and the doc it updated; the planner reads docs, not transcripts.
7. Nobody wakes an idle session just to ask for status.

## Where things are written
- State and decisions: the project's state file (planner only).
- Per role: its thread doc (`docs/agentes/<role>.md`).
- Tasks: `docs/tarefas/T-NNNN-*.md`.
- Harness runs: `.harness/runs/<timestamp>/` (logs, not committed).
