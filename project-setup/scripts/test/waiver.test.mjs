// project-setup v0.2.0
import assert from 'node:assert/strict';
import { after, test } from 'node:test';
import { runCheck } from '../lib/check.mjs';
import { loadConfig } from '../lib/config.mjs';
import { changedFiles, commitsSince } from '../lib/git.mjs';
import { cleanMessage, covers, parseWaivers } from '../lib/waiver.mjs';
import { cleanup, cli, codes, commit, FILES, git, gitRaw, makeRepo, read, warnCodes, write } from './fixtures/brain-helpers.mjs';

after(cleanup);

const since = (root, base, opts = {}) => runCheck(root, loadConfig(root), { since: base, ...opts });
const touchOrders = (root, n) => write(root, 'src/orders.js', `export function createOrder() { return ${n}; }\nexport const total = 1;\n`);
const touchCatalog = (root, n) => write(root, 'src/catalog/prices.js', `export function priceOf() { return ${n}; }\n`);

test('parseWaivers: only a trailer on its own line, at column 0, counts', () => {
  const w = (m) => parseWaivers(m);
  assert.deepEqual([w('refactor\n\nBrain: n/a').global, w('refactor\n\nBrain: n/a').nodes.size], [true, 0]);
  assert.deepEqual([...w('x\n\nBrain: n/a (orders, catalog)').nodes], ['orders', 'catalog']);
  assert.equal(w('x\n\nBrain: n/a (orders, catalog)').global, false);
  assert.deepEqual([...w('x\n\nBrain:n/a(orders mailer)\r\n').nodes], ['orders', 'mailer']);
  for (const prose of [
    'refactor: this needs no Brain: n/a waiver',
    'x\n\nsee `Brain: n/a` in the docs',
    'x\n\nBrain: n/a because nothing changed',
    'x\n\n  Brain: n/a',
    'x\n\n# Brain: n/a',
    'x\n\n> Brain: n/a',
    'x\n\nbrain: n/a',
  ]) {
    assert.deepEqual([w(prose).global, w(prose).nodes.size], [false, 0], prose);
  }
  // git commit -v appends the diff after the scissors line; a context line there is not a trailer
  const verbose = 'fix\n# ------------------------ >8 ------------------------\ndiff --git a/x b/x\nBrain: n/a\n';
  assert.equal(cleanMessage(verbose), 'fix');
  assert.equal(w(verbose).global, false);
  assert.equal(parseWaivers('x\n\nDocs: skip (orders)', 'Docs: skip').nodes.has('orders'), true, 'config waiver text');
  assert.equal(covers(w('x\n\nBrain: n/a (orders)'), 'orders'), true);
  assert.equal(covers(w('x\n\nBrain: n/a (orders)'), 'catalog'), false);
  assert.equal(covers(w('x\n\nBrain: n/a (orders)'), null), false, 'a per-node waiver never covers an orphan file');
});

test('--since: a waiver covers only the files of the commit that carries it', () => {
  const root = makeRepo();
  const base = git(root, 'rev-parse', 'HEAD');
  touchOrders(root, 1);
  commit(root, 'refactor orders\n\nBrain: n/a (orders)');
  let r = since(root, base);
  assert.equal(r.ok, true);
  assert.ok(r.notices.some((n) => /waived .*: orders\./.test(n)));
  // another commit of the same range changes catalog code without a waiver: not covered
  touchCatalog(root, 1);
  commit(root, 'catalog change, no waiver');
  r = since(root, base);
  assert.deepEqual(r.errors.map((e) => [e.code, e.node]), [['COUPLING_STALE', 'docs/brain/nodes/catalog.md']]);
  assert.match(r.errors[0].message, /Brain: n\/a \(catalog\)/);
  // a second, unwaived commit to a file that was waived before un-waives that file
  touchOrders(root, 2);
  commit(root, 'orders again, no waiver');
  assert.deepEqual(since(root, base).errors.map((e) => e.node).sort(), ['docs/brain/nodes/catalog.md', 'docs/brain/nodes/orders.md']);
});

