# Worker Briefs

How to spawn and instruct workers. Apply during **step 3 (Delegate)** of the workflow (subagents and session briefs).

---

## Model Selection

Pass `model` **and** `effort` explicitly (omitting `model` may default to the expensive one). When the work has a task class, take both from the class: `harness.py modelos` or `harness.py brief T-NNNN` resolves them from `data/routing.json` and `data/models.json`, including the second plan when the first executor is unavailable (`modules/models.md`). On an Agent call `model` is the family alias (`sonnet`, `opus`, `haiku`, `fable`) and `effort` one of the levels that executor accepts. With no class, pick by the job, not by a rule:

| Work | Usual choice |
| --- | --- |
| Search, read, grep, run tests, mechanical edits, following a finished example | a cheap model (`haiku`) |
| First instance of an implementation task, multi-file edits, judgment calls | a mid model (`sonnet`) |
| Planning and design | the strong model, i.e. you |

Ask: *does this worker have to figure something out, or follow something?* Following is cheap. If the user's setup has a hook that demands a `MODEL-ESCALATION: <reason>` line for stronger models, add it.

## Brief Template

```markdown
<!-- add MODEL-ESCALATION: <reason> here only if a hook in this setup requires it -->

## Task
<one-paragraph deliverable>

## Context
<everything needed — repo layout, conventions, constraints. Workers start cold.>
<project gotchas that apply: import extensions, build steps, token usage, etc.>

## Scope
- Edit: <files/dirs>
- Do NOT edit: <files/dirs>   <!-- editing only. Reading anything is always allowed — say so. -->

## Acceptance Criteria
- [ ] <observable outcome>

## Verify Before Reporting
Run: <command>. Report the actual output, including failures.

## Economy
- Logs, builds and test runs: full output to a temp file, on screen only the exit code, the failures and the last lines: `log=$(mktemp); <command> > "$log" 2>&1; echo "exit $? $log"; grep -niE "not ok|fail|error" "$log" | head -20; tail -15 "$log"`. When that is not enough, open the file from the same shell (`sed -n 1,80p <path>`): on Windows the Read tool does not find Git Bash `/tmp` paths. Code and rules you need to understand: read them, do not trim them.
- Calls that do not depend on each other go in one message.
- Heavy commands (game engine, video, full suite, build) go through the machine's queue: `python <skill>/scripts/fila.py --timeout <s> -- <command>`, started with `run_in_background`. Several tests: `fila.py lote --curtos --itens a b c -- <command with {}>` while changing code, without `--curtos` once at delivery; never a script that loops over tests (`fila.md`). Fps or time measurements and real-time screen capture add `--exclusivo`. Never poll with `sleep`: do other independent work, or end your turn and say which command you are waiting for; its end wakes you.
- No single wait over ~4 minutes: split the command into independent parts that run at the same time. If it cannot be split, end your turn and report the exact command, so the coordinator runs it.
```

The Economy block changes how output travels, never what is checked: every test and check still runs.

**Write "do NOT edit", never "do NOT touch".** A worker read "Do NOT touch" as a prohibition on *reading*, hit a permission denial, and stopped without producing anything: **68K tokens for zero output**. When other workers are editing files in parallel, add one explicit line: *"You may read any file in the repo; these files must not be modified because other agents are editing them concurrently."*

## Warm Worker, Stepped Briefs (default for related tasks)

**One worker, several steps — not several workers, one step each.** Spawn once with the first step, then drive it through the remaining steps with `SendMessage`. The worker keeps its context: the files it already read, the conventions it already learned, the mistakes it already corrected.

Measured floor cost per spawn: **~27K tokens before the worker does anything at all.** Probe: a worker whose entire job was one `git rev-parse` cost 27,235 tokens; a second identical probe, 27,285. Every extra spawn pays that floor again; a `SendMessage` step does not.

**The floor is not reducible by trimming project docs.** Measured directly: cutting 2,646 tokens out of the project's `CLAUDE.md` moved the probe by −25 tokens, inside the ±50 noise band. Do not spend effort rewriting `CLAUDE.md`/`AGENTS.md` for token reasons without a measurement that says otherwise — the lever is **fewer spawns**, not smaller context.

```
Spawn  → step 1: "rewrite repository A to the new API"
Send   → step 2: "now B, same pattern you just used"
Send   → step 3: "now C"
Send   → step 4: "run the package's full suite and report"
```

**Warm lasts 5 minutes.** A subagent's cache expires after 5 idle minutes (the main session's lasts 1 hour). After that, the next step writes the worker's whole context again, at about 25x the price of reading it. Measured 2026-12-20 to 24: 285 such rewrites, ~284 USD at API prices: 53% from resuming a worker that had stopped (median pause 17 min, median context 230K), 35% from commands that ran past 4 minutes, 12% from workers left idle for hours after a command had ended.

- Have the next step ready when a worker reports, or accept that it is cold.
- Cold and under ~100K: resume it, a fresh start costs about the same.
- Cold and above ~150K: spawn fresh with a short brief (goal, files, what was decided, what is left), unless the step really needs what the worker has in context, such as finishing its own half-done change. Quality decides first, price second.
- A long command that cannot be split belongs to the main session, in the background: its cache outlives the wait.

Use it when steps share files, conventions, or a pattern the first step establishes — porting a set of files, applying one refactor across a package, a build/test/fix loop.

**The trade is wall-clock time for tokens.** Steps run in series. Take it unless the user is waiting on latency: three cold spawns finish sooner but cost ~2-3x.

Still spawn separately when a worker has gone down a wrong path and its context is now a liability, or when the work is both genuinely unrelated **and** large enough to clear the floor. "Different package" alone does not clear it: two small briefs in two apps still pay two floors, and if they implement two sides of one contract they should have been one worker's steps (see the shared-contract test in `planning.md`).

**Sequence steps so the contract is written once.** When step N defines an interface step N+1 consumes, the same worker carries the definition forward for free — you never restate it, and the two sides cannot drift. That is the second reason to prefer warm steps over parallel spawns, independent of cost.

**Write the steps during planning, not improvised.** Decide the sequence up front, then issue them one per message, checking each result before sending the next — that check is where you catch a wrong turn before it compounds across the remaining steps.

## Rules

- **Workers are cold** — repeat every constraint that matters; never assume they saw the conversation.
- **One deliverable per worker**; parallel-safe workers spawn in the same message.
- **Failure handling** — if a worker's report misses acceptance criteria, continue it via `SendMessage` with a corrective brief (it keeps its context); spawn fresh only if it went down a wrong path.
- **Never redo worker output yourself** — re-brief instead; a re-brief resumes a warm worker, while you would restart the reasoning cold.
- **Never ask an exploration worker for verbatim file content.** Quoting every SQL statement / function body across a package costs a fortune to produce and is redundant — implementation workers re-read the real files anyway. Ask for an inventory: paths, exported symbols, signatures, call sites. One such brief cost 63K and its verbatim sections went unused.
- **Give a tool-call budget** for open-ended work ("this should take under ~25 tool calls; if you are past that and still failing, stop and report what you found"). Trial-and-error against a failing build is where workers quietly burn 200K.
- **Verify claims that span beyond a worker's scope yourself.** A worker can only prove things about files it touched; when it asserts something repo-wide ("nothing was lost", "pre-existing failure"), check it with a cheap command. Two such claims in the measured session were wrong or unprovable as stated.
- **Forks** (`subagent_type: "fork"`) inherit your full context and model — use only when the task genuinely needs the whole conversation, since it runs at strong-model price.
