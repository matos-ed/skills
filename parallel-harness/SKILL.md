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
1. **Reset** — before each planning cycle, if the conversation carries unrelated history, suggest `/clear` (or a fresh session from the state doc). Trigger: a change of subject above the base size (`modules/sessions.md`, rule 3), **never the clock**.
2. **Plan** — decompose into worker-sized tasks with acceptance criteria; apply the economy rules (`modules/planning.md`). For task files, check with `python <skill>/scripts/harness.py plan` (ready tasks, file conflicts, parallel waves) and `hotspots`; split a hotspot file before parallelizing (`modules/architecture.md`).
3. **Delegate** — subagents: prefer one warm worker through several steps over many cold spawns; pick the model by the job (a cheaper one for search and pattern-following, a stronger one for judgment) — guidance, not a hard rule. Sessions: wake only those whose phase began, one batched message each. Task files: `python <skill>/scripts/harness.py run [--max N]` in the background — each ready, non-overlapping task runs in its own worktree; on `entregue` + green acceptance + scope check + a new test that was red on the base it is committed, rebased, checked again on the rebased commit (the criteria if the base moved, then the project's `gate_cmd`) and fast-forwarded, one commit per task, and marked `integrada`; blocked, failing or returned tasks stop in their worktree.
   Heavy commands (game engine, video, full suites, builds) run through one queue for the whole machine, `scripts/fila.py`: `modules/fila.md`.
4. **Verify & integrate** — check each result against its criteria; verify claims beyond a worker's own scope yourself; re-brief on failure instead of redoing. Executors' blocks are answered in the task file ("Resposta do planejador"), then re-run. Review harness merges in batch (`git log --stat`), then `H aceitar T-NNNN [nota]` or `H devolver T-NNNN "<nota>"`: the harness only integrates, acceptance is yours or the judge's, and dependents wait for it (`modules/tasks.md`). Read the `aviso:` lines `aceitar` prints: an old test changed or deleted, a red test that was only a missing import. With sessions, verify from handoff docs and files, not transcripts.
5. **Report** — output below, including what the cycle cost.

## Ledger and sessions
Every task's progress lives in a ledger: live in `.harness/ledger-vivo.jsonl` of the main checkout (every worktree writes there, outside git), versioned in `cfg["ledger"]` (one line per event, `merge=union`). With `H=python <skill>/scripts/harness.py`:
- `H brief T-NNNN --sessao <nome>` — the start message for a session: objective, what to read, what it may edit, ledger commands, model for the task type (`modelos` in the config).
- `H log T-NNNN pegar|progresso|portao|bloqueio|entregue|aceita|devolvida|nota "<nota>" --sessao <nome>` — a gate note starting with `H1`/`H2`/`H3` means "waiting for the user" until a later event.
- `H checar T-NNNN ...` — lints task files before dispatch (`run` calls it and skips a failing task): paths in "Pode editar"/"Ler antes" that do not exist and are not marked `(novo)` or named in the Objective, criteria that cite a missing test, conditional criteria ("se existir"). Ends with `checar: N problemas`.
- Criteria written as `` `cmd` → espera: `text` `` pass when the output contains the text **and the exit code is 0** (a `res://tests/X.gd` command runs through `test_command`); a command meant to fail says its code, `` → espera: `text` (saída 2) ``. Other tests need `test_pass_regex` and exit code 0. A timeout never passes. Lines without a leading command are listed as manual checks.
- Reports that criteria rewrite go in `relatorios_gerados` (globs): never out of scope, and `integrar` commits them with the task. `integrar` always re-runs the checks; the executor never commits (`modules/tasks.md`, "Threat model"). A test past `test_timeout` is killed with its whole process tree.
- Executor out of quota (`cota_regex`, default "hit your usage limit"): `run` logs `devolvida` with `cota Codex até HH:MM` (from "try again at …", else +3 h), drops the worktree (partial work goes to `resgate/`; if it cannot be saved the worktree stays and the task is blocked), and stops (exit 4) or, with `--esperar-cota`, sleeps until then and resumes; meanwhile tasks with a `classe` run on their next plan when `executores_cmd` has a command for it (`modules/models.md`). `quadro` and `proxima` show the line while it holds.
- `H verificar T-NNNN [--aceitar] [--sem-prepare] [--dry-run]` — runs `prepare`, the criteria (tests and `espera:` checks) and the scope check (files changed since the base branch against "Pode editar" + `shared_append`), restoring `restore_generated` files (an edited one is copied to `.harness/runs/sobras/` first); logs `verificado`; `--dry-run` only runs the criteria. `--aceitar` also demands what `run` does (a runnable criterion, a test that was red before the change or `vermelho: n/a — <motivo>`, `gate_cmd`), then marks the task file `aceita` and logs it; the session still commits. `aceitar` of a delivered task no command verified needs `--sem-verificacao "<motivo>"`.
- `H fechar T-NNNN [--custo "turnos=N contexto=K creditos=C"]` — copies the task's live events into the versioned ledger, to commit with the task.
- `H quadro [--html]` — open tasks by state (waiting for you, running with owner, blocked, delivered, queued, held by deps), orphan changed files, last events; `quadro_auto` regenerates the HTML board in `quadro_dir` on every logged event.
- `H decisoes [--json]` — everything waiting for the user, to batch into one decision page. `H proxima` — the next action for each open task (tasks listed in `piloto.ignorar` are marked as outside the pilot). `H retro` — tasks, accepted, integrated, returned, failed checks, turns, context and credits by task type and by model + effort. `H custo` — tokens and US$ per task from a separate cost ledger: by class (feature vs fix), brain node and model, with what rework cost; `H custo ab` compares A/B arms (`modules/custo.md`).
The effective state of a task is its file `status` plus its last ledger event (`run`, `plan` and the hooks all read it that way); an owner older than `piloto.dono_ttl_horas` (default 3 h) is dropped. A `bloqueio` holds the task whatever its file says: after answering, set `status: pronta` and run `H log T-NNNN devolvida "<nota>"` (the failure message prints the command).

## Models and effort
`modules/models.md`: a task's `classe` picks model and effort from versioned data (`data/models.json`, `data/routing.json`), with a second plan on another executor when the first is unavailable. `H modelos` shows the table, `H modelos verificar` flags stale data.

## Project setup (once)
`modules/setup.md`: `.harness/config.json`, module map with owners and public interfaces, a task template the dispatcher can parse, executor instructions, session protocol (`modules/protocol.md`), and the Claude Code hooks in `hooks/` (state at session start, task-file lint, guard on files of running tasks, reminder of unreviewed tasks).

## Safety rules
- The dispatcher never force-pushes, pushes only when `auto_push` is true, never merges a task whose diff leaves its "Pode editar" set, and keeps failed worktrees for inspection: a failed criterion or gate blocks the task, and a worktree or branch dropped later (redispatch, quota) first has its uncommitted, new and committed work saved on a branch `resgate/<id>-<date-time>`, named in the output and the ledger.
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
