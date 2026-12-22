# Brain - business rules

The brain holds **the business rules as the code behaves today**, as a graph: each node is an area, each edge an integration between areas. It lets people and AI agents understand a rule without reading the whole spec, and makes every rule change land in the same commit as the code.

| Document | Answers |
|---|---|
| Spec | How the system was **designed** (intent). |
| **Brain** (this) | Which rules **hold today** and how areas connect. |
| [Ledger](../ledger/STATUS.md) | **Where each phase is**, what is pending, and the proof of each step. |

This file is the protocol. The `brain` skill (`.claude/skills/brain/`, `.agents/skills/brain/`) is the same protocol as a step by step, with the error table.

## Files

| File | Origin | Use |
|---|---|---|
| `nodes/<id>.md` | hand-written | **Source of truth.** One file per node. |
| `INDEX.md` | generated (`brain build`) | Table of nodes. Read first. |
| `GRAPH.md` | generated (`brain build`) | Diagram of the edges (when `index.mermaid` is `overview`). |
| `graph.json` | generated (`brain build`) | Nodes, rules, edges for tools. |
| `tokens.json` | generated (`tokens`) | Size of each document and the budgets. |
| `session.txt` | hand-written | Text printed at the start of each agent session. Keep it short. |
| `brain.config.json` | hand-written | Modules, paths, commands, budgets. |

Never edit generated files: change the node and rebuild.

## Commands

`brain <cmd>` below = `node tools/project-setup/brain.mjs <cmd>` (or the project's alias, see `commands` in the config; without Node on PATH: `sh tools/project-setup/bin/brain <cmd>`).

| Command | Use |
|---|---|
| `brain where <file>` | Nodes that cover a file, rules anchored there, tests that cite each rule |
| `brain impact <id>` | The node whole plus the rules of its neighbours |
| `brain stale` | Nodes whose mapped code changed since they were last confirmed |
| `brain build` / `brain check` | Regenerate INDEX/GRAPH/graph.json; validate everything |
| `brain check --since <ref>` | Also: did code change without its node? (CI, gate) |
| `brain check --staged --message-file <file>` | The same for the commit being made (what the git hook runs) |

## How to read (progressive disclosure)

1. Editing a file: `brain where <file>`. Otherwise read `INDEX.md` (small on purpose).
2. Load **only** the nodes the task touches and their direct neighbours: `brain impact <id>`.
3. Go to the spec section in the node's `spec:` field only when you need the original intent.
4. **A node is a hint; the code wins.** Confirm a rule at its anchor before relying on it. If they disagree, fix the node, or record the gap under Divergences and open a `decision` entry in the ledger.

## Node format

Model: `nodes/` already in this folder, or `templates/node.md` in the project-setup skill. Frontmatter: `id`, `title`, `module`, `prefix`, `depends_on`, `emits`, `code`, `tests`, `spec`, optional `verified`. Sections: Rules, Integrations, Divergences and open questions, History.

- Rule ids use the node prefix and are never reused. A removed rule is struck through with date and reason.
- One rule per line, anchor at the end: `` `path#symbol` ``. An active rule without an anchor fails the check.
- Name the test after the rule: `[ABC-001] ...`.
- Integrations mirror the frontmatter: one `→` per `depends_on`, one `⇢` per `emits`.
- History keeps the 5 latest changes; the rest is in git and the ledger.
- `verified: <short sha>`: the commit at which every rule of the node was last confirmed against the code (`brain stale` uses it).
- Budget: 2105 estimated tokens per node (about 4400 characters); if over, split the node.
- Divergences are gaps between spec and code and open questions about a rule. Roadmap and pending work go to the ledger.

## When to update

Any change that **alters a business rule** updates the node **in the same commit**: change the rule (new id for new rules), adjust `code`/`tests`/edges, add a History line citing the ledger entry, run `brain build` and `brain check`, and stage `docs/brain` with the code.

Mapped code changed and no rule did (refactor, test tweak)? Add a trailer on its own line of the commit message:

```
Brain: n/a (node-id, other-id)
```

Bare `Brain: n/a` covers every node (avoid it). The trailer covers only the files of the commit that carries it; the same words inside a sentence do not count; uncommitted changes are never waived. Only a real edit to Rules or History counts as updating a node.

## What enforces it

- The git `commit-msg` hook checks every `git commit` (also `-a` and `commit <paths>`) and blocks with `x [CODE] file: message`. Each clone installs it once: `node tools/project-setup/install-hooks.mjs --apply`.
- CI runs `brain check --since <base>` and is the final net: merges, cherry-picks, reverts, rebases and `--no-verify` are not seen by the hook.
- The phase gate runs `brain check --since <Base> --phase`: there, a changed file under the domain paths that belongs to no node is an error.

## End of each phase

`gate` runs `brain check` with the tests. The closing ledger entry lists the brain nodes that changed.
