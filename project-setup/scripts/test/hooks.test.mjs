// project-setup v0.2.0
// End to end: real `git commit` through the commit-msg hook installed by install-hooks.mjs.
import assert from 'node:assert/strict';
import { spawnSync } from 'node:child_process';
import { readFileSync, renameSync, rmSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { after, before, test } from 'node:test';
import { EXIT, failure, UsageError } from '../lib/cli.mjs';
import { ConfigError } from '../lib/config.mjs';
import { cleanup, cli, commit, CONFIG, git, GIT_ENV, gitRaw, installScripts, makeRepo, NODES, rebuild, runScript, SCRIPTS, tmp, write, writeNode } from './fixtures/brain-helpers.mjs';

after(cleanup);

let hooksWork = true;
before(() => {
  // No sh for git hooks (unusual): skip the end-to-end tests instead of failing them.
  const probe = makeRepoWithHook();
  write(probe, 'README.md', 'x\n');
  git(probe, 'add', 'README.md');
  const r = gitRaw(probe, ['commit', '-q', '-m', 'probe']);
  hooksWork = r.code === 0 && !/cannot spawn|not found, this commit was NOT checked/.test(r.err);
});

function makeRepoWithHook() {
  const root = makeRepo();
  const dir = installScripts(root);
  const r = runScript(join(root, dir, 'install-hooks.mjs'), root, ['--apply', '--targets', 'git']);
  if (r.code !== 0) throw new Error(`install-hooks failed: ${r.out}${r.err}`);
  commit(root, 'chore: project-setup scripts'); // helper commits with --no-verify
  return root;
}

const touchOrders = (root, n) => write(root, 'src/orders.js', `export function createOrder() { return ${n}; }\nexport const total = 1;\n`);
const updateOrders = (root, line = '- 2026-02-01 · revised (F01-002)') => {
  writeNode(root, { ...NODES[0], history: [line, '- 2026-01-01 · created'] });
  rebuild(root);
};
const tryCommit = (root, ...args) => gitRaw(root, ['commit', '-q', ...args]);
const head = (root) => git(root, 'rev-parse', 'HEAD');

test('shell scripts are LF and the hook file has no CR', () => {
  for (const f of ['hooks/commit-msg', 'hooks/find-node.sh', 'bin/brain']) {
    assert.equal(readFileSync(join(SCRIPTS, f), 'utf8').includes('\r'), false, f);
  }
  assert.match(readFileSync(join(SCRIPTS, 'hooks/commit-msg'), 'utf8'), /^#!\/bin\/sh\n/);
});

test('blocks: mapped code without the node; a waiver only mentioned in the text', (t) => {
  if (!hooksWork) return t.skip('git hooks cannot run here');
  const root = makeRepoWithHook();
  const before = head(root);
  touchOrders(root, 1);
  git(root, 'add', '-A');
  const r = tryCommit(root, '-m', 'feat: change orders');
  assert.notEqual(r.code, 0);
  assert.match(r.err, /\[COUPLING_STALE\] docs\/brain\/nodes\/orders\.md/);
  assert.match(r.err, /brain hook: commit blocked/);
  const prose = tryCommit(root, '-m', 'refactor: Brain: n/a because nothing changed');
  assert.notEqual(prose.code, 0);
  const comment = tryCommit(root, '-m', 'refactor', '-m', '# Brain: n/a');
  assert.notEqual(comment.code, 0);
  assert.equal(head(root), before, 'no commit was created');
});

test('passes: node + generated files in the commit; per-node trailer; unmapped files', (t) => {
  if (!hooksWork) return t.skip('git hooks cannot run here');
  const root = makeRepoWithHook();
  touchOrders(root, 1);
  updateOrders(root);
  git(root, 'add', '-A');
  const withNode = tryCommit(root, '-m', 'feat: orders rule');
  assert.equal(withNode.code, 0, withNode.err);
  assert.equal(withNode.err, '', 'a clean pass is silent');
  touchOrders(root, 2);
  git(root, 'add', '-A');
  const trailer = tryCommit(root, '-m', 'refactor: orders', '-m', 'Brain: n/a (orders)');
  assert.equal(trailer.code, 0, trailer.err);
  write(root, 'README.md', 'docs\n');
  git(root, 'add', '-A');
  assert.equal(tryCommit(root, '-m', 'docs').code, 0);
  // node staged without the rebuilt INDEX: the brain the commit records is inconsistent
  writeNode(root, { ...NODES[0], title: 'Orders v2', history: ['- 2026-03-01 · renamed', '- 2026-01-01 · created'] });
  git(root, 'add', 'docs/brain/nodes/orders.md');
  const stale = tryCommit(root, '-m', 'docs: node title');
  assert.notEqual(stale.code, 0);
  assert.match(stale.err, /\[GENERATED_STALE\]/);
});

test('git commit -a and git commit <path> are checked on what they record', (t) => {
  if (!hooksWork) return t.skip('git hooks cannot run here');
  const root = makeRepoWithHook();
  const start = head(root);
  touchOrders(root, 1); // tracked, not staged
  const all = tryCommit(root, '-a', '-m', 'feat: -a without node');
  assert.notEqual(all.code, 0);
  assert.match(all.err, /\[COUPLING_STALE\]/);
  assert.equal(head(root), start);
  // commit <path>: only that path is recorded, whatever else is staged
  write(root, 'README.md', 'x\n');
  git(root, 'add', 'README.md');
  const only = tryCommit(root, 'src/orders.js', '-m', 'feat: path without node');
  assert.notEqual(only.code, 0);
  assert.match(only.err, /\[COUPLING_STALE\]/);
  // staged mapped code, but the commit records only README.md: passes
  git(root, 'add', 'src/orders.js');
  const readme = tryCommit(root, 'README.md', '-m', 'docs: readme only');
  assert.equal(readme.code, 0, readme.err);
  assert.equal(git(root, 'show', '--name-only', '--format=', 'HEAD'), 'README.md');
  // -a with the node updated passes
  updateOrders(root);
  git(root, 'add', 'docs/brain');
  const ok = tryCommit(root, '-a', '-m', 'feat: orders with node');
  assert.equal(ok.code, 0, ok.err);
});

test('--amend checks the delta against HEAD; merges are skipped; --no-verify bypasses', (t) => {
  if (!hooksWork) return t.skip('git hooks cannot run here');
  const root = makeRepoWithHook();
  touchOrders(root, 1);
  git(root, 'add', '-A');
  assert.equal(tryCommit(root, '--no-verify', '-m', 'bypass').code, 0, 'left to CI');
  // message-only amend: nothing new staged, passes even though the commit as a whole is stale
  assert.equal(tryCommit(root, '--amend', '-m', 'bypass, reworded').code, 0);
  // amend that adds mapped code: the delta is checked
  touchOrders(root, 2);
  git(root, 'add', '-A');
  assert.notEqual(tryCommit(root, '--amend', '-m', 'bypass, more code').code, 0);
  git(root, 'reset', '-q', '--hard');
  // merge commit: skipped (MERGE_HEAD)
  const main = git(root, 'rev-parse', '--abbrev-ref', 'HEAD');
  git(root, 'checkout', '-q', '-b', 'side', 'HEAD~1');
  write(root, 'src/catalog/prices.js', 'export function priceOf() { return 5; }\n');
  commit(root, 'side: catalog code'); // --no-verify
  git(root, 'checkout', '-q', main);
  const merge = gitRaw(root, ['merge', '-q', '--no-ff', 'side', '-m', 'merge side']);
  assert.equal(merge.code, 0, merge.err);
  assert.equal(git(root, 'rev-list', '--parents', '-n', '1', 'HEAD').split(' ').length, 3);
});

test('without node the commit goes through with a warning', (t) => {
  if (!hooksWork) return t.skip('git hooks cannot run here');
  const root = makeRepoWithHook();
  touchOrders(root, 1);
  git(root, 'add', '-A');
  const gitExe = spawnSync(process.platform === 'win32' ? 'where' : 'which', ['git'], { encoding: 'utf8' }).stdout.split(/\r?\n/)[0].trim();
  const home = tmp('ps2-home-');
  const env = { PATH: dirname(gitExe), HOME: home, USERPROFILE: home, GIT_CONFIG_GLOBAL: GIT_ENV.GIT_CONFIG_GLOBAL, GIT_AUTHOR_NAME: 't', GIT_AUTHOR_EMAIL: 't@t', GIT_COMMITTER_NAME: 't', GIT_COMMITTER_EMAIL: 't@t' };
  for (const k of ['SystemRoot', 'SYSTEMROOT', 'TEMP', 'TMP', 'ComSpec', 'PATHEXT']) if (process.env[k]) env[k] = process.env[k];
  const r = gitRaw(root, ['commit', '-q', '-m', 'feat: no node around'], env);
  if (!/node not found/.test(r.err)) return t.skip('a system-wide node is still reachable from the hook');
  assert.equal(r.code, 0);
  assert.match(r.err, /brain hook: node not found, this commit was NOT checked/);
});

test('the hook lets the commit through when the check cannot run (no brain config)', (t) => {
  if (!hooksWork) return t.skip('git hooks cannot run here');
  const root = makeRepoWithHook();
  renameSync(join(root, 'docs/brain/brain.config.json'), join(root, 'docs/brain/brain.config.off'));
  write(root, 'x.txt', 'x\n');
  git(root, 'add', 'x.txt');
  const r = tryCommit(root, '-m', 'chore: no config');
  assert.equal(r.code, 0, r.err);
  assert.match(r.err, /error: docs\/brain\/brain\.config\.json not found/);
  assert.match(r.err, /the check could not run \(exit 2\), so this commit was NOT checked and was not blocked; CI still checks it/);
});

test('an unexpected failure of the check (exit 3) does not block the commit', (t) => {
  if (!hooksWork) return t.skip('git hooks cannot run here');
  const root = makeRepoWithHook();
  // break the project's copy of the engine: runCheck throws
  const lib = 'tools/project-setup/lib/check.mjs';
  const src = readFileSync(join(root, lib), 'utf8');
  assert.match(src, /export function runCheck\(root, config, [^)]*\) \{\r?\n/);
  write(root, lib, src.replace(/(export function runCheck\(root, config, [^)]*\) \{\r?\n)/,"$1  throw new TypeError('boom from the test');\n"));
  const direct = runScript(join(root, 'tools/project-setup/brain.mjs'), root, ['check']);
  assert.equal(direct.code, 3, direct.err);
  assert.match(direct.err, /^error: unexpected failure: boom from the test\n\s*TypeError: boom from the test\n\s+at runCheck/);
  // mapped code without the node: would be blocked if the check could run
  touchOrders(root, 1);
  git(root, 'add', 'src/orders.js');
  const before = head(root);
  const r = tryCommit(root, '-m', 'feat: orders while the tool is broken');
  assert.equal(r.code, 0, r.err);
  assert.notEqual(head(root), before, 'the commit was made');
  assert.match(r.err, /error: unexpected failure: boom from the test/);
  assert.match(r.err, /the check could not run \(exit 3\), so this commit was NOT checked and was not blocked; CI still checks it/);
  assert.doesNotMatch(r.err, /commit blocked/);
});

test('a script that does not even load (node exits 1 by itself) does not block either', (t) => {
  if (!hooksWork) return t.skip('git hooks cannot run here');
  const root = makeRepoWithHook();
  write(root, 'tools/project-setup/lib/waiver.mjs', 'export const broken = ;\n'); // SyntaxError at import
  const direct = runScript(join(root, 'tools/project-setup/brain.mjs'), root, ['check']);
  assert.equal(direct.code, 1, 'node itself exits 1 on an import-time error');
  touchOrders(root, 1);
  git(root, 'add', 'src/orders.js');
  const r = tryCommit(root, '-m', 'feat: orders while a script is broken');
  assert.equal(r.code, 0, r.err);
  assert.match(r.err, /SyntaxError/);
  assert.match(r.err, /the check could not run \(exit 1\), so this commit was NOT checked/);
  assert.doesNotMatch(r.err, /commit blocked/);
});

test('exit codes of the CLIs: 2 for config errors (a path outside the repo), 3 for unexpected failures', () => {
  const root = makeRepo({ config: { ...CONFIG, paths: { nodes: '../outside/nodes' } }, build: false, commit: false });
  for (const args of [['check'], ['check', '--staged'], ['build'], ['where', 'src/orders.js'], ['stale']]) {
    const r = cli(root, ...args);
    assert.equal(r.code, 2, `${args.join(' ')}: ${r.err}`);
    assert.match(r.err, /error: config: paths\.nodes must be a path inside the repo/);
  }
  assert.deepEqual(EXIT, { OK: 0, FAIL: 1, USAGE: 2, CRASH: 3 });
  assert.equal(failure(new UsageError('bad flag')), 2);
  assert.equal(failure(new ConfigError('bad config')), 2);
  // every CLI shares the handler: break config loading in a copy and run them all
  const repo = makeRepo();
  const dir = installScripts(repo);
  const cfg = `${dir}/lib/config.mjs`;
  write(repo, cfg, readFileSync(join(repo, cfg), 'utf8').replace(/(export function loadConfig\([^)]*\) \{\r?\n)/, "$1  throw new RangeError('broken environment');\n"));
  for (const script of ['brain.mjs', 'gate.mjs', 'tokens.mjs', 'install-hooks.mjs', 'install-skill.mjs']) {
    const r = runScript(join(repo, dir, script), repo, script === 'brain.mjs' ? ['check'] : []);
    assert.equal(r.code, 3, `${script}: ${r.err}`);
    assert.match(r.err, /error: unexpected failure: broken environment/, script);
    assert.match(r.err, /not a finding about the project \(exit 3\)/, script);
  }
});

test('a copy without find-node.sh does not block: the hook and bin/brain say what is missing', (t) => {
  if (!hooksWork) return t.skip('git hooks cannot run here');
  const root = makeRepoWithHook();
  rmSync(join(root, 'tools/project-setup/hooks/find-node.sh'));
  touchOrders(root, 1);
  git(root, 'add', 'src/orders.js'); // mapped code without the node: blocked when the hook can check
  const before = head(root);
  const r = tryCommit(root, '-m', 'feat: orders with an incomplete copy of the scripts');
  assert.equal(r.code, 0, r.err);
  assert.notEqual(head(root), before);
  assert.match(r.err, /brain hook: .*find-node\.sh is missing \(incomplete copy of the scripts\)/);
  assert.match(r.err, /brain hook: node not found, this commit was NOT checked; CI still checks it/);
  assert.doesNotMatch(r.err, /commit blocked/);
  const b = spawnSync('sh', ['tools/project-setup/bin/brain', 'version'], { cwd: root, encoding: 'utf8', env: GIT_ENV });
  assert.equal(b.status, 127);
  assert.match(b.stderr, /brain: .*find-node\.sh is missing \(incomplete copy of the scripts\)\.\nbrain: node not found/);
});
