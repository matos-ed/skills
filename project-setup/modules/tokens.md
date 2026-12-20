# Token budgets and measurement

Measure before claiming savings.

## Static (`tokens.mjs`)

Estimate = `ceil(chars / charsPerToken)` (default 3.4). It covers config `budgets.files`, INDEX, every node, every phase file, and the files in the scenarios.

- **Budgets**: `node` 1300, `index` 2000, plus per-file limits such as `CLAUDE.md` 2500 and `STATUS.md` 1500. `tokens.mjs --check` only checks budgets (does not write `tokens.json`) and exits 1 on a breach; the gate's `@tokens` step uses it.
- **Scenarios**: `tokens.typical` (what a task loads: CLAUDE.md, INDEX, `@largestNodes:2`, STATUS, `@largestPhase`) vs `tokens.naive` (CLAUDE.md + whole spec + roadmap) gives `{typical, naive, savingPct}` in `tokens.json`.
- It is an estimate of size, not of cost: it says nothing about whether the agent answers correctly.

## Agent probes (method from `agent-cost-audit`)

Use only to validate a claim like "the brain is cheaper than the spec". Measure per-spawn floor first (a trivial worker, about 27K in the reference runs) so you know the noise.

1. **Questions with an answer key.** Pick fixed questions whose answer exists in BOTH the spec and the node, and cite the equivalent spec passage in the key. Facts only in the node (divergences) are excluded from the cost comparison.
2. **Arms**: (a) read the whole spec, (b) selective search of the spec (grep + partial reads), (c) INDEX + `impact`.
3. **One fresh subagent per probe**, same model for every probe, same questions, nothing carried between probes.
4. **At least 2 probes per arm** to get a noise floor; record `subagent_tokens` and correct answers per probe.
5. **Wrong answers do not count**: a cheaper arm that answers wrong saved nothing. A difference inside the noise floor is inconclusive.
6. Report per arm: tokens (both probes), correct/total, noise floor, verdict.

## Gate output

Compare tokens of streamed output vs summary on a failing and a passing gate; the summary is the main saving at the gate. Also keep AGENTS.md/CLAUDE.md and the INDEX stable at the top (no timestamps or counters) so prompt caches stay valid; keep node edits in the same commit as the rule change, and avoid cosmetic churn in INDEX/AGENTS.md.
