# Cost per task

What a task cost, in tokens and US$, kept apart from the task ledger so that feature and fix, brain node and rework can be compared. Nothing here runs unless the project turns it on: without `custo_parser` and without `custo registrar`, no file is written.

## The cost ledger

`.harness/ledger-custo.jsonl` in the main checkout (`ledger_custo`), outside git like the live ledger, append-only. The task id is the only link to the task ledger. One `custo` event per measurement:

- `id` (uuid), `ts` (to the second), `task`, `tentativa` (attempt number of the task);
- `executor`, `modelo`, `esforco`, `classe`, `braco`;
- `tokens_in`, `tokens_out`, `tokens_cache_read`, `tokens_cache_write`, `tokens_total`;
- `usd`, `usd_estimado`, `usd_executor` (what the executor itself reported, when it does);
- `fonte_medida`: `executor-json` (parsed from the executor's output), `manual` or `estimado`;
- `nos_brain`: brain nodes the task touched, or `null`;
- `resultado`: `integrada`, `aceita`, `devolvida`, `verif_falhou`, `fora_escopo`, `bloqueio`, `conflito`, `cota`.

An outcome that changes later (`aceitar`, `devolver`, `integrar`) is a new `resultado` event for the same attempt; the latest one wins. Nothing is edited.

## Where the tokens come from

- **Executors started by `run`** — `custo_parser` names a parser per executor:
  - `codex-json`: the JSONL of `codex exec --json`, summing the `usage` of every `turn.completed` (`input_tokens`, `cached_input_tokens`, `output_tokens`). Cached input is taken as part of `input_tokens`, so uncached input is the difference; Codex reports no cache writes. Format: https://learn.chatgpt.com/docs/non-interactive-mode (read 2026-12-20). The executor command needs `--json`.
  - `claude-json`: the result object of `claude -p --output-format json`, with `usage` (`input_tokens`, `output_tokens`, `cache_read_input_tokens`, `cache_creation_input_tokens`) and `total_cost_usd`, kept as `usd_executor`. Format: https://code.claude.com/docs/en/headless and https://code.claude.com/docs/en/agent-sdk/cost-tracking (read 2026-12-20). That page warns that `usage` undercounts when the run spawns subagents and that `total_cost_usd` is a client-side estimate: compare `usd` with `usd_executor` before trusting either.
  - Both parsers were checked against the documented samples and a fake executor, not against a real run: confirm on the first real task.
- **Subagents the coordinator starts with the Agent tool** — the harness cannot see them. Record the `subagent_tokens` of the subagent's notification:
  `H custo registrar T-NNNN (--tokens N | --in N --out N) [--cache N] [--modelo M --esforco E] [--braco X] [--tentativa N] [--resultado R]`.
  Give the total, or input and output together: `--in` or `--out` alone is refused, since half a measurement would be read as the whole.
  With only the total, input and output stay `null` and `usd` stays `null` (bounded by `usd_min` / `usd_max`): no proportion is invented. Without `--tentativa` it opens a new attempt.

## US$

`usd = (in × preco_in + out × preco_out + cache_read × preco_cache_read + cache_write × preco_cache_write) / 1e6`, from the model's entry in `data/models.json`. `usd_estimado` is true when a cache price is missing (`null`: cache is then charged as input) or when the model has a long-prompt tier (`faixa_longa`: above 272K input tokens per request at OpenAI, above 100K on `claude-haiku-5-5`) and the run's input passes the threshold: a run total cannot tell whether any single request crossed it, so the short tier is used. A model with no entry gets `usd: null`. Prices and their sources: the pricing pages in each entry's `fonte_preco`.

## Brain nodes

`brain_touched_cmd` runs in the task's worktree when the executor finishes, before the checks and before the commit, so an attempt that is returned or fails its criteria has its nodes too. It gets `{base}` (the commit the task started from) and `{head}`, must read the uncommitted changes of the worktree (as `brain.mjs touched --since {base} --json` of the `project-setup` skill does), and prints JSON (`{"nodes": [...]}` or a bare list) or text (`nodes: a, b`). Without the command, when it exits with an error, or when its JSON says `"ok": false`, `nos_brain` is `null`: an empty list means the command ran and found no node.

## Reading it

- `H custo` — total and average per accepted task, by class grouped as **feature** (`implementacao`, `refatoracao`) and **fix** (`bug-simples`, `bug-complexo`), by brain node (a task counts whole in each node it touched) and by model + effort, with `—` for US$ per accepted task when a measurement in the group has no US$ (the US$ shown, marked `*`, is then only what was priced), each table with `devolv` (returns of the tasks in the row, quota returns left out) and `juiz` (judge rounds, `juiz=N` in the task ledger); then **rework**: what attempts that ended `devolvida`, `verif_falhou` or `fora_escopo` cost, in US$ and as a share of the total, with the judge rounds of the task ledger.
- `H retro` ends with one cost line and points here.

## A/B: with and without the brain

Tooling for the experiment, following the probe method of `project-setup/modules/tokens.md`; the harness does not run it for you.

1. Pick 5 to 10 real fixes of similar size, each with a runnable acceptance.
2. Alternate the arms: `braco: brain` and `braco: sem-brain` in the task frontmatter (or `--braco`). Same model and effort in both.
3. In the `sem-brain` arm the brief carries neither the brain INDEX nor `impact`; the worker finds its way through the code.
4. One fresh worker per task, nothing carried between them. Record every attempt, including the returned ones.
5. `H custo ab` prints, per arm: n, accepted, share accepted at the first attempt, attempts, measurements without US$, tokens and US$ per task and per accepted task. A task is accepted when the task ledger says so (a `devolvida` or `bloqueio` logged after the accept undoes it, for `status`, `plan` and the dependents too, even while the file still says `aceita`); the cost ledger's own `resultado` is used only for a task the task ledger never mentions. A quota return is not an attempt when counting first-attempt accepts. "Per accepted task" is everything the arm spent, every attempt of every task, divided by its accepted tasks. An arm with a measurement that has no US$ shows `—` in the US$ columns instead of a sum that counts it as zero.

With fewer than 5 tasks in an arm the result line is "inconclusivo (n<5)" and no saving is stated. It warns when an arm has fewer than 5 tasks, when the difference per accepted task is inside the noise floor (`piso_ruido_tokens`, default 27000, the per-spawn floor measured in `tokens.md`), when the arms mix models, and when an arm has returned or failing deliveries. A returned delivery saved nothing: its spend stays in the arm's tokens per accepted task.