test('--since: a waiver for another node, or only mentioned in prose, does not dispense', () => {
  const root = makeRepo();
  const base = git(root, 'rev-parse', 'HEAD');
  touchOrders(root, 1);
  commit(root, 'refactor\n\nBrain: n/a (catalog)');
  assert.deepEqual(codes(since(root, base)), ['COUPLING_STALE']);
  const root2 = makeRepo();
  const base2 = git(root2, 'rev-parse', 'HEAD');
  touchOrders(root2, 1);
  commit(root2, 'refactor: no rule changed so Brain: n/a applies here');
  assert.deepEqual(codes(since(root2, base2)), ['COUPLING_STALE']);
});

test('--since: an uncommitted change is never waived', () => {
  const root = makeRepo();
  const base = git(root, 'rev-parse', 'HEAD');
  touchOrders(root, 1);
  commit(root, 'refactor\n\nBrain: n/a');
  assert.equal(since(root, base).ok, true);
  touchOrders(root, 2); // same file, now dirty
  let r = since(root, base);
  assert.deepEqual(codes(r), ['COUPLING_STALE']);
  assert.match(r.errors[0].message, /Uncommitted changes are never waived \(src\/orders\.js\)/);
  git(root, 'checkout', '--', 'src/orders.js');
  write(root, 'src/catalog/untracked.js', 'x\n'); // untracked file mapped by another node
  r = since(root, base);
  assert.deepEqual(r.errors.map((e) => e.node), ['docs/brain/nodes/catalog.md']);
});

test('--since: unknown node id in a trailer is a warning and covers nothing', () => {
  const root = makeRepo();
  const base = git(root, 'rev-parse', 'HEAD');
  touchOrders(root, 1);
  commit(root, 'refactor\n\nBrain: n/a (ordres)');
  const r = since(root, base);
  assert.deepEqual(codes(r), ['COUPLING_STALE']);
  assert.deepEqual(warnCodes(r), ['WAIVER_UNKNOWN_NODE']);
  assert.match(r.warnings[0].message, /"ordres"/);
});

test('--since: domain orphans need the bare trailer in their own commit', () => {
  const root = makeRepo();
  const base = git(root, 'rev-parse', 'HEAD');
  write(root, 'src/new-area/thing.js', 'x\n');
  commit(root, 'add thing\n\nBrain: n/a (orders)');
  assert.deepEqual(codes(since(root, base, { phase: true })), ['DOMAIN_ORPHAN']);
  assert.deepEqual(warnCodes(since(root, base)), ['DOMAIN_ORPHAN']);
  const root2 = makeRepo();
  const base2 = git(root2, 'rev-parse', 'HEAD');
  write(root2, 'src/new-area/thing.js', 'x\n');
  commit(root2, 'add thing\n\nBrain: n/a');
  const ok = since(root2, base2, { phase: true });
  assert.equal(ok.ok, true);
  assert.equal(ok.warnings.length, 0);
  write(root2, 'src/new-area/other.js', 'x\n'); // uncommitted orphan: not waived
  assert.deepEqual(codes(since(root2, base2, { phase: true })), ['DOMAIN_ORPHAN']);
});

