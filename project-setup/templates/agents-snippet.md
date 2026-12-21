## Business-rules brain and phase ledger

- **Before editing a file, run `node tools/project-setup/brain.mjs where <file>`**: it lists the brain nodes that cover it, the rules anchored there and the tests that cite each rule. No file in mind yet: read `docs/brain/INDEX.md` **before** the spec and load only the nodes the task touches (`brain.mjs impact <id>`).
- A node is a hint, not the truth: confirm the rule at its anchor (`path#symbol`). If code and node disagree, the code wins; fix the node or record the gap under its Divergences.
- A change that alters a business rule updates its node (`docs/brain/nodes/<id>.md`) **in the same commit** (rule line and a History line), then `brain.mjs build`, `brain.mjs check` and `git add docs/brain`. If mapped code changed and no rule did, add the trailer `Brain: n/a (<node-id>)` on its own line of the commit message. A git hook blocks commits that leave the brain behind; do not bypass it. Step by step: the `brain` skill.
- Never edit generated files (`INDEX.md`, `GRAPH.md`, `graph.json`, `tokens.json`).
- Work in phases (`docs/ledger/STATUS.md`). Per mini-task run only the touched file's test. At the end of a phase run `node tools/project-setup/gate.mjs --phase Fxx`, read the summary, fix, rerun.
- A phase is `done` only with the gate evidence pasted in its ledger entry and an independent judge verdict. The ledger log is append-only; entries stay short (3 lines of summary, 3 of evidence).
- Do not paste full test output into the conversation; use the gate summary and the tail of the failed step.
