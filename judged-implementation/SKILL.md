---
name: judged-implementation
description: Implement a planned task through a judged loop — a sonnet implementer writes the change, a separate judge reviews it, rejected work goes back to the implementer until the judge approves, then the local test runs. Use when the user asks for implementation with a reviewer/judge loop ("implementa com julgador", "sonnet implementa e outro revisa", "loop de code review até passar"), or starts a planned Jira task under this flow.
argument-hint: "[Jira key or task] [plan]"
---

# Judged Implementation

You are the **coordinator**. You do not write the code and you do not review it: you brief, relay, filter and decide. Two subagents do the work:

- **Implementer** — `sonnet`, kept *warm* for the whole task (one spawn, every later round via `SendMessage`).
- **Judge** — `opus`, a *separate* agent that never sees the implementer's reasoning, only the plan and the diff. Kept warm across rounds so it can check its own earlier findings.

Read `parallel-harness/modules/worker-briefs.md` (Model Selection) before the first spawn: both spawns pass `model` and `effort` explicitly. The `MODEL-ESCALATION:` line in the briefs is for setups whose hook demands it for stronger models; drop it where no such hook exists.

## Inputs

A task with a **plan already decided** (files, approach, acceptance criteria). If the plan has open decisions, settle them with the user first — the loop is not the place to design.

## Workflow

1. **Prepare** — branch named after the bare Jira key, created from the repo's base branch on the remote (`origin/stage` for services, `origin/main` where that is the default). Move the Jira card to *Em andamento*. Done when: branch checked out clean, card moved.

2. **Brief the implementer** — spawn `sonnet` with the brief template in `parallel-harness/modules/worker-briefs.md`, filled with: the plan, the files to edit and not edit, conventions (point to `backend-dev`, `code-comments`, `typescript`, `qd-integration-tests` by name for it to load), the verify command (lint, typecheck, tests), and a tool-call budget. It must **not commit, push or open PRs**. Done when: it reports the verify command output green.

3. **Judge** — spawn (round 1) or message (later rounds) the judge with `modules/judge-brief.md`. Give it the plan, the acceptance criteria (decisions the user made go in the user's own words, with no detail you added) and how to get the diff (`git diff <base>...HEAD` plus untracked files) — never the implementer's report. Done when: a verdict in the format of the brief comes back, with a `LAYERS` line for every new or changed file. A verdict missing files there goes back to the judge before you act on it.

4. **Filter the verdict** — read each `blocker`/`major` finding against the code yourself. Drop the ones that are wrong or out of the plan's scope, with a one-line reason (the judge's mistakes come in the same confident tone as its hits). A finding that contradicts a decision the user made is dropped, not relayed. Done when: every finding is marked *relay* or *dropped: reason*.

5. **Loop** — no relayed `blocker`/`major` → go to step 6. Otherwise `SendMessage` the implementer with only the relayed findings (file:line, what is wrong, expected outcome), it fixes and re-runs verify, then back to step 3 with the new diff. `nit`s go in one batch at the end, only if cheap. **At most 3 judge rounds**: a 4th means the plan or the brief is wrong — stop and bring the open findings to the user.

6. **Local test** — run the `local-testing` skill (backend: branch × base, mandatory before PR). A failure goes back to the implementer as a finding, and its fix gets one more judge round limited to that diff. Done when: every scenario of the plan passes and the evidence is recorded.

7. **Report** — output the format below and stop. Committing and opening the PR (`commit`, `pull-request`) wait for the user.

## Output Format

```markdown
# Judged implementation — <key>

## Rounds
| Round | Judge verdict | Relayed | Dropped (reason) |
|---|---|---|---|

## Local test
- <scenario>: <result, evidence>

## Diff
- <files changed, +added/−removed>

## Open / next
- <nits not applied, risks, next task>
```

## Rules

- One implementer and one judge per task. Respawn only if an agent went down a wrong path and its context is a liability.
- Never fix code yourself between rounds, even a one-liner: relay it. The judge must review what the implementer wrote.
- Never pass the implementer's self-assessment to the judge, nor the judge's praise to the implementer.
- Relay findings verbatim enough to act on; do not paraphrase them into something the judge did not say.
- Multi-repo task (contract → server → client): one loop per repo, in dependency order; the next repo starts only after the previous one passed its local test.
