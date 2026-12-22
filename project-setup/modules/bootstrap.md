# Bootstrap the brain from an existing spec/code

Use when the project already has a spec, roadmap or code with rules nobody wrote down as nodes.

1. **Plan the modules** - list modules (bounded areas) and a 3-letter prefix per node. Put them in `brain.config.json` (`modules`, `domainPaths`). Done when: every part of `domainPaths` belongs to some module.
2. **Extract in parallel** - one subagent per module, no shared files, each writing only `docs/brain/nodes/<id>.md` for its module. Give each: `templates/node.md`, `templates/example-node.md`, its spec sections and code paths, the rule "describe what the code does today; record spec/code gaps under Divergences; one rule per line with an anchor `path#symbol`; <= 2105 tokens per node (about 4400 characters); do not invent edges to nodes you cannot see, list them as `depends_on` candidates in your report". Brief and model per `parallel-harness/modules/worker-briefs.md` (if installed).
3. **Link edges** - one pass (you or one subagent) reads all frontmatters, resolves `depends_on`/`emits`, and writes the matching `Integrations` lines. Done when: `brain.mjs check` has no edge errors.
4. **Build and check** - `brain.mjs build`, `brain.mjs check`; fix anchors, budgets and orphans. Split nodes over budget.
5. **Verify against sources** - invoke `julgador` with the spec sections and code as sources, asking: are rules faithful to the code, are there invented rules, missing important rules, wrong anchors? Fix and recheck. Done when: verdict is APROVADO or reservations are addressed.
6. **Log** - ledger `audit` entry for the bootstrap with the commit sha; History line `created from spec and code (<sha>)` in each node.

Keep invented examples out of real nodes; real nodes carry only the project's own rules.
