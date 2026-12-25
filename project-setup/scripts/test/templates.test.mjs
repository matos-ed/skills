// project-setup v0.4.0
// The shipped templates and docs stay consistent with the scripts.
import assert from 'node:assert/strict';
import { spawnSync } from 'node:child_process';
import { existsSync, readdirSync, readFileSync } from 'node:fs';
import { join } from 'node:path';
import { after, test } from 'node:test';
import { runCheck } from '../lib/check.mjs';
import { DEFAULT_COMMANDS, loadConfig } from '../lib/config.mjs';
import { VERSION } from '../lib/fsutil.mjs';
import { cleanup, git, GIT_ENV, SCRIPTS, SKILL, tmp, write } from './fixtures/brain-helpers.mjs';

after(cleanup);

const tpl = (rel) => readFileSync(join(SKILL, 'templates', rel), 'utf8');
const isObj = (v) => v !== null && typeof v === 'object' && !Array.isArray(v);
const merge = (a, b) => {
  const out = { ...a };
  for (const [k, v] of Object.entries(b)) out[k] = isObj(v) && isObj(a[k]) ? merge(a[k], v) : v;
  return out;
};

test('templates/brain.config.json and every preset load; new projects default to overview', () => {
  const base = JSON.parse(tpl('brain.config.json'));
  assert.deepEqual(base.commands, DEFAULT_COMMANDS);
  assert.equal(base.index.mermaid, 'overview');
  const presets = readdirSync(join(SKILL, 'templates', 'presets')).filter((f) => f.endsWith('.json'));
  assert.deepEqual(presets.sort(), ['node-pnpm-turbo.json', 'python.json']);
  for (const p of [null, ...presets]) {
    const root = tmp('ps2-tpl-');
    const cfg = p ? merge(base, JSON.parse(tpl(`presets/${p}`))) : base;
    write(root, 'docs/brain/brain.config.json', JSON.stringify(cfg));
    const loaded = loadConfig(root);
    assert.equal(loaded.index.mermaid, 'overview', String(p));
    assert.ok(loaded.tests.patterns.length > 0, String(p));
    assert.deepEqual(Object.keys(loaded.commands).sort(), Object.keys(DEFAULT_COMMANDS).sort());
  }
  const py = merge(base, JSON.parse(tpl('presets/python.json')));
  assert.equal(py.commands.where, 'sh tools/project-setup/bin/brain where');
  assert.equal(merge(base, JSON.parse(tpl('presets/node-pnpm-turbo.json'))).commands.check, 'pnpm brain:check');
});

