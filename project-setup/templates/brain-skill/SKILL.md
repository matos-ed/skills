---
name: brain
description: Day-to-day protocol for the business-rules brain of {{project}} ({{brain}}) - find the nodes and rules that cover a file before changing behaviour, update the node in the same commit when a rule changes, use the "{{waiver}}" trailer when none did, and fix errors of the brain check or the commit hook. Use before editing behaviour in {{domainPaths}}, before committing, and when a commit is blocked; also for "mudar uma regra de negócio", "regra de negócio", "atualizar o brain", "brain check falhou", "commit bloqueado pelo brain".
---

# Brain

The brain (`{{brain}}/`) holds the business rules **as the code behaves today**: one node per area, edges between areas. This skill is the step by step; the full protocol is `{{brain}}/README.md`. The ledger (`{{ledger}}/`) holds where each phase stands, with proof.

## When to use

- A task that changes behaviour in {{domainPaths}}, or in any file a node maps.
- Before `git commit`: a git hook checks the commit and blocks it when the brain is left behind.
- Closing a phase.

Not needed for style, refactors without behaviour change, test-only or docs changes. When those touch mapped code, the commit carries the waiver trailer (below).

## Read (before changing)

1. `{{cmd.where}} <file>` for each file you will edit: the nodes that cover it, the rules anchored there and the tests that cite each rule. No file in mind yet: read `{{index}}` and pick the nodes.
2. `{{cmd.impact}} <id>`: the node whole (rules and divergences) plus the rules of its neighbours. Open the section in the node's `spec:` only when you need the original intent.
3. Go to the code through the anchors (`path#symbol`).
4. **A node is a hint; the code wins.** Confirm the rule at its anchor before relying on it. `{{cmd.stale}}` lists the nodes whose mapped code changed since they were last confirmed. Code and node disagree: fix the node, or record the gap under "{{sec.divergences}}" and open a `decision` entry in the ledger when someone has to choose which one changes.

## Update (a rule changed)

In the **same commit** as the code:

1. **New rule**: a new id with the node prefix (`ABC-010`). Ids are never reused.
2. **Changed rule**: keep the id, rewrite the line. One rule per line, anchor at the end: ``- **ABC-010** Rule text. → `path/to/file.ext#symbol` ``
3. **Removed rule**: struck through, with date and reason: `- ~~ABC-004~~ (removed on YYYY-MM-DD: reason)`.
4. Adjust `code:`, `tests:` and the edges when the integration changed: under "{{sec.integrations}}", one `→` line per `depends_on` and one `⇢` line per `emits`, matching the frontmatter.
5. "{{sec.history}}": one line `- YYYY-MM-DD · what changed (F02-007)` citing the ledger entry. Five lines at most: drop the oldest (git and the ledger keep it).
6. Name the test after the rule, `[ABC-010] ...`, so `where` and `check` link rule and test.
7. Confirmed every rule of the node against the code? Set `verified: <short sha of HEAD>` in the frontmatter.
8. Run `{{cmd.build}}` then `{{cmd.check}}`, and stage the node with the generated files: `git add {{brain}}`.

Never hand-edit the generated files (`INDEX.md`, `GRAPH.md`, `graph.json`, `tokens.json`). Roadmap and pending work belong in the ledger, not under "{{sec.divergences}}".

## Commit

- **A rule changed**: node and generated files staged with the code. Only a real edit to "{{sec.rules}}" or "{{sec.history}}" counts as updating the node.
- **No rule changed, mapped code did**: a trailer on its own line of the message, starting at column 0: `{{waiver}} (node-id, other-id)` for those nodes, or bare `{{waiver}}` for every node (avoid it). It covers only the files of the commit that carries it; the same words inside a sentence do not count.
- The git `commit-msg` hook runs the check on what the commit records and blocks with `x [CODE] file: message`. Fix and commit again; do not bypass it with `--no-verify`.
- The hook is not versioned (`core.hooksPath` lives in each clone's git config): every clone installs it once with `{{cmd.installHooks}} --apply`. In a clone without it nothing checks the commit locally; only CI does.
- By hand: `{{cmd.check}} --staged --message-file <file>` (`--amend` compares with HEAD~1), or `{{cmd.check}} --since <ref>` for commits already made (what CI runs).
- `--staged` reads the nodes and generated files from the git index. "stage the brain files" in an error means you rebuilt but did not `git add {{brain}}`.
- Outside the hook, covered by CI with `--since`: merge, cherry-pick, revert, rebase, `git am` and `--no-verify`. An `--amend` is checked only for what it adds to the commit.

## Close a phase

A phase is done only with the output of `{{cmd.gate}} --phase Fxx` pasted in its ledger file, every criterion citing its evidence entry, and `STATUS.md` updated in the same commit. Details: `{{ledger}}/README.md`.

## Errors

Every error carries a code in brackets. Look it up in `modules/errors.md` (cause and fix per code).

<!-- brain skill v{{version}}, generated by project-setup for {{project}}. Do not edit this copy: change the template in the project-setup skill and reinstall. MANIFEST.json holds the version and the file hashes. -->
