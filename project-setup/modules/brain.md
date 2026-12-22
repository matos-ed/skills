# Brain

The brain holds business rules **as the code behaves today**, as a graph. Agents read `INDEX.md`, then load only the nodes a task touches, instead of the whole spec. Spec = intent; brain = rules in force; ledger = where each phase stands and what is still to do.

This module is the short specification. The day-to-day protocol (read, update, commit) has one home per project: `docs/brain/README.md` (from `templates/brain-README.md`) and the project's `brain` skill (from `templates/brain-skill/`). Exact formats and flags: `contract.md`.

## Files

| File | Origin | Use |
|---|---|---|
| `nodes/<id>.md` | hand-written | source of truth, one per node |
| `INDEX.md` | `brain.mjs build` | table of nodes; read first |
| `GRAPH.md` | `brain.mjs build` (`index.mermaid: "overview"`) | mermaid diagram, kept out of the INDEX so agents do not pay for it |
| `graph.json` | `brain.mjs build` | machine-readable nodes/edges |
| `tokens.json` | `tokens.mjs` | sizes and budgets |
| `session.txt` | `install-hooks.mjs` (then hand-edited) | text the SessionStart hooks print |

## Node format

Frontmatter keys (strict): `id` (= file name), `title`, `module` (key of `modules` in config), `prefix` (unique, matches `prefixPattern`), `depends_on[]`, `emits[]`, `code[]`, `tests[]`, `spec[]`, optional `verified: <sha>`. Sections: Rules, Integrations, Divergences and open questions (optional), History (names from `sections` in config). See `templates/node.md` and `templates/example-node.md`.

- Rule line, one line only, anchor after the last arrow (an active rule without anchor is an error): ``- **PFX-NNN** text → `path#symbol` ``. Ids are never reused; removed: `- ~~PFX-NNN~~ (removed on YYYY-MM-DD: reason)`.
- Anchors point to `path#symbol`, not lines. `anchorMode`: `"substring"` (default, the symbol text is in the file), `"word"` (word boundaries), `"declared"` (the file declares the symbol). A `#symbol` on a folder is an error.
- Integrations mirror the frontmatter both ways: one `- → target` per `depends_on`, one `- ⇢ target` per `emits`.
- History keeps the 5 latest entries; older ones live in git and the ledger. Cite the ledger entry id (`F12-003`).
- Write rules in testable form, and name the test after the rule (`[PFX-NNN] ...`): `where` and `check` link rule and test.
- Budget: 2105 estimated tokens per node (about 4400 characters; `budgets.node`); over it, split the node.

## A node is a hint; the code wins

A node can lag behind the code. Before relying on a rule, confirm it at its anchor. `brain.mjs stale` lists the nodes whose mapped code changed since the node was last confirmed (`verified: <sha>` when set, else the last commit of the node file). When code and node disagree: fix the node, or record the gap under Divergences and open a ledger `decision` entry when someone must choose which one changes.

Divergences are for gaps between spec and code and for open questions about a rule. **Roadmap and pending work go to the ledger**, not here: above `budgets.divergences` items (default 5) `check` warns `DIVERGENCES_OVER_BUDGET`.

## Coupling: what counts as updating the node

Changed code that a node maps (`code`, `tests`, anchor paths) requires, in the same commit (hook, `check --staged`) or range (`check --since`), a **real edit**: the Rules or History section of the node must differ. Touching only the frontmatter or the wording elsewhere does not count. When no rule changed, the commit carries a waiver trailer on its own line: `Brain: n/a (node-id)`, or bare `Brain: n/a` for every node. The trailer covers only the files of the commit that carries it; uncommitted changes are never waived. Grammar: `contract.md`.

`check` also flags **domain orphans**: changed files under `domainPaths` that match no node (a new rule without a node). Warning in plain check and in the hook; **error with `--phase`** unless the commit has the bare trailer.

## Reading order for agents

1. `brain.mjs where <file>` before editing a file: nodes, rules anchored there, tests that cite each rule.
2. `INDEX.md`, then `brain.mjs impact <id>`: the node whole (rules and divergences), then neighbours in the order depends_on, emits, dependents, emitters, each with its divergence count. Put shared nodes that everything depends on in `impact.hubs` so they do not fill every answer.
3. The spec section in `spec[]` only when the intent is needed.

`brain.mjs touched --since <ref>` maps changed files to nodes for the judge and the phase summary.
