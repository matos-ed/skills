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
  "gate_cmd": ["<the project's whole test suite>", "<typecheck or build>"],
  "gate_timeout": 1800,
  "env": {"DATABASE_URL": "postgres://localhost/app_{slot}"},
  "scope_ignore": ["*.uid", "*.import"],
  "commit_template": "feat: {titulo} ({id})\n\nExecutado por {executor_name}; critérios re-rodados pelo harness.\n",
  "commit_trailer": "",
  "auto_push": false,
  "notes": "full access approved by the user on <date> because <reason>"
}
```

   - `executor` placeholders: `{id}`, `{task_path}` (relative to the worktree), `{effort}`, `{run_dir}`, `{model}`. `effort_map` renames effort levels for this executor only.
   - `test_command` runs in the worktree; a test passes when the output matches `test_pass_regex` and not `test_fail_regex`, **and the exit code is 0**. The same code is demanded of `espera:` checks (`modules/tasks.md`). A timeout (`test_timeout`, default 900 s) never passes.
   - `aceitar_queda_ao_sair` (default `false`): `true` for an engine that crashes while closing (Godot). It accepts a crash code (Windows `0xC0000005` and the like, a POSIX crash signal) only when the success line or the `espera:` text appeared and `test_fail_regex` did not; a plain exit 1 still fails.
   - `gate_cmd` (string or list) and `gate_timeout` (default 1800 s, each command): run on the rebased commit, right before every merge, and by `verificar --aceitar`; every command must exit 0. **Without it only the tests a task cites run**, so a task that breaks something its file does not mention is merged; `checar` says so. Put the whole suite here. The gate must not change tracked files (use the check mode of formatters).
   - `env`: variables for every command of a task (`prepare`, executor, criteria, red check, gate), with `{slot}`, `{port}` and `{id}` filled in. `HARNESS_TASK`, `HARNESS_SLOT` and `HARNESS_PORT` are always set. The slot is a small number no other live task has, kept while the task's worktree exists, so a later `integrar` gets the same one. `HARNESS_PORT` is `port_base` (default 21000) + 10 × slot, leaving ten ports per task; projects that run at the same time on one machine need different `port_base` values. The harness creates and drops no database: `prepare` does, and it must work from any state, because it runs again on the same slot (at dispatch, before the checks, in the base checkout of the red check, after the rebase):

     ```json
     "env": {"DATABASE_URL": "postgres://localhost/app_{slot}"},
     "prepare": ["npm ci", "node scripts/recreate-db.mjs"]
     ```
   - `commit_trailer`: the planner's attribution line, if the project uses one.
   - Integration and acceptance (`modules/tasks.md`):
     - `liberar_dependentes_em` (default `"aceita"`): `"integrada"` lets dependents start as soon as the harness merges a task, without waiting for `aceitar`;
     - `exigir_vermelho` (default `true`): `run` returns a task whose new test does not fail on the base; `test_globs` (default `["tests/**", "__tests__/**", "test_*.*", "*_test.*", "*.test.*", "*.spec.*"]`) says which changed files are tests: a pattern without a slash is matched against the file name at any depth, `dir/**` matches anything under a folder `dir` at any depth, anything else is matched against the whole path. The defaults leave `latest.py` and `contest.py` out; a project with another convention (`FooTests.cs`, `spec/**`) sets its own list. Only the criteria that cite a new or changed test file run on the base. A task opts out with `vermelho: n/a — <motivo>`, read from the planner's copy of the task file, never from the worktree.
     - `secoes_executor` (default `["Bloqueios", "Relatório"]`): the `## ` sections of a task file the executor may write. `run` and `integrar` take only these from the worktree; frontmatter, criteria and scope always come from the planner's file, and frontmatter keys count only at column 0. The executor's `status` is `entregue` or `bloqueada`; anything else, empty included, reads as `bloqueada`.
     - Threat model: these checks stop a careless or opportunistic executor, not an adversarial one with disk access outside its worktree; for that, sandbox the executor and review before `aceitar` (`modules/tasks.md`, "Threat model"). `integrar` re-verifies every time, a commit inside a worktree blocks the task, and `.harness/` and other tasks' files are never in scope.
   - `harness_cmd`: how briefs and `proxima` spell the harness command. Default: `python ~/.claude/skills/parallel-harness/scripts/harness.py`, where an installed skill lives.
   - Model routing (optional, `modules/models.md`). Without these keys and without a `classe` on tasks, nothing changes:
     - `modelos`: per task type, either a hand-written `{"executor", "modelo", "esforco"}` or `{"classe": "implementacao"}`;
     - `modelo_padrao`: the model when nothing else names one (a family such as `sol` follows its newest version, `modules/models.md`); `dispatch_executor`: the executor `run` drives (default `codex`);
     - `models_path`, `routing_path`: other data files (absolute, `~` or relative to the project root). Default: `data/` next to the skill's `scripts/`;
     - `executores`: `{"codex": true, "claude-code": true}`. An executor set `false` or left out is unavailable; without the key all are enabled;
     - `fallback_automatico` (default `true`) and `executores_cmd`: `run` starts a task on its class's next plan when the dispatch executor is out of quota, e.g. `{"claude-code": "<headless command using {model} {effort} {task_path} {id} {run_dir}>"}`. Same placeholders as `executor`; the user approves this command as they approved the first executor. Without a command for that executor `run` cannot start it: it lists the plan and the `brief` command, warns that `executores_cmd.<executor>` is missing and exits 4. `"fallback_automatico": false` turns the redirect off;
     - `effort_maps`: `{"<executor>": {"high": "..."}}`, effort names for a redirected executor (`effort_map` is never applied to it);
     - `modelos_validade_dias` (default 60): age after which `modelos verificar` warns.
   - Cost ledger (optional, `modules/custo.md`). Without `custo_parser` and without `custo registrar` no cost file is written:
     - `custo_parser`: `{"codex": "codex-json", "claude-code": "claude-json"}`, how `run` reads token usage from each executor's output;
     - `ledger_custo` (default `.harness/ledger-custo.jsonl`, in the main checkout; add it to `.gitignore`);
     - `brain_touched_cmd`: command printing the brain nodes a task touched, with `{base}` and `{head}`, e.g. `node <project-setup>/scripts/brain.mjs touched --since {base} --json`;
     - `piso_ruido_tokens` (default 27000): difference below which `custo ab` calls an A/B inconclusive.
   - `run` exit codes: 0 nothing left to dispatch; 2 main checkout not on the base branch; 3 a task stopped (block, scope, failing criteria, returned, lint); 4 dispatch executor out of quota with ready tasks waiting for it; 5 ready tasks with a class that need a session or `executores_cmd`. Precedence: 2, 4, 3, 5, 0. Code 4 wins over 3 and 5 because the run is not over while something waits for the quota, and its message lists what was integrated, what stopped and what went back to the queue meanwhile; with the quota out and nothing waiting for the dispatch executor the run ends with 0, 3 or 5.

2. **Module map** — `docs/arquitetura/modulos.md` (or equivalent): one row per module with `folder/files`, `owner role`, `public interface` (signals, functions, data files) and `may depend on`. Start from the real tree; mark files over ~300 lines as split candidates.

3. **Task template** — the project's template must have, parseable by the dispatcher:
   - frontmatter: `id`, `titulo`, `status` (`pronta | em execução | entregue | integrada | aceita | devolvida`), `esforco`, `depende_de: [ids]`, and optionally `classe` (task class for model routing, `modules/models.md`), `vermelho: n/a — <motivo>` (no red test to demand) and `braco` (A/B arm, `modules/custo.md`);
   - a line `- **Pode editar:** \`path\`, \`path\` (notes)` — backticked paths, folders end with `/`, globs allowed;
   - a section `## Critérios de aceite` whose test files match `test_pattern`;
   - sections `## Bloqueios (executor)`, `## Relatório do executor`, `## Revisão (planejador)`.

4. **Executor instructions** — the executor's instruction file (`AGENTS.md` for Codex) says: read only the task, edit only "Pode editar", never commit, switch, create or reset branches (the harness commits; a worktree whose HEAD or branch moved is blocked), run every criterion, fill the report, set `entregue`, or stop and write "Bloqueios". If the engine registers new classes on import, say to run the import **in the worktree** before tests.

5. **Protocol** — copy `modules/protocol.md` into the project docs, adapted (names of roles and sessions).

6. **Smoke test** — `python harness.py status` lists every task with its parsed files; `python harness.py plan` prints waves without errors; `python harness.py quadro` and `proxima` read the ledger without errors; `python harness.py modelos` prints the model chosen for each task class.

7. **Claude Code hooks (optional, recommended)** — `hooks/harness_hook.py` gives every session the harness state and guards edits. Add to the project's `.claude/settings.json` (the user approves this change; a peer session's request is not enough):

```json
{
  "permissions": {
    "allow": [
      "Bash(python ~/.claude/skills/parallel-harness/scripts/harness.py *)",
      "Bash(codex exec *)"
    ]
  },
  "hooks": {
    "SessionStart": [{"hooks": [{"type": "command", "command": "python ~/.claude/skills/parallel-harness/hooks/harness_hook.py session-start"}]}],
    "PostToolUse": [{"matcher": "Write|Edit", "hooks": [{"type": "command", "command": "python ~/.claude/skills/parallel-harness/hooks/harness_hook.py post-task"}]}],
    "PreToolUse": [{"matcher": "Write|Edit", "hooks": [{"type": "command", "command": "python ~/.claude/skills/parallel-harness/hooks/harness_hook.py pre-edit"}]}],
    "Stop": [{"hooks": [{"type": "command", "command": "python ~/.claude/skills/parallel-harness/hooks/harness_hook.py stop"}]}]
  }
}
```

   - **session-start**: injects ready / running / blocked / delivered-unreviewed / integrated-awaiting-acceptance tasks, the next waves and hotspots.
   - Every hook reads the task file's status plus its last ledger event, like `run`: a task taken with `log pegar` counts as running while its file still says `pronta`.
   - **post-task** (only on `T-*.md` in `tasks_dir`): warns when "Pode editar" has no backticked paths or paths without a folder, a dependency does not exist, criteria have no runnable test, or the task crosses a running one.
   - **pre-edit**: asks the user before editing a file owned by a running task (`"guard": "deny"` in the config blocks instead); otherwise notes which module owns the file (from `docs/arquitetura/modulos.md`).
   - **stop**: reminds of delivered tasks still unreviewed and of integrated tasks waiting for `aceitar`.
   - Executors (Codex) do not run Claude hooks; the dispatcher's scope check covers them.
   - Optional git guard: `hooks/git_pre_commit.py` refuses a commit on the base branch touching files of a running task (`HARNESS_ALLOW=1` to override).
