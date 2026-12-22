# Brain check: errors by code

Output lines are `x [CODE] file: message` (error, blocks), `! [CODE] ...` (warning) and `i ...` (notice). Commands: build `{{cmd.build}}`, check `{{cmd.check}}`.

## Node content

| Code | Cause | Fix |
|---|---|---|
| `PARSE` | No frontmatter, or the frontmatter is not valid YAML. | Start the file with `--- ... ---`; the message has the line. |
| `SCHEMA` | Unknown or missing frontmatter key, bad `module`, `prefix`, `id` or `verified`. | Compare with the format in `{{brain}}/README.md`. |
| `ID_MISMATCH` | `id` differs from the file name. | Rename the file or the id. |
| `SECTION_MISSING` | "{{sec.rules}}", "{{sec.integrations}}" or "{{sec.history}}" is missing. | Add the `##` heading with that exact name. |
| `RULE_MALFORMED` | Rule line whose id is not `PFX-NNN` (3 digits) or with unbalanced `**`/`~~`. | `- **ABC-001** text → anchor` or `- ~~ABC-001~~ (removed on ...)`. |
| `RULE_PREFIX` | Rule id does not use the node prefix. | Use the prefix in the frontmatter. |
| `RULE_DUPLICATE` / `PREFIX_DUPLICATE` | The id or prefix exists in another node. | Next free number of the node; a unique prefix per node. |
| `RULE_NO_ANCHOR` | Active rule without an anchor. | End the line with `` → `path#symbol` `` (same line). |
| `ANCHOR_EMPTY_SYMBOL` | Anchor ends in `#`. | Add the symbol or drop the `#`. |
| `ANCHOR_MISSING_PATH` | The anchored file or folder does not exist. | File moved: point the anchor to the new path. |
| `ANCHOR_SYMBOL_ON_DIR` | `#symbol` on a folder. | Anchor a file, or the folder without a symbol. |
| `ANCHOR_SYMBOL_NOT_FOUND` | The symbol is not in the file (or not declared there, with `anchorMode: "declared"`). | Symbol renamed: use the new name. Then confirm the rule still holds. |
| `EDGE_SELF` / `EDGE_UNKNOWN` | `depends_on`/`emits` points to the node itself or to a node that does not exist. | Fix the id, or create the node (`<id>.md`). |
| `EDGE_NO_INTEGRATION` / `INTEGRATION_NO_EDGE` | Frontmatter edges and "{{sec.integrations}}" lines differ. | One `- → id` per `depends_on`, one `- ⇢ id` per `emits`, both ways. |
| `CODE_MISSING` / `TESTS_MISSING` | A path in `code:`/`tests:` does not exist. | Update the path. |
| `HISTORY_TOO_LONG` | More than 5 lines in "{{sec.history}}". | Keep the 5 latest. |
| `NODE_OVER_BUDGET` | The node is over the token budget. | Trim it or split it in two nodes. |
| `DIVERGENCES_OVER_BUDGET` (warning) | Too many items under "{{sec.divergences}}". | Move roadmap and pending work to the ledger; resolve or prune the rest. |
| `CYCLE` (warning) | Cycle in `depends_on`. | Check whether one edge should be `emits`. |

## Generated files

| Code | Cause | Fix |
|---|---|---|
| `GENERATED_MISSING` / `GENERATED_STALE` | INDEX, GRAPH or graph.json missing or older than the nodes. | `{{cmd.build}}`. In a commit: also `git add {{brain}}` ("stage the brain files"). |
| `INDEX_OVER_BUDGET` | The INDEX is over its token budget. | `index.mermaid: "overview"` in the config, or split by module. |

## Coupling (commit hook, `--staged`, `--since`)

| Code | Cause | Fix |
|---|---|---|
| `COUPLING_STALE` | Code a node maps changed and the node's "{{sec.rules}}"/"{{sec.history}}" did not. | Rule changed: update it and add a "{{sec.history}}" line. No rule changed: trailer `{{waiver}} (node-id)` on its own line of that commit's message. Uncommitted changes are never waived. Flagged on a merge commit (it edited the file or resolved a conflict in it): trailer on the merge commit itself, or rebase instead of merging. |
| `DOMAIN_ORPHAN` | A changed file under the domain paths belongs to no node (error at phase close). | Map it in a node's `code:` or an anchor; or bare `{{waiver}}` trailer in its commit. |
| `WAIVER_UNKNOWN_NODE` | The trailer names a node that does not exist. | Use the node id (the file name without `.md`). |
| `REF_INVALID` | `--since <ref>` is not in git. | Use a valid commit (shallow clone: `git fetch --unshallow`). |

## Skill copy

| Code | Cause | Fix |
|---|---|---|
| `SKILL_COPY_EDITED` (warning) | This skill copy was edited in place, or its `MANIFEST.json` is missing a file, is not valid JSON or has another shape. | Change the template in the `project-setup` skill and reinstall (`install-skill.mjs --apply`). |
| `SKILL_COPY_VERSION` (warning) | This copy is older than the scripts in the project. | Reinstall the skill copy. |
| `TOKENS_STALE` (warning) | The committed `tokens.json` no longer matches the files it measures. | Run the tokens command the message names and commit the file. |

## The hook did not check the commit

The hook blocks only when the check ran and found problems (`x [CODE] ...` lines and `brain:check failed`). In every other case the commit goes through with a warning and CI still checks it:

| Warning | Cause | Fix |
|---|---|---|
| "node not found, this commit was NOT checked" | Node is not on PATH for git, or `find-node.sh` is missing next to the hook (incomplete copy of the scripts). | See `find-node.sh` next to the hook for where it looks; recopy the scripts if it is missing. Run `{{cmd.check}} --staged --message-file <file>` by hand. |
| "the check could not run (exit 2)" | Usage or config error, e.g. an invalid `brain.config.json` (printed above as `error: ...`). | Fix the config and run `{{cmd.check}}`. |
| "the check could not run (exit 3)" or "(exit 1)" with a stack trace | `error: unexpected failure`: a bug in the scripts or a broken copy of them. | Recopy the scripts from the `project-setup` skill; report the stack. Do not work around it by editing the scripts in place. |

Exit codes of the scripts: 0 ok, 1 problems found, 2 usage or config error, 3 unexpected failure.
