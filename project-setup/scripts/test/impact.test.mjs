// project-setup v0.4.0
import assert from 'node:assert/strict';
import { after, test } from 'node:test';
import { runCheck } from '../lib/check.mjs';
import { loadConfig } from '../lib/config.mjs';
import { impact } from '../lib/graph.mjs';
import { loadNodes } from '../lib/node.mjs';
import { cleanup, cli, CONFIG, makeRepo, warnCodes } from './fixtures/brain-helpers.mjs';

after(cleanup);

// hub <- a -> b, a ⇢ c, d -> a, e ⇢ a, b -> far
const rule = (p, f) => [`- **${p}-001** Rule of ${p}. → \`${f}\``];
const GRAPH = [
  { id: 'a', prefix: 'AAA', depends_on: ['hub', 'b'], emits: ['c'], code: ['src/a.js'], rules: rule('AAA', 'src/a.js'), divergences: ['- Spec says X, code does Y (AAA-001).', '- Open: who owns retries?'] },
  { id: 'b', prefix: 'BBB', depends_on: ['far'], code: ['src/a.js'], rules: rule('BBB', 'src/a.js'), divergences: ['- One gap.'] },
  { id: 'c', prefix: 'CCC', code: ['src/a.js'], rules: rule('CCC', 'src/a.js') },
  { id: 'd', prefix: 'DDD', depends_on: ['a'], code: ['src/a.js'], rules: rule('DDD', 'src/a.js') },
  { id: 'e', prefix: 'EEE', emits: ['a'], code: ['src/a.js'], rules: rule('EEE', 'src/a.js') },
  { id: 'far', prefix: 'FAR', code: ['src/a.js'], rules: rule('FAR', 'src/a.js') },
  { id: 'hub', module: 'infra', prefix: 'HUB', code: ['src/a.js'], rules: rule('HUB', 'src/a.js') },
];
const repo = (config = CONFIG) => makeRepo({ nodes: GRAPH, files: { 'src/a.js': 'x\n' }, config });
const load = (root) => {
  const cfg = loadConfig(root);
  return [loadNodes(root, cfg).nodes, cfg];
};

test('impact order: depends_on, then emits, then reverse edges; ties by id', () => {
  const [nodes, cfg] = load(repo());
  const r = impact(nodes, cfg, 'a', { depth: 1 });
  assert.deepEqual(r.blocks.map((b) => [b.id, b.via]), [['a', 'self'], ['b', 'depends_on'], ['hub', 'depends_on'], ['c', 'emits'], ['d', 'dependent'], ['e', 'emitter']]);
  const d2 = impact(nodes, cfg, 'a', { depth: 2 });
  assert.deepEqual(d2.blocks.map((b) => [b.id, b.depth]).at(-1), ['far', 2]);
});

test('impact: the default budget is 10200 characters in the ratio in use', () => {
  const long = 'x'.repeat(2000);
  const nodes = ['b', 'c', 'd', 'e', 'f', 'g'].map((id) => ({ id, prefix: id.toUpperCase().repeat(3), code: ['src/a.js'], rules: [`- **${id.toUpperCase().repeat(3)}-001** ${long}. → \`src/a.js\``] }));
  const a = { id: 'a', prefix: 'AAA', depends_on: nodes.map((n) => n.id), code: ['src/a.js'], rules: rule('AAA', 'src/a.js') };
  const at = (charsPerToken) => {
    const [n, cfg] = load(makeRepo({ nodes: [a, ...nodes], files: { 'src/a.js': 'x\n' }, config: { ...CONFIG, budgets: { charsPerToken } } }));
    const fixed = impact(n, cfg, 'a', { budget: Math.round(10200 / charsPerToken) });
    assert.ok(fixed.omitted.length > 0 && fixed.blocks.length > 1, 'the budget must cut something');
    assert.deepEqual(impact(n, cfg, 'a').omitted, fixed.omitted);
    return fixed.omitted;
  };
  assert.deepEqual(at(2.1), at(3.4));
});

test('impact: the target is whole (rules + divergences); neighbours carry the divergence count', () => {
  const [nodes, cfg] = load(repo());
  const r = impact(nodes, cfg, 'a');
  const target = r.blocks[0];
  assert.match(target.text, /^a — a \(sales\)\n {2}\*\*AAA-001\*\*/);
  assert.match(target.text, /Divergences and open questions \(2\):\n {4}- Spec says X, code does Y \(AAA-001\)\.\n {4}- Open: who owns retries\?/);
  assert.equal(target.divergences, 2);
  const b = r.blocks.find((x) => x.id === 'b');
  assert.match(b.text, /^b — b \(sales\) · 1 divergence\(s\), see docs\/brain\/nodes\/b\.md\n/);
  assert.doesNotMatch(b.text, /One gap/);
  assert.doesNotMatch(r.blocks.find((x) => x.id === 'c').text, /divergence/);
  // the target is never omitted, even over budget
  const tight = impact(nodes, cfg, 'a', { budget: 1 });
  assert.deepEqual(tight.blocks.map((x) => x.id), ['a']);
  assert.deepEqual(tight.omitted, ['b', 'hub', 'c', 'd', 'e']);
});

