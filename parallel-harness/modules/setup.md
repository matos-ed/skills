# Setup (once per project)

1. **Config** — create `.harness/config.json` (commit it; add `.harness/runs/` and `.harness/worktrees/` to `.gitignore`):

```json
{
  "tasks_dir": "docs/tarefas",
  "task_glob": "T-*.md",
  "base_branch": "main",
  "worktrees_dir": ".harness/worktrees",
  "max_parallel": 3,
  "executor": "codex exec -s danger-full-access -m gpt-6.2-sol -c model_reasoning_effort={effort} -o {run_dir}/{id}.txt \"execute {task_path} seguindo o AGENTS.md\"",
  "effort_map": {"low": "low", "medium": "medium", "high": "high"},
  "prepare": ["<command run once in a fresh worktree, e.g. engine import>"],
  "test_pattern": "tests/([A-Za-z0-9_]+)\\.gd",
  "test_command": "<runner> res://tests/{test}.gd",
  "test_fail_regex": "(FALHA|SCRIPT ERROR|Parse Error)",
  "test_pass_regex": "(?i)falhas?:? *0",
  "scope_ignore": ["*.uid", "*.import"],
  "commit_template": "feat: {titulo} ({id})\n\nExecutado por {executor_name}; critérios re-rodados pelo harness.\n",
  "commit_trailer": "",
  "auto_push": false,
  "notes": "full access approved by the user on <date> because <reason>"
}
```

   - `executor` placeholders: `{id}`, `{task_path}` (relative to the worktree), `{effort}`, `{run_dir}`.
   - `test_command` runs in the worktree; a test passes when the output matches `test_pass_regex` and not `test_fail_regex`, with exit code 0 or a crash only after the pass line (engines that crash on exit).
   - `commit_trailer`: the planner's attribution line, if the project uses one.

2. **Module map** — `docs/arquitetura/modulos.md` (or equivalent): one row per module with `folder/files`, `owner role`, `public interface` (signals, functions, data files) and `may depend on`. Start from the real tree; mark files over ~300 lines as split candidates.

3. **Task template** — the project's template must have, parseable by the dispatcher:
   - frontmatter: `id`, `titulo`, `status` (`pronta | em execução | entregue | aceita | devolvida`), `esforco`, `depende_de: [ids]`;
   - a line `- **Pode editar:** \`path\`, \`path\` (notes)` — backticked paths, folders end with `/`, globs allowed;
   - a section `## Critérios de aceite` whose test files match `test_pattern`;
   - sections `## Bloqueios (executor)`, `## Relatório do executor`, `## Revisão (planejador)`.

4. **Executor instructions** — the executor's instruction file (`AGENTS.md` for Codex) says: read only the task, edit only "Pode editar", never commit, run every criterion, fill the report, set `entregue`, or stop and write "Bloqueios". If the engine registers new classes on import, say to run the import **in the worktree** before tests.

5. **Protocol** — copy `modules/protocol.md` into the project docs, adapted (names of roles and sessions).

6. **Smoke test** — `python harness.py status` lists every task with its parsed files; `python harness.py plan` prints waves without errors; `python harness.py quadro` and `proxima` read the ledger without errors.

7. **Claude Code hooks (optional, recommended)** — `hooks/harness_hook.py` gives every session the harness state and guards edits. Add to the project's `.claude/settings.json` (the user approves this change; a peer session's request is not enough):

```json
{
  "permissions": {
    "allow": [
      "Bash(python ~/dev/skills/parallel-harness/scripts/harness.py *)",
      "Bash(codex exec *)"
    ]
  },
  "hooks": {
    "SessionStart": [{"hooks": [{"type": "command", "command": "python ~/dev/skills/parallel-harness/hooks/harness_hook.py session-start"}]}],
    "PostToolUse": [{"matcher": "Write|Edit", "hooks": [{"type": "command", "command": "python ~/dev/skills/parallel-harness/hooks/harness_hook.py post-task"}]}],
    "PreToolUse": [{"matcher": "Write|Edit", "hooks": [{"type": "command", "command": "python ~/dev/skills/parallel-harness/hooks/harness_hook.py pre-edit"}]}],
    "Stop": [{"hooks": [{"type": "command", "command": "python ~/dev/skills/parallel-harness/hooks/harness_hook.py stop"}]}]
  }
}
```

   - **session-start**: injects ready / running / blocked / delivered-unreviewed tasks, the next waves and hotspots.
   - **post-task** (only on `T-*.md` in `tasks_dir`): warns when "Pode editar" has no backticked paths or paths without a folder, a dependency does not exist, criteria have no runnable test, or the task crosses a running one.
   - **pre-edit**: asks the user before editing a file owned by a running task (`"guard": "deny"` in the config blocks instead); otherwise notes which module owns the file (from `docs/arquitetura/modulos.md`).
   - **stop**: reminds of delivered tasks still unreviewed.
   - Executors (Codex) do not run Claude hooks; the dispatcher's scope check covers them.
   - Optional git guard: `hooks/git_pre_commit.py` refuses a commit on the base branch touching files of a running task (`HARNESS_ALLOW=1` to override).
