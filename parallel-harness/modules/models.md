# Models and effort by task class

Which model and effort a task gets comes from data, not from a name written into a skill. When a new model version ships, the JSON changes; the skills and briefs do not.

## Files (`parallel-harness/data/`)

- **`models.json`** — one entry per *model version × effort*: `modelo` (exact id), `familia`, `executor`, `esforco`, `index` + `index_metodologia`, `coding` + `coding_benchmark`, `preco_in` / `preco_out` (USD per million tokens; for OpenAI the Short tier, requests up to 272K input tokens), optional `preco_cache_read`, `preco_cache_write` and `faixa_longa` (used by the cost ledger, `modules/custo.md`), `tokens_medios` (output tokens per benchmark task), `fonte` (URL), `coletado_em` (ISO date), `status` (`medido` | `derivado` | `não verificado`). The `executores` section says which effort levels each executor accepts and how to pass them.
- **`routing.json`** — one entry per task class (`planejamento`, `implementacao`, `refatoracao`, `bug-simples`, `bug-complexo`, `revisao`, `documentacao`, `exploracao`): `piso_index` (capability floor, `null` = off), `preferencia` (`custo` | `capacidade`) and `planos`, an ordered list of `{executor, modelo, esforco}`.

**Name the family, not the version.** `modelo` in a plan, `modelo_padrao` and `modelos.<tipo>.modelo` accept a family (`opus`, `sonnet`, `haiku`, `fable`, `sol`...): the harness replaces it with the newest version of that family in `models.json`. A new release is then one change, its entries in `models.json`; no plan or project config is touched. An exact id pins the version for the executors the harness starts; a Claude Code subagent takes only the family alias, so there it always runs the current version. If the project's `models_path` is missing, broken or lacks the family, the skill's own table answers; with no readable table, `run` refuses the task instead of sending a family name to the executor. Only the newest version of a family is a candidate for the floor; older entries stay to price old runs. A model written in a task's `executor:` line is passed as it is.

Both default to the files next to the script; `models_path` and `routing_path` in the config point elsewhere (a project-specific routing table, for example).

## Declaring a class

In the task's frontmatter (`classe: implementacao`), or for a whole task type in the config (`"modelos": {"sistema": {"classe": "implementacao"}}`). A task with no class behaves exactly as before these files existed.

## Resolution order

1. `cfg["modelos"][tipo]` with a hand-written `executor` / `modelo` / `esforco` — wins, as always.
2. **Floor**: when the class has a `piso_index`, the cheapest entry (`preferencia: custo`) or the most capable one (`capacidade`) whose `index` reaches it. Only entries with `status: medido`, of the routing's `index_metodologia`, on an available executor. Cost is `preco_out × tokens_medios`: an ordering proxy that ignores input tokens.
3. **Plans**: the first of `planos` whose executor is available. The second plan is on another executor, so a class whose first plan is Codex falls to a Claude Code subagent, and the reverse.
4. `cfg["modelo_padrao"]`.

`H brief T-NNNN` prints the choice, its origin and what was skipped, e.g. `classe implementacao · codex indisponível: cota até 18:00 → plano 2 claude-code · claude-sonnet-5-5 · high`. `H modelos` prints the table for every class.

## When an executor is unavailable

- **Not enabled** — the config has an `executores` map and it does not set the executor `true`. Without the map every executor counts as enabled.
- **Out of quota** — the ledger holds the quota note `run` writes when the executor's log matches `cota_regex`; it lasts until the time in the note.

`run` starts only what it has a command for. `fallback_automatico` is **on by default**: when the choice is another executor and `executores_cmd` has a command for it, `run` starts the task there instead of waiting for the quota. That command is the approval: it runs a second full-access executor and spends another plan's quota, so the user writes it once per project, like the first executor. Without the command `run` keeps to suggesting: it lists the plan and the `brief` command to hand the task to a session or subagent, warns that `executores_cmd.<executor>` is missing, and exits 4 (out of quota) or 5 (the class's first plan is that executor). `"fallback_automatico": false` turns the redirect off even with a command.

At `run`, a model named in the task's `executor:` line and an explicit `esforco:` still win over the class when the task stays on the dispatch executor; the log then says what really runs. On a redirect the plan's model and effort are used: effort names do not carry across families, so `effort_map` (the dispatch executor's) is not applied and `effort_maps.<executor>` is the place for a translation.

## Updating the data

`H modelos verificar` warns about entries of the newest version of each family collected more than 60 days ago (`modelos_validade_dias`), status other than `medido`, mixed methodologies, effort levels the executor does not accept, plans that name a model × effort missing from `models.json`, and classes with no second executor. It also reads the tail of the 40 most recent Claude Code and Codex transcripts of this machine (locally) and warns when a model newer than the table already ran here: that is the signal to refresh.

To refresh: a subagent reads the sources (Artificial Analysis for the index, the vendors' pricing pages for prices, the executors' docs for effort levels), writes the new values with `fonte`, `coletado_em` and `status`, and shows the **diff**. The user approves it. Never overwrite the files without that review, and never fill a field from memory or from a chat: a number that could not be read stays `null` with `status: "não verificado"`.

## Caveats

- **One methodology per comparison.** Index versions are not comparable; when a new one ships, re-collect every entry before trusting a floor.
- **Effort does not carry across families.** "high" on one family costs and scores differently from "high" on another. Compare entries, not level names.
- **The index measures the model through the API**, not the agent (Codex, Claude Code) that drives it.
- **A public benchmark is a starting point.** `H retro` breaks accepted, integrated, returned, failed checks and judge rounds down by model + effort. The ledger records what ran when the `pegar` note carries `modelo=<id> esforco=<nível>` (`run` writes it for every task it starts, and `brief` puts it in the suggested command); each later event counts for the pair of the latest `pegar`, and a `pegar` without `modelo=` falls back to the estimate marked `~` instead of inheriting the previous pair, so a task that fell back to another model splits its history between the two, and quota returns are not counted as returns. Judge rounds come from `juiz=N` in a note, e.g. `fechar --custo "turnos=N contexto=K creditos=C juiz=2"`. `H custo` adds tokens and US$ (`modules/custo.md`). Move a plan or set a floor when the project's own numbers say so.
