# Multi-session projects

Apply when the work is executed by **several separate sessions** (each started with `start_session`, coordinated by one orchestrator session) instead of subagents of a single session. Read it at **step 0 (Choose the unit)** of the workflow.

---

## Where the cost comes from

- **Every turn re-reads the whole context of the session.** Cache reads are cheap while the cache is warm (1h TTL on subscriptions); a cold session pays to re-read everything. Cost per turn grows with context size: a 400K session costs roughly ten times a 40K one on every answer.
- **Waking an idle session is a full turn** on its whole context, plus its resume routine (reading its state docs).
- **Every end-of-turn note a child sends lands in the coordinator's context.** Chatty children make the coordinator expensive.
- **Compaction is itself a call over the whole context, and it loses detail.** The auto-compact threshold is a safety net, not a plan.
- **The 5-hour window resets plan quota. It does not touch any context.** Restarting agents "once per window" has no technical basis.

Observed 2026-11-29 (game project, one coordinator + six agent sessions): the coordinator reached 444K tokens (44% of a 1M window) while the children sat idle, and two child sessions died mid-task on the account's monthly extra-usage cap. Per-agent onboarding cost was **not** measured — treat it as an estimate until it is.

## Policy

1. **Unit of work: one fresh session per task, or per small batch of related tasks.** A task ends in something verifiable (a prototype, a module, a phase gate) and fits in roughly 15–40 turns. Smaller than ~15 tool calls: do it inline or as a step on a warm session — a new session pays its start-up for nothing.
2. **State lives in files, not in chat.** Each agent role keeps a handoff doc (in the game project: the *fio condutor* `docs/agentes/<name>.md`): goal, state, next step, decisions with reasons, waiting-on, how to verify, log. The agent updates it **after each work block and at the end of the task**, so a cut (usage limit, crash) loses little. The coordinator reads docs, not transcripts.
3. **Reset at a change of subject, and only above a base size.** A fresh session is not free: it writes its own start (measured median 105K tokens, 42K of them already cached) plus what it has to re-read. While the cache is warm, staying is cheaper below the base.

   | Context now | Cache warm (last turn under 1 h ago) | Cache cold |
   | --- | --- | --- |
   | under 150K | stay | stay |
   | 150–250K | stay | fresh, if the subject changed |
   | 250–300K | fresh, if the new subject needs ~35+ model calls | fresh, if the subject changed |
   | above 300K | fresh, if it needs ~25+ calls | fresh, if the subject changed |

   A finished task or phase counts as a change of subject. A task half done: stay, whatever the size, and let the handoff doc protect the state. A session that went down a wrong path: fresh, whatever the size. The numbers assume Opus prices and a handoff of ~2K tokens written and ~30K re-read. With a cold cache the costs already meet at ~99K; 150K leaves a margin for the detail a switch loses. The switch costs ~0.79 USD and pays back 0.2 USD per million tokens no longer re-read, at every call (61 calls at 200K, 34 at 250K, 24 at 300K).
4. **Resume when small, warm or half done.** `SendMessage` to an existing session only for a follow-up in the same task while its context is small (under ~100K), its cache is warm, or the task is half done (rule 3). Otherwise: fresh session + brief that points to the handoff doc. Subagents go cold in 5 minutes, not 1 hour (`modules/worker-briefs.md`, "Warm lasts 5 minutes").
5. **Keep the coordinator lean.** It holds decisions, not evidence. Restart it at phase boundaries from the state doc. Wake a session only when its phase begins; no status pings; one batched message per agent; ask children to end a turn with a report of at most 5 lines plus a pointer to their doc.
6. **Size tasks to the quota.** Before launching, check `get_usage` (5-hour and weekly windows, and whether extra usage is enabled or capped). With the 5-hour window above ~70–80%, or extra usage at its cap, queue large tasks instead of starting them. Each task must be able to finish inside the remaining quota, with docs checkpointed.
7. **Models.** Pass `model` explicitly. Agents default to Sonnet, cheaper for mechanical work; the strong model is for planning and design-heavy work.
8. **Do not depend on auto-compact.** If the user wants a safety net, set `autoCompactWindow` high (~400K) in settings, never ~150K: that compacts in the middle of a task. `idleCompaction` is on by default.

## Checklist before `start_session`

- [ ] The task has a done criterion and ends in a verifiable deliverable
- [ ] The brief names files the agent may and may not edit, constraints, and how to verify
- [ ] The brief points to the handoff doc instead of pasting history
- [ ] The agent will update its handoff doc per block and at the end
- [ ] Quota checked; model chosen; context `fresh` (use `fork` only when the conversation is short and the task truly depends on it)
- [ ] You know which other sessions will NOT be woken

## Handoff doc minimum at the end of a task

Files touched · what was verified and how · what was **not** verified · open issues · next step · decisions with reasons · how to resume (which skill).

## Anti-patterns

- Restarting agents on the 5-hour boundary.
- Compacting an idle giant instead of starting fresh from its docs.
- Pinging idle sessions for status.
- Keeping the coordinator alive across phases until it passes 400K.
- `fork` where `fresh` would do.
- Tasks so small that start-up dominates, or so large that the limit cuts them midway.