test('impact: hubs are excluded and not walked through; the target itself is never excluded', () => {
  const [nodes, cfg] = load(repo());
  const r = impact(nodes, cfg, 'a', { depth: 2, exclude: ['hub', 'b'] });
  assert.deepEqual(r.excluded, ['b', 'hub']);
  assert.deepEqual(r.blocks.map((x) => x.id), ['a', 'c', 'd', 'e'], 'far is only reachable through b');
  assert.deepEqual(impact(nodes, cfg, 'hub', { exclude: ['hub'] }).blocks.map((x) => x.id), ['hub', 'a']);
});

test('CLI impact: config impact.hubs, --exclude, --include-hubs, --json', () => {
  const root = repo({ ...CONFIG, impact: { hubs: ['hub'] } });
  const t = cli(root, 'impact', 'a');
  assert.equal(t.code, 0);
  assert.doesNotMatch(t.out, /^hub — /m);
  assert.match(t.out, /excluded \(hubs\): hub/);
  assert.match(cli(root, 'impact', 'a', '--include-hubs').out, /^hub — /m);
  const j = JSON.parse(cli(root, 'impact', 'a', '--exclude', 'b,c', '--exclude', 'd', '--json').out);
  assert.deepEqual(j.excluded, ['b', 'c', 'd', 'hub']);
  assert.deepEqual(j.nodes.map((n) => n.id), ['a', 'e']);
  assert.equal(j.nodes[0].divergences, 2);
});

test('DIVERGENCES_OVER_BUDGET: warning above budgets.divergences', () => {
  const root = repo({ ...CONFIG, budgets: { divergences: 1 } });
  const r = runCheck(root, loadConfig(root));
  assert.equal(r.ok, true);
  assert.deepEqual(warnCodes(r), ['DIVERGENCES_OVER_BUDGET']);
  assert.match(r.warnings[0].node, /nodes\/a\.md$/);
  assert.match(r.warnings[0].message, /2 items \(budget 1\).*ledger/);
  assert.deepEqual(warnCodes(runCheck(repo(), loadConfig(repo()))), []);
});

test('impact prints the target divergences in full, continuation lines included', () => {
  const divergences = [
    '- Spec says X, code does Y (AAA-001):',
    '  the spec text is in section 4.2',
    '  and was never updated.',
    '  - nested: affects retries',
    '',
    '  A second paragraph of the same item.',
    '- Open: who owns retries?',
    'lazy continuation without indentation',
    '',
    'A loose paragraph that belongs to no item.',
    '- Third item.',
  ];
  const root = makeRepo({ nodes: GRAPH.map((n) => (n.id === 'a' ? { ...n, divergences } : n)), files: { 'src/a.js': 'x\n' } });
  const [nodes, cfg] = load(root);
  const a = nodes.find((n) => n.frontmatter.id === 'a');
  assert.equal(a.divergences.length, 3, 'items, not lines');
  assert.deepEqual(a.divergences[0].more, ['  the spec text is in section 4.2', '  and was never updated.', '  - nested: affects retries', '  A second paragraph of the same item.']);
  assert.deepEqual(a.divergences[1].more, ['lazy continuation without indentation']);
  assert.deepEqual(a.divergences[2].more, []);
  const text = impact(nodes, cfg, 'a').blocks[0].text;
  assert.ok(text.includes([
    '  Divergences and open questions (3):',
    '    - Spec says X, code does Y (AAA-001):',
    '      the spec text is in section 4.2',
    '      and was never updated.',
    '      - nested: affects retries',
    '      A second paragraph of the same item.',
    '    - Open: who owns retries?',
    '      lazy continuation without indentation',
    '    - Third item.',
  ].join('\n')), text);
  assert.doesNotMatch(text, /loose paragraph/);
  assert.equal(impact(nodes, cfg, 'a').blocks[0].divergences, 3);
  // a neighbour still shows only the count
  assert.match(impact(nodes, cfg, 'd').blocks.find((b) => b.id === 'a').text, /^a — a \(sales\) · 3 divergence\(s\), see docs\/brain\/nodes\/a\.md\n/);
});