test('--since: a waiver of a side commit does not cover what the merge commit itself changes', () => {
  const root = makeRepo();
  const base = git(root, 'rev-parse', 'HEAD');
  const main = git(root, 'rev-parse', '--abbrev-ref', 'HEAD');
  git(root, 'checkout', '-q', '-b', 'side');
  touchOrders(root, 1);
  commit(root, 'side: refactor orders\n\nBrain: n/a (orders)');
  git(root, 'checkout', '-q', main);
  write(root, 'README.md', 'main moves\n');
  commit(root, 'docs: readme');
  // clean merge: nothing of its own, the side waiver holds
  git(root, 'merge', '-q', '--no-ff', 'side', '-m', 'merge side');
  assert.equal(since(root, base).ok, true);
  assert.deepEqual([...commitsSince(root, base).at(-1).files], [], 'a clean merge lists no files');
  // evil merge: the merge commit also edits the mapped file, with no trailer of its own
  git(root, 'reset', '-q', '--hard', 'HEAD~1');
  git(root, 'merge', '-q', '--no-ff', '--no-commit', 'side');
  touchOrders(root, 99);
  git(root, 'add', '-A');
  git(root, 'commit', '-q', '--no-verify', '-m', 'merge side (and one more edit)');
  assert.deepEqual([...commitsSince(root, base).at(-1).files], ['src/orders.js'], 'the merge lists the file it changed itself');
  const evil = since(root, base);
  assert.deepEqual(evil.errors.map((e) => [e.code, e.node]), [['COUPLING_STALE', 'docs/brain/nodes/orders.md']]);
  // the same merge with its own trailer is waived
  git(root, 'commit', '-q', '--no-verify', '--amend', '-m', 'merge side (and one more edit)\n\nBrain: n/a (orders)');
  assert.equal(since(root, base).ok, true);
});

test('--since: a moved file counts at its old path (no rename detection)', () => {
  const root = makeRepo();
  write(root, 'src/catalog/extra.js', 'export const extra = 1;\n');
  const base = commit(root, 'catalog: extra file (inside the folder the node maps)');
  // moved out of src/catalog to a place no node maps: with rename detection only lib/extra.js shows
  git(root, 'mv', 'src/catalog/extra.js', 'extra-moved.js');
  commit(root, 'move extra out of the catalog folder');
  assert.deepEqual([...changedFiles(root, base)].sort(), ['extra-moved.js', 'src/catalog/extra.js']);
  const r = since(root, base);
  assert.deepEqual(r.errors.map((e) => [e.code, e.node]), [['COUPLING_STALE', 'docs/brain/nodes/catalog.md']]);
  assert.match(r.errors[0].message, /src\/catalog\/extra\.js/);
  const t = JSON.parse(cli(root, 'touched', '--since', base, '--json').out);
  assert.deepEqual(t.nodes, ['catalog']);
});

