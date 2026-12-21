---
id: <node-id>
title: <Title>
module: <key of modules in brain.config.json>
prefix: <ABC>
depends_on: []
emits: []
code: [<path/to/source.ext>]
tests: [<path/to/test.ext>]
spec: ['<section>']
# verified: <short sha>   (optional: commit at which every rule was last confirmed against the code)
---
## Rules

- **ABC-001** <One-line, testable rule.> → `<path/to/source.ext>#<symbol>`

## Integrations

- → <node-id>: <what is read or called>.
- ⇢ <node-id> (event <name>): <what is published>.

## Divergences and open questions

## History

- YYYY-MM-DD · created from spec and code (<sha>)
