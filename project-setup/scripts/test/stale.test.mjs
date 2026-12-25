// project-setup v0.4.0
import assert from 'node:assert/strict';
import { after, test } from 'node:test';
import { runCheck } from '../lib/check.mjs';
import { loadConfig } from '../lib/config.mjs';
import { loadNodes } from '../lib/node.mjs';
import { staleReport } from '../lib/stale.mjs';
import { cleanup, cli, codes, commit, git, makeRepo, NODES, rebuild, withNode, write, writeNode } from './fixtures/brain-helpers.mjs';

after(cleanup);

const report = (root) => {
  const cfg = loadConfig(root);
  return Object.fromEntries(staleReport(root, loadNodes(root, cfg).nodes).map((r) => [r.node, r]));
};

test('stale without `verified`: compares with the last commit of the node', () => {
  const root = makeRepo();
  assert.deepEqual(Object.values(report(root)).filter((r) => r.stale), []);
  write(root, 'src/orders.js', 'export function createOrder() { return 1; }\nexport const total = 1;\n');
  commit(root, 'change orders code');
  let r = report(root);
  assert.equal(r.orders.stale, true);
  assert.equal(r.orders.baselineKind, 'last-commit');
  assert.deepEqual(r.orders.files, ['src/orders.js']);
  assert.equal(r.catalog.stale, false);
  // a commit that touches the node moves the baseline
  writeNode(root, { ...NODES[0], history: ['- 2026-02-01 · reviewed', '- 2026-01-01 · created'] });
  commit(root, 'update node');
  assert.equal(report(root).orders.stale, false);
  // uncommitted and untracked mapped files count too
  write(root, 'src/catalog/extra.js', 'x\n');
  r = report(root);
  assert.equal(r.catalog.stale, true);
  assert.deepEqual(r.catalog.files, ['src/catalog/extra.js']);
});

test('stale with `verified: <sha>`: the sha is the baseline, even after later node commits', () => {
  const root = makeRepo();
  const base = git(root, 'rev-parse', '--short', 'HEAD');
  write(root, 'src/orders.js', 'export function createOrder() { return 2; }\nexport const total = 1;\n');
  commit(root, 'code');
  writeNode(root, { ...NODES[0], verified: base });
  commit(root, 'node says: verified at base');
  let r = report(root);
  assert.equal(r.orders.baselineKind, 'verified');
  assert.equal(r.orders.stale, true, 'code changed after the verified sha');
  writeNode(root, { ...NODES[0], verified: git(root, 'rev-parse', '--short', 'HEAD') });
  r = report(root);
  assert.equal(r.orders.stale, false);
});

test('unreachable `verified` is stale with a reason; malformed `verified` is a SCHEMA error', () => {
  const root = makeRepo({ nodes: withNode('orders', { verified: 'deadbeefdeadbeef' }) });
  const r = report(root);
  assert.equal(r.orders.stale, true);
  assert.match(r.orders.reason, /not in this repo/);
  assert.equal(runCheck(root, loadConfig(root)).ok, true, 'check does not fail on an unreachable sha');
  writeNode(root, { ...NODES[0], verified: 'not-a-sha' });
  rebuild(root);
  const bad = runCheck(root, loadConfig(root));
  assert.ok(codes(bad).includes('SCHEMA'));
  assert.match(bad.errors.find((e) => e.code === 'SCHEMA').message, /verified/);
});

test('CLI stale: text, ids filter, --json, never-committed node', () => {
  const root = makeRepo();
  write(root, 'src/mailer.js', 'export function send() { return 1; }\n');
  writeNode(root, { id: 'fresh', prefix: 'FRE', code: ['src/mailer.js'] });
  rebuild(root);
  const t = cli(root, 'stale');
  assert.equal(t.code, 0);
  assert.match(t.out, /! mailer — mapped code changed since the last node commit [0-9a-f]{7}: src\/mailer\.js/);
  assert.match(t.out, /i fresh — node was never committed/);
  assert.match(t.out, /stale: 1 of 4 node\(s\)/);
  const j = JSON.parse(cli(root, 'stale', 'mailer', 'orders', '--json').out);
  assert.deepEqual(j.stale, ['mailer']);
  assert.deepEqual(j.nodes.map((n) => n.node).sort(), ['mailer', 'orders']);
  assert.equal(cli(root, 'stale', 'nope').code, 2);
});