// A long src/orders.js, so that two branches can edit it in separate hunks.
const LONG = { ...FILES, 'src/orders.js': `export function createOrder() {}\nexport const total = 1;\n${Array.from({ length: 30 }, (_, i) => `// line ${i}`).join('\n')}\n` };
const editLine = (root, n, tag) => write(root, 'src/orders.js', read(root, 'src/orders.js').replace(new RegExp(`// line ${n}(\\r?\\n)`), `// line ${n} ${tag}$1`));
const objectCount = (root) => git(root, 'count-objects', '-v').split(/\r?\n/).filter((l) => /^(count|in-pack):/.test(l)).join(' ');

test('--since: a clean merge that combines waived edits of both sides to one file adds nothing of its own', () => {
  const root = makeRepo({ files: LONG });
  const main = git(root, 'rev-parse', '--abbrev-ref', 'HEAD');
  const base = git(root, 'rev-parse', 'HEAD');
  git(root, 'checkout', '-q', '-b', 'pr');
  editLine(root, 28, 'PR');
  commit(root, 'pr: tidy the end of orders\n\nBrain: n/a (orders)');
  git(root, 'checkout', '-q', main);
  editLine(root, 1, 'MAIN');
  const mainTip = commit(root, 'main: tidy the start of orders\n\nBrain: n/a (orders)');
  // like refs/pull/N/merge, "Update branch" or a merge commit on main: no conflict, no trailer
  git(root, 'merge', '-q', '--no-ff', '-m', 'Merge pr into main', 'pr');
  assert.match(git(root, 'log', '-1', '--cc', '--name-only', '--format='), /src\/orders\.js/, 'the combined diff does list the auto-merged file');
  const objects = objectCount(root);
  assert.deepEqual([...commitsSince(root, mainTip).at(-1).files], [], 'but the merge changed nothing itself');
  for (const ref of [mainTip, base]) {
    const r = since(root, ref);
    assert.equal(r.ok, true, JSON.stringify(r.errors));
    assert.equal(cli(root, 'check', '--since', ref, '--quiet').code, 0);
  }
  assert.equal(objectCount(root), objects, 'the re-merge wrote no object into the repository');
  // without the waiver on one side the file is still stale: the merge hides nothing
  git(root, 'reset', '-q', '--hard', mainTip);
  git(root, 'checkout', '-q', 'pr');
  git(root, 'commit', '-q', '--no-verify', '--amend', '-m', 'pr: tidy the end of orders (no waiver)');
  git(root, 'checkout', '-q', main);
  git(root, 'merge', '-q', '--no-ff', '-m', 'Merge pr into main', 'pr');
  assert.deepEqual(codes(since(root, mainTip)), ['COUPLING_STALE']);
});

test('--since: an edit made in the merge, or a conflict resolution, is still the merge commit\'s own change', () => {
  const root = makeRepo({ files: LONG });
  const main = git(root, 'rev-parse', '--abbrev-ref', 'HEAD');
  git(root, 'checkout', '-q', '-b', 'pr');
  editLine(root, 28, 'PR');
  commit(root, 'pr: end of orders\n\nBrain: n/a (orders)');
  git(root, 'checkout', '-q', main);
  editLine(root, 1, 'MAIN');
  const mainTip = commit(root, 'main: start of orders\n\nBrain: n/a (orders)');
  // evil merge on top of an automatic merge of the same file: one more edit, no trailer
  git(root, 'merge', '-q', '--no-ff', '--no-commit', 'pr');
  editLine(root, 15, 'SNEAKED IN');
  git(root, 'add', '-A');
  git(root, 'commit', '-q', '--no-verify', '-m', 'Merge pr into main');
  assert.deepEqual([...commitsSince(root, mainTip).at(-1).files], ['src/orders.js']);
  assert.deepEqual(since(root, mainTip).errors.map((e) => [e.code, e.node]), [['COUPLING_STALE', 'docs/brain/nodes/orders.md']]);
  git(root, 'commit', '-q', '--no-verify', '--amend', '-m', 'Merge pr into main\n\nBrain: n/a (orders)');
  assert.equal(since(root, mainTip).ok, true);

  // conflict: both sides edit the same line; the resolution is recorded by the merge
  const repo = makeRepo({ files: LONG });
  const trunk = git(repo, 'rev-parse', '--abbrev-ref', 'HEAD');
  git(repo, 'checkout', '-q', '-b', 'pr');
  editLine(repo, 10, 'PR');
  write(repo, 'README.md', 'pr readme\n');
  commit(repo, 'pr: line 10\n\nBrain: n/a (orders)');
  git(repo, 'checkout', '-q', trunk);
  editLine(repo, 10, 'MAIN');
  const tip = commit(repo, 'main: line 10\n\nBrain: n/a (orders)');
  assert.notEqual(gitRaw(repo, ['merge', '-q', '--no-ff', '--no-commit', 'pr']).code, 0, 'the merge conflicts');
  write(repo, 'src/orders.js', LONG['src/orders.js'].replace('// line 10\n', '// line 10 BOTH\n'));
  git(repo, 'add', '-A');
  git(repo, 'commit', '-q', '--no-verify', '-m', 'Merge pr into main (conflict resolved)');
  assert.deepEqual([...commitsSince(repo, tip).at(-1).files], ['src/orders.js'], 'only the resolved file, not README.md');
  assert.deepEqual(codes(since(repo, tip)), ['COUPLING_STALE']);
  // the documented ways out: a trailer on the merge itself...
  git(repo, 'commit', '-q', '--no-verify', '--amend', '-m', 'Merge pr into main (conflict resolved)\n\nBrain: n/a (orders)');
  assert.equal(since(repo, tip).ok, true);
  // ...or taking one side as it is (nothing new was written)
  git(repo, 'reset', '-q', '--hard', tip);
  git(repo, 'merge', '-q', '--no-ff', '-X', 'ours', '-m', 'Merge pr into main (ours)', 'pr');
  assert.deepEqual([...commitsSince(repo, tip).at(-1).files], []);
  assert.equal(since(repo, tip).ok, true);
});
