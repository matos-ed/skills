## Business-rules brain and phase ledger

- Read `docs/brain/INDEX.md` **before** the spec. Load only the nodes the task touches: `node tools/project-setup/brain.mjs impact <id>`. Open a spec section only when intent is needed.
- A change that alters a business rule updates its node (`docs/brain/nodes/<id>.md`) **in the same commit**, then `brain:build` and `brain:check`. If no rule changed, put `Brain: n/a` in the commit message.
- Never edit generated files (`INDEX.md`, `graph.json`, `tokens.json`).
- Work in phases (`docs/ledger/STATUS.md`). Per mini-task run only the touched file's test. At the end of a phase run `node tools/project-setup/gate.mjs --phase Fxx`, read the summary, fix, rerun.
- A phase is `done` only with the gate evidence pasted in its ledger entry and an independent judge verdict (`julgador`). The ledger log is append-only.
- Do not paste full test output into the conversation; use the gate summary and the tail of the failed step.
