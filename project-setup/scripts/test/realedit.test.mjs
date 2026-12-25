// project-setup v0.4.1
// A node only counts as updated when Rules or History really changed.
import assert from 'node:assert/strict';
import { after, test } from 'node:test';
import { runCheck } from '../lib/check.mjs';
import { loadConfig } from '../lib/config.mjs';
import { loadNodes, reallyUpdated } from '../lib/node.mjs';
import { cleanup, codes, commit, git, makeRepo, nodeMd, NODES, rebuild, write, writeNode } from './fixtures/brain-helpers.mjs';

after(cleanup);

const O = NODES[0];
const touchOrders = (root) => write(root, 'src/orders.js', 'export function createOrder() { return 9; }\nexport const total = 1;\n');
const since = (root, base) => runCheck(root, loadConfig(root), { since: base });

test('reallyUpdated: rules or history differ; frontmatter, title, integrations text and blank lines do not', () => {
  const root = makeRepo();
  const cfg = loadConfig(root);
  const base = nodeMd(O);
  const parsed = (text) => {
    write(root, 'docs/brain/nodes/orders.md', text);
    return loadNodes(root, cfg).nodes.find((n) => n.frontmatter.id === 'orders');
  };
  assert.equal(reallyUpdated(parsed(base), base, cfg), false);
  assert.equal(reallyUpdated(parsed(nodeMd({ ...O, title: 'Orders (typo fixed)' })), base, cfg), false);
  assert.equal(reallyUpdated(parsed(nodeMd({ ...O, tests: ['test/orders.test.js', 'src/mailer.js'] })), base, cfg), false);
  assert.equal(reallyUpdated(parsed(base.replace('## History\n', '## History\n\n\n')), base, cfg), false);
  assert.equal(reallyUpdated(parsed(base.replace('- → catalog', '- → catalog: reads prices')), base, cfg), false);
  assert.equal(reallyUpdated(parsed(nodeMd({ ...O, divergences: ['- spec says per line'] })), base, cfg), false);
  assert.equal(reallyUpdated(parsed(base.replace('at least one line', 'at least two lines')), base, cfg), true);
  assert.equal(reallyUpdated(parsed(nodeMd({ ...O, history: ['- 2026-03-01 · reviewed', '- 2026-01-01 · created'] })), base, cfg), true);
  assert.equal(reallyUpdated(parsed(base), null, cfg), true, 'a new node counts as updated');
});

test('--since: touching the node without changing Rules/History does not clear the coupling error', () => {
  const root = makeRepo();
  const base = git(root, 'rev-parse', 'HEAD');
  touchOrders(root);
  writeNode(root, { ...O, title: 'Orders (cosmetic)' });
  rebuild(root);
  commit(root, 'code + cosmetic node edit');
  const r = since(root, base);
  assert.deepEqual(codes(r), ['COUPLING_STALE']);
  assert.match(r.errors[0].message, /the node file changed, but not those sections/);
  writeNode(root, { ...O, title: 'Orders (cosmetic)', history: ['- 2026-03-01 · createOrder returns the id (F01-003)', '- 2026-01-01 · created'] });
  rebuild(root);
  commit(root, 'history line');
  assert.equal(since(root, base).ok, true);
});

test('--staged: same rule for the commit about to be made', () => {
  const root = makeRepo();
  touchOrders(root);
  writeNode(root, { ...O, title: 'Orders (cosmetic)' });
  rebuild(root);
  git(root, 'add', '-A');
  const staged = (m) => runCheck(root, loadConfig(root), { staged: { message: m } });
  assert.deepEqual(codes(staged('x')), ['COUPLING_STALE']);
  writeNode(root, { ...O, rules: [O.rules[0].replace('at least one line', 'one line or more'), O.rules[1]] });
  rebuild(root);
  git(root, 'add', '-A');
  assert.equal(staged('x').ok, true);
});
