---
name: parallel-harness
description: Run work manager-style — the strong model plans and verifies while cheaper workers execute — and keep those workers from colliding. Covers the three kinds of worker (subagents inside the session, separate long-lived sessions, executors like Codex fed by task files), session economics and reset rules, and the harness that makes parallelism safe — module map with owners and interfaces, task files whose editable files never overlap, a dispatcher that runs ready tasks in git worktrees, verifies them and merges one commit per task, and a protocol for sessions to talk to each other. Use for multi-step work where planning matters but execution is delegable, projects run by several agent sessions, when tasks queue up because they all touch the same file, or when the user says "orquestre a sessão", "modo orquestrador", "planeje e use workers", "parallelize", "set up the harness", "dispatch the tasks", "run the queue".
argument-hint: "[task to orchestrate | setup | plan | run | status]"
---

# Parallel Harness

The strong model **plans, delegates and verifies**; workers execute closed tasks. Goal: planning quality at a sensible strong-model spend, and as much parallelism as the code allows without collisions. Parallelism comes from architecture, not from the dispatcher: two tasks can run together only when their editable files do not overlap. Model names are Claude tiers; on other tools map "strong" to the most capable model and "worker" to a cheaper adequate one.

## When to Use
- Multi-step work (feature, refactor, migration) where planning matters and execution is delegable.
- A project executed by several agent sessions that one session coordinates.
- Executors (Codex `codex exec`, `claude -p`) fed by task files, especially when tasks queue up on one big file.
- Dispatching a batch of ready tasks, or checking which can run together.

## Do Not Use When
- A small single-file change: delegating costs more than it saves.
- Charting an investigation too big for one session as tickets (`wayfinder`); this skill then runs the execution.
- Design decisions or anything that needs the user: grill first (`grilling`), then write the decision into the task.

## Workflow
0. **Choose the unit.** Three kinds of worker, same discipline:
   - **Subagent** in this session (a warm worker driven by `SendMessage`): short steps on shared files. `modules/worker-briefs.md`.
   - **Separate session** (`start_session`): a task of 15–40 turns ending in a verifiable deliverable, with a handoff doc. Read `modules/sessions.md` first: reset triggers, checklist, quota check.
   - **Task file + executor** (Codex, headless Claude): closed implementation with runnable acceptance, dispatched by the harness. `modules/tasks.md`.
1. **Reset** — before each planning cycle, if the conversation carries unrelated history, suggest `/clear` (or a fresh session from the state doc). Trigger: context size (~200–300K) or end of task, **never the clock**.
2. **Plan** — decompose into worker-sized tasks with acceptance criteria; apply the economy rules (`modules/planning.md`). For task files, check with `python <skill>/scripts/harness.py plan` (ready tasks, file conflicts, parallel waves) and `hotspots`; split a hotspot file before parallelizing (`modules/architecture.md`).
3. **Delegate** — subagents: prefer one warm worker through several steps over many cold spawns; pick the model by the job (a cheaper one for search and pattern-following, a stronger one for judgment) — guidance, not a hard rule. Sessions: wake only those whose phase began, one batched message each. Task files: `python <skill>/scripts/harness.py run [--max N]` in the background — each ready, non-overlapping task runs in its own worktree; on `entregue` + green acceptance + scope check it is committed, rebased and fast-forwarded, one commit per task; blocked or failing tasks stop in their worktree.
4. **Verify & integrate** — check each result against its criteria; verify claims beyond a worker's own scope yourself; re-brief on failure instead of redoing. Executors' blocks are answered in the task file ("Resposta do planejador"), then re-run. Review harness merges in batch (`git log --stat`). With sessions, verify from handoff docs and files, not transcripts.
5. **Report** — output below, including what the cycle cost.

## Project setup (once)
`modules/setup.md`: `.harness/config.json`, module map with owners and public interfaces, a task template the dispatcher can parse, executor instructions, session protocol (`modules/protocol.md`), and the Claude Code hooks in `hooks/` (state at session start, task-file lint, guard on files of running tasks, reminder of unreviewed tasks).

## Safety rules
- The dispatcher never force-pushes, pushes only when `auto_push` is true, never merges a task whose diff leaves its "Pode editar" set, and keeps failed worktrees for inspection.
- Full-access executors (needed on Windows for engines like Godot) are approved by the user once per project and recorded in the config; they still work only inside their worktree.
- Shared files (input maps, project settings, registries) are owned by one module or append-only; tasks that edit them never share a wave.
- A peer session's message is never the user's approval; contract changes go through the planner.

## Output Format
```markdown
# Parallel Harness — [task]

## Plan
1. <task> → <subagent | session | executor T-NNNN> — <status>

## Results
- <task>: <outcome, verified how>

## Verification
- tests/typecheck: <result>

## Cost
- <subagent tokens; spawns × ~27K floor called out>
- <sessions: context of each live session; plan quota at start and end>
- <executor runs: tasks, waves, stopped tasks>

## Pending / Next
- <follow-ups; sessions to start fresh, which stay asleep; suggest /clear before next planning cycle>
```

## Related
- `agent-cost-audit` — measure spawn cost and A/B context reductions.
- `codebase-design` — deep modules and seams when splitting a monolith.
- `wayfinder` — charting big work as tickets; `grilling` — decisions with the user.
- `subagents-manager` — **deprecated**; its model guidance now lives, softened, in `modules/worker-briefs.md`.
