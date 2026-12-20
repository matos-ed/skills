# Brain - business rules

The brain holds **the business rules as the code behaves today**, as a graph: each node is an area, each edge an integration between areas. It lets people and AI agents understand a rule without reading the whole spec, and makes every rule change land in the same commit as the code.

| Document | Answers |
|---|---|
| Spec | How the system was **designed** (intent). |
| **Brain** (this) | Which rules **hold today** and how areas connect. |
| [Ledger](../ledger/STATUS.md) | **Where each phase is** and the proof of each step. |

## Files

| File | Origin | Use |
|---|---|---|
| `nodes/<id>.md` | hand-written | **Source of truth.** One file per node. |
| `INDEX.md` | generated (`brain:build`) | Table of nodes and the graph. Read first. |
| `graph.json` | generated (`brain:build`) | Nodes, rules, edges for tools. |
| `tokens.json` | generated (`tokens`) | Size of each document and the budgets. |

Never edit generated files: change the node and rebuild.

## How to read (progressive disclosure)

1. Read `INDEX.md` (small on purpose).
2. Load **only** the nodes the task touches and their direct neighbours: `node tools/project-setup/brain.mjs impact <id>`.
3. Go to the spec section in the node's `spec:` field only when you need the original intent.

## Node format

See `templates` in the skill (`node.md`). Frontmatter: `id`, `title`, `module`, `prefix`, `depends_on`, `emits`, `code`, `tests`, `spec`. Sections: Rules, Integrations, Divergences and open questions, History.

- Rule IDs use the node prefix and are never reused. A removed rule is struck through with date and reason.
- One rule per line, anchor at the end: `` `path#symbol` ``. An active rule without an anchor fails the check.
- Integrations mirror the frontmatter: one `→` per `depends_on`, one `⇢` per `emits`.
- History keeps the 5 latest changes; the rest is in git and the ledger.
- Budget: 1300 estimated tokens per node; if over, split the node.

## When to update

Any change that **alters a business rule** updates the node **in the same commit**: change the rule (new ID for new rules), adjust `code`/`tests`/edges, add a History line citing the ledger entry, then run `brain:build` and `brain:check`.

`brain:check --since <ref>` fails when a file listed in a node's `code`/`tests` (or cited in a rule anchor) changed and the node did not, and flags new files under `domainPaths` that match no node. If no rule changed (refactor, test tweak), write `Brain: n/a` in the commit message; the waiver covers every node in the range, so use it only when no rule changed.

Spec and code disagree? The brain describes the code and records the gap under Divergences; deciding which one changes is a `decision` entry in the ledger.

## End of each phase

`gate` runs `brain:check` with the tests. The closing ledger entry lists the brain nodes that changed.
