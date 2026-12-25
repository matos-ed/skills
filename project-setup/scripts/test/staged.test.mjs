// project-setup v0.4.1
import assert from 'node:assert/strict';
import { after, test } from 'node:test';
import { runCheck } from '../lib/check.mjs';
import { loadConfig } from '../lib/config.mjs';
import { cleanup, cli, codes, commit, CONFIG, git, makeRepo, NODES, rebuild, warnCodes, write, writeNode } from './fixtures/brain-helpers.mjs';

after(cleanup);

const staged = (root, message = 'msg', amend = false) => runCheck(root, loadConfig(root), { staged: { message, amend } });
const touchOrders = (root, n) => write(root, 'src/orders.js', `export function createOrder() { return ${n}; }\nexport const total = 1;\n`);
const updateOrders = (root) => {
  writeNode(root, { ...NODES[0], history: ['- 2026-02-01 · ORD-001 revised (F01-002)', '- 2026-01-01 · created'] });
  rebuild(root);
};

test('--staged: mapped code without the node blocks; node + generated files staged pass', () => {
  const root = makeRepo();
  touchOrders(root, 1);
  git(root, 'add', 'src/orders.js');
  let r = staged(root);
  assert.deepEqual(r.errors.map((e) => [e.code, e.node]), [['COUPLING_STALE', 'docs/brain/nodes/orders.md']]);
  assert.match(r.errors[0].message, /in this commit/);
  updateOrders(root);
  git(root, 'add', 'docs/brain');
  r = staged(root);
  assert.deepEqual(r.errors, []);
});

test('--staged reads the index, not the worktree', () => {
  const root = makeRepo();
  touchOrders(root, 1);
  git(root, 'add', 'src/orders.js');
  updateOrders(root); // node and generated files updated in the worktree, NOT staged
  const r = staged(root);
  assert.deepEqual(codes(r), ['COUPLING_STALE']);
  assert.ok(r.notices.some((n) => /left out of it: .*docs\/brain\/nodes\/orders\.md/.test(n)));
  // node staged but INDEX/graph not: the generated files in the index are stale, with a stage hint
  git(root, 'add', 'docs/brain/nodes/orders.md');
  writeNode(root, { ...NODES[0], title: 'Orders!', history: ['- 2026-02-01 · ORD-001 revised (F01-002)', '- 2026-01-01 · created'] });
  rebuild(root); // INDEX rebuilt in the worktree, but only the node is staged
  git(root, 'add', 'docs/brain/nodes/orders.md');
  const r2 = staged(root);
  assert.ok(codes(r2).includes('GENERATED_STALE'));
  assert.match(r2.errors.find((e) => e.code === 'GENERATED_STALE').message, /stage the brain files: git add docs\/brain/);
  // code changed only in the worktree (not staged) is not part of the commit
  const root3 = makeRepo();
  touchOrders(root3, 1);
  assert.equal(staged(root3).ok, true);
});

test('--staged: the waiver is read from the message; prose and other nodes do not count', () => {
  const root = makeRepo();
  touchOrders(root, 1);
  git(root, 'add', '-A');
  assert.deepEqual(codes(staged(root, 'refactor: Brain: n/a since no rule changed')), ['COUPLING_STALE']);
  assert.deepEqual(codes(staged(root, 'refactor\n\nBrain: n/a (catalog)')), ['COUPLING_STALE']);
  const perNode = staged(root, 'refactor\n\nBrain: n/a (orders)');
  assert.equal(perNode.ok, true);
  assert.ok(perNode.notices.some((n) => /waived by the commit message: orders/.test(n)));
  assert.equal(staged(root, 'refactor\n\nBrain: n/a').ok, true);
  const unknown = staged(root, 'refactor\n\nBrain: n/a (orders, nope)');
  assert.deepEqual(codes(unknown), ['WAIVER_UNKNOWN_NODE']);
});

test('--staged --amend compares with HEAD~1; without it only the delta counts', () => {
  const root = makeRepo();
  touchOrders(root, 1);
  commit(root, 'code without node (hook bypassed)');
  // amending with nothing new staged: the delta is empty, the whole commit is not
  assert.equal(staged(root, 'x', false).ok, true);
  assert.deepEqual(codes(staged(root, 'x', true)), ['COUPLING_STALE']);
  assert.equal(staged(root, 'x\n\nBrain: n/a (orders)', true).ok, true);
});

test('--staged on the first commit skips coupling; domain orphans warn', () => {
  const root = makeRepo({ commit: false });
  git(root, 'add', '-A');
  const r = staged(root);
  assert.equal(r.ok, true);
  assert.ok(r.notices.some((n) => /first commit/.test(n)));
  const root2 = makeRepo();
  write(root2, 'src/new-area/x.js', 'x\n');
  git(root2, 'add', '-A');
  const o = staged(root2);
  assert.equal(o.ok, true);
  assert.deepEqual(warnCodes(o), ['DOMAIN_ORPHAN']);
  assert.deepEqual(warnCodes(staged(root2, 'x\n\nBrain: n/a')), []);
});

