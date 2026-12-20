# Brain

The brain holds business rules **as the code behaves today**, as a graph. Agents read `INDEX.md`, then load only the nodes a task touches (`brain.mjs impact <id>`), instead of the whole spec. Spec = intent; brain = rules in force; ledger = where each phase stands.

## Files

| File | Origin | Use |
|---|---|---|
| `nodes/<id>.md` | hand-written | source of truth, one per node |
| `INDEX.md` | `brain.mjs build` | table + mermaid graph; read first |
| `graph.json` | `brain.mjs build` | machine-readable nodes/edges |
| `tokens.json` | `tokens.mjs` | sizes and budgets |

## Node format

Frontmatter keys (strict): `id` (= file name), `title`, `module` (key of `modules` in config), `prefix` (unique, matches `prefixPattern`), `depends_on[]`, `emits[]`, `code[]`, `tests[]`, `spec[]`. Sections: Rules, Integrations, Divergences and open questions (optional), History (names from `sections` in config). See `templates/node.md` and `templates/example-node.md`.

- Rule line, one line only, anchor after the last arrow (active rule without anchor is an error):

  ```
  - **PFX-NNN** text → `path#symbol`
  ```

   IDs are never reused; removed: `- ~~PFX-NNN~~ (removed on YYYY-MM-DD: reason)`.
- Anchors point to `path#symbol`, not lines. `anchorMode: "substring"` (default) only needs the symbol text in the file; `"word"` needs word boundaries. A `#symbol` on a folder is an error.
- Integrations mirror the frontmatter both ways: one `- → target` per `depends_on`, one `- ⇢ target` per `emits`.
- History keeps the 5 latest entries; older ones live in git and the ledger. Cite the ledger entry id (`F12-003`) and ADR when one exists.
- Write rules in testable form. EARS ("WHEN ... THE SYSTEM SHALL ...") works well but is optional.
- Budget: 1300 estimated tokens per node (config `budgets.node`); over it, split the node.
- Divergences: spec and code disagree -> the brain describes the code and records the gap; which one changes becomes a ledger `decision` entry.

## Update protocol

A change that alters a business rule updates the node **in the same commit**:

1. Change or add the rule (new ID for a new rule; strike the removed one).
2. Adjust `code`, `tests` and edges if the integration changed.
3. Add a History line citing the ledger entry.
4. `brain.mjs build` then `brain.mjs check`.

Refactors and test-only changes: put `Brain: n/a` (config `waiver`) in the commit message. The waiver covers **every node in the commit range** being checked, and the gate report records the range; use it only when no rule changed.

## What `check` enforces

Schema/parse errors, id/file mismatch, missing sections, wrong or duplicate prefix, rule without anchor, missing anchor path or symbol, unknown or self edges, frontmatter/integration mismatch, missing code/tests paths, History over 5, node over budget, INDEX/graph stale, INDEX over budget. Warning: dependency cycles.

`--since <ref>` adds coupling: a node is stale when a file in its `code`, `tests` or anchor paths changed and the node did not. It also flags **domain orphans**: changed files under `domainPaths` that match no node (new rule without a node). Warning in plain check; **error with `--phase`** unless waived. Empty or all-zeros ref is skipped with a notice; an unresolvable ref is an error.

## Agent reading rule

Read INDEX before the spec. `brain.mjs impact <id> [--depth 1] [--budget 3000]` prints the node, its neighbours and their active rules, and lists omitted ids; load the spec section from `spec[]` only when intent is needed. `brain.mjs touched --since <ref>` maps changed files to nodes for the judge and the phase summary.
