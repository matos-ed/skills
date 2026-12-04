---
name: parallel-harness
description: Set up and run a planner/executor harness that lets several coding agents work in parallel without colliding — module map with owners and interfaces, task files whose editable files never overlap, a dispatcher that runs ready tasks in separate git worktrees, verifies their acceptance commands and merges one commit per task, and a protocol for sessions to talk to each other. Use when a project is driven by a strong planner plus cheaper executors (Codex, Claude sessions), when tasks queue up because they all touch the same file, or when the user asks to "parallelize", "set up the harness", "dispatch the tasks", "run the queue".
argument-hint: "[setup | plan | run | status | split <file>]"
---

# Parallel Harness

A strong model **plans and verifies**; executors **implement** closed tasks. Parallelism comes from architecture, not from the dispatcher: two tasks can run together only when their editable files do not overlap, so the harness keeps modules small, owned and connected by explicit interfaces. Works with any executor CLI (Codex `codex exec`, Claude `claude -p`, others) and any test runner.

## When to Use
- Setting up a project for planner → executor work, or adopting an existing `docs/tarefas`-style flow.
- Tasks run one by one because they all edit the same big file.
- Dispatching a batch of ready tasks, or checking which can run together.
- Several agent sessions need a written rule for asking each other for things.

## Do Not Use When
- One small change: do it directly.
- Design decisions or anything that needs the user: that stays with the planner (grill first, then write the decision into the task).

## Workflow
1. **Setup (once per project)** — read `modules/setup.md`. Creates `.harness/config.json`, the module map (`docs/arquitetura/modulos.md` or the project's equivalent), the task template and the session protocol. Copy `scripts/harness.py` path into the config notes; never vendor secrets.
2. **Architecture pass** — read `modules/architecture.md`. Find files that every task touches (`python harness.py hotspots`); split each into a thin coordinator + components **before** parallelizing, as one refactor task with "no behavior change, no test edited" as the acceptance bar.
3. **Plan tasks** — read `modules/tasks.md`. One task = one module's files, ≤ 5 files, runnable acceptance commands, `depende_de` filled. A task that crosses modules is split, or becomes a contract task the planner decides.
4. **Check the plan** — `python <skill>/scripts/harness.py plan` shows ready tasks, file conflicts and the parallel waves. Fix overlaps by splitting tasks or moving a shared interface change into its own task first.
5. **Run** — `python <skill>/scripts/harness.py run [--max N]` (in the background). Each ready, non-overlapping task runs in its own worktree; on `entregue` + all acceptance commands green it is committed on its branch, rebased and fast-forwarded into the base branch, one commit per task. A blocked or failing task stops in its worktree and is reported; the planner answers in the task file ("Resposta do planejador") and re-runs. Review merged diffs in batch afterwards (`git log --stat`).
6. **Talk between sessions** — read `modules/protocol.md`: who may ask whom, the message shape, contract changes always through the planner, executors talk only through their task file.

## Rules that keep it safe
- The dispatcher never pushes unless `auto_push` is true in the config, never force-pushes, never touches files outside the task's worktree, and never merges a task whose scope check fails (`git diff --name-only` ⊄ "Pode editar").
- Executors with full access (needed on Windows to run engines like Godot) still only edit inside their worktree; the user approves that mode once per project and it is recorded in the config.
- Shared files that every task needs (input map, project settings, registries) are **append-only sections** or owned by one module; two tasks editing them run in sequence.
- Never edit the user's permission settings from here.

## Related
- `session-orchestrator` — session economics and reset rules; this skill is the file/task layer under it.
- `codebase-design` — vocabulary for deep modules and seams when splitting a monolith.
- `grilling` — decisions with the user before tasks are written.