test('templates/example-node.md passes the check with the template config', () => {
  const root = tmp('ps2-tpl-');
  git(root, 'init', '-q');
  const cfg = { ...JSON.parse(tpl('brain.config.json')), tests: { patterns: [] }, domainPaths: [] };
  write(root, 'docs/brain/brain.config.json', JSON.stringify(cfg));
  const node = tpl('example-node.md');
  const id = node.match(/^id: (.+)$/m)[1].trim();
  write(root, `docs/brain/nodes/${id}.md`, node);
  for (const m of node.matchAll(/`([^`#\s]+)#([^`\s]+)`/g)) write(root, m[1], `${m[2]}\n`);
  for (const key of ['code', 'tests']) {
    for (const p of (node.match(new RegExp(`^${key}: \\[(.*)\\]$`, 'm'))?.[1] ?? '').split(',').map((x) => x.trim().replace(/^['"]|['"]$/g, '')).filter(Boolean)) {
      if (!existsSync(join(root, p))) write(root, p, 'x\n');
    }
  }
  const r0 = runCheck(root, loadConfig(root));
  const structural = r0.errors.filter((e) => !['EDGE_UNKNOWN', 'GENERATED_MISSING', 'ANCHOR_SYMBOL_NOT_FOUND'].includes(e.code));
  assert.deepEqual(structural, []);
});

test('docs: sizes, version stamps and references that must exist', () => {
  const skill = readFileSync(join(SKILL, 'SKILL.md'), 'utf8');
  assert.ok(skill.split('\n').length <= 125, `SKILL.md has ${skill.split('\n').length} lines`);
  assert.match(skill, new RegExp(`project-setup ${VERSION.replace(/\./g, '\\.')}`));
  for (const m of skill.matchAll(/`(modules\/[\w-]+\.md)`/g)) assert.ok(existsSync(join(SKILL, m[1])), m[1]);
  for (const m of skill.matchAll(/`(templates\/[\w./-]+)`/g)) assert.ok(existsSync(join(SKILL, m[1])), m[1]);
  const bootstrap = readFileSync(join(SKILL, 'modules', 'bootstrap.md'), 'utf8');
  assert.doesNotMatch(bootstrap, /subagents-manager/);
  assert.match(bootstrap.split('\n')[5], /parallel-harness\/modules\/worker-briefs\.md/);
  const brainSkill = tpl('brain-skill/SKILL.md');
  assert.ok(brainSkill.split('\n').length <= 90, `brain skill template has ${brainSkill.split('\n').length} lines`);
  // every script and shell file carries the version stamp
  const stamp = new RegExp(`project-setup v${VERSION.replace(/\./g, '\\.')}`);
  const files = [
    ...readdirSync(SCRIPTS).filter((f) => f.endsWith('.mjs')),
    ...readdirSync(join(SCRIPTS, 'lib')).map((f) => `lib/${f}`),
    ...readdirSync(join(SCRIPTS, 'hooks')).map((f) => `hooks/${f}`),
    ...readdirSync(join(SCRIPTS, 'bin')).map((f) => `bin/${f}`),
  ];
  for (const f of files) assert.match(readFileSync(join(SCRIPTS, f), 'utf8').split('\n').slice(0, 3).join('\n'), stamp, f);
  // the contract documents every command of the CLI
  const contract = readFileSync(join(SKILL, 'modules', 'contract.md'), 'utf8');
  for (const c of ['build', 'check', 'where', 'stale', 'impact', 'touched', '--staged', '--message-file', '--amend', '--exclude', '--exact']) assert.ok(contract.includes(c), c);
});

test('ci-github.yml: PR head from the merge-base, else `before`; HEAD~1 only without a usable base', (t) => {
  const yml = tpl('ci-github.yml').replace(/\r\n/g, '\n');
  assert.match(yml, /branches: \[main\]/);
  assert.match(yml, /fetch-depth: 0[^\n]*\n(?: +#[^\n]*\n)+ +ref: \$\{\{ github\.event\.pull_request\.head\.sha \}\}\n/, 'a PR checks out its head, not the synthetic merge');
  const block = yml.slice(yml.indexOf('        run: |\n') + 16, yml.indexOf('      # <lint, typecheck'));
  const script = block.split('\n').map((l) => l.replace(/^ {10}/, '')).join('\n').replace('node tools/project-setup/brain.mjs check --since "$BASE"', 'echo "BASE=[$BASE]"');
  assert.match(script, /echo "BASE=\[\$BASE\]"/);
  const root = tmp('ps2-ci-');
  git(root, 'init', '-q');
  write(root, 'ci.sh', script);
  const run = (env) => spawnSync('sh', ['ci.sh'], { cwd: root, encoding: 'utf8', env: { ...GIT_ENV, PR_BASE: '', BEFORE: '', ...env } });
  const sha = (n) => {
    write(root, 'f.txt', `${n}\n`);
    git(root, 'add', '-A');
    git(root, 'commit', '-q', '--no-verify', '-m', `c${n}`);
    return git(root, 'rev-parse', 'HEAD');
  };
  const c1 = sha(1);
  const first = run({ BEFORE: '0'.repeat(40) });
  if (first.error) return t.skip('sh is not available');
  assert.equal(first.stdout.trim(), 'BASE=[]', 'first commit: no base, the check skips the coupling');
  const c2 = sha(2);
  sha(3);
  assert.equal(run({ PR_BASE: c1, BEFORE: c2 }).stdout.trim(), `BASE=[${c1}]`, 'pull request: the PR base wins');
  assert.equal(run({ BEFORE: c2 }).stdout.trim(), `BASE=[${c2}]`, 'push: the commit before the push');
  for (const before of ['0'.repeat(40), '1'.repeat(40)]) {
    const r = run({ BEFORE: before }); // new branch / force-push whose old tip is gone
    assert.deepEqual(r.stdout.trim().split('\n'), ['::warning::brain check: no usable base (new branch, or the base of a force-push is gone): only the last commit is checked', `BASE=[${c2}]`]);
  }
  // pull request whose base branch moved on (c3) after the PR branched off at c1: the fork point
  const c3 = git(root, 'rev-parse', 'HEAD');
  git(root, 'checkout', '-q', '-b', 'pr', c1);
  write(root, 'pr.txt', 'pr\n');
  git(root, 'add', '-A');
  git(root, 'commit', '-q', '--no-verify', '-m', 'pr');
  assert.equal(run({ PR_BASE: c3 }).stdout.trim(), `BASE=[${c1}]`, 'merge-base of the PR base and the PR head');
});