test('CLI check --staged: flags, message file, --quiet, exit codes', () => {
  const root = makeRepo();
  touchOrders(root, 1);
  git(root, 'add', '-A');
  write(root, '.git/MSG', 'refactor\n\n# Brain: n/a\n');
  const blocked = cli(root, 'check', '--staged', '--quiet', '--message-file', '.git/MSG');
  assert.equal(blocked.code, 1);
  assert.match(blocked.err, /\[COUPLING_STALE\]/);
  assert.equal(blocked.out, '', '--quiet prints no notices');
  write(root, '.git/MSG', 'refactor\n\nBrain: n/a (orders)\n');
  const ok = cli(root, 'check', '--staged', '--quiet', '--message-file', '.git/MSG');
  assert.deepEqual([ok.code, ok.out, ok.err], [0, '', '']);
  assert.equal(cli(root, 'check', '--staged', '--message', 'x\n\nBrain: n/a').code, 0);
  assert.equal(cli(root, 'check', '--amend').code, 2);
  assert.equal(cli(root, 'check', '--staged', '--since', 'HEAD').code, 2);
  assert.equal(cli(root, 'check', '--staged', '--message-file', 'missing.txt').code, 2);
  assert.equal(cli(root, 'check', '--staged', '--message', 'a', '--message-file', '.git/MSG').code, 2);
});

test('CLI check --staged reads brain.config.json from the index, like the nodes', () => {
  const root = makeRepo();
  const strict = JSON.stringify({ ...CONFIG, budgets: { node: 1 } }, null, 2); // every node over budget
  // changed in the worktree only: the commit still records the old config, so it passes
  write(root, 'docs/brain/brain.config.json', strict);
  assert.equal(cli(root, 'check').code, 1, 'the plain check reads the worktree');
  const worktreeOnly = cli(root, 'check', '--staged', '--message', 'x');
  assert.equal(worktreeOnly.code, 0, worktreeOnly.err);
  assert.match(worktreeOnly.out, /left out of it: docs\/brain\/brain\.config\.json/);
  // staged: now the commit records the strict config and the check uses it
  git(root, 'add', 'docs/brain/brain.config.json');
  const stagedCfg = cli(root, 'check', '--staged', '--message', 'x');
  assert.equal(stagedCfg.code, 1);
  assert.match(stagedCfg.err, /\[NODE_OVER_BUDGET\]/);
  // staged strict config, worktree back to the old one: still the index that counts
  write(root, 'docs/brain/brain.config.json', JSON.stringify(CONFIG, null, 2));
  assert.equal(cli(root, 'check').code, 0);
  assert.equal(cli(root, 'check', '--staged', '--message', 'x').code, 1);
  // an invalid config in the index is a config error (exit 2), not a finding
  write(root, 'docs/brain/brain.config.json', '{ not json');
  git(root, 'add', 'docs/brain/brain.config.json');
  const bad = cli(root, 'check', '--staged', '--message', 'x');
  assert.equal(bad.code, 2);
  assert.match(bad.err, /config is not valid JSON \(docs\/brain\/brain\.config\.json \(git index\)\)/);
  // config not tracked at all: the worktree copy is used, with a notice
  const fresh = makeRepo({ commit: false });
  git(fresh, 'add', 'src', 'docs/brain/nodes', 'docs/brain/INDEX.md', 'docs/brain/GRAPH.md', 'docs/brain/graph.json', 'test');
  const untracked = cli(fresh, 'check', '--staged', '--message', 'x');
  assert.equal(untracked.code, 0, untracked.err);
  assert.match(untracked.out, /brain\.config\.json is not in the git index: --staged used the worktree copy/);
  // the hook runs with --quiet: this one notice is still printed (stderr), everything else is silent
  const quiet = cli(fresh, 'check', '--staged', '--quiet', '--message', 'x');
  assert.equal(quiet.code, 0);
  assert.equal(quiet.out, '');
  assert.equal(quiet.err, 'i docs/brain/brain.config.json is not in the git index: --staged used the worktree copy.\n');
  const clean = cli(makeRepo(), 'check', '--staged', '--quiet', '--message', 'x');
  assert.deepEqual([clean.code, clean.out, clean.err], [0, '', ''], 'a clean quiet check prints nothing');
  assert.deepEqual(JSON.parse(cli(fresh, 'check', '--staged', '--json', '--message', 'x').out).notices.slice(0, 1), ['docs/brain/brain.config.json is not in the git index: --staged used the worktree copy.']);
});
