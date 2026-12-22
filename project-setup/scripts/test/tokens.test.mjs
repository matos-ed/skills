// project-setup v0.3.0
import assert from 'node:assert/strict';
import { spawnSync } from 'node:child_process';
import { existsSync, mkdtempSync, readFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { test } from 'node:test';
import { createExactCounter, DEFAULT_COUNT_MODEL, expandScenario } from '../tokens.mjs';
import { BRAIN, makeRepo, run, runGate, runTokens, TOKENS, write } from './fixtures/gate-helpers.mjs';

const tok = (chars) => Math.ceil(chars / 3.4);
const CONFIG = {
  budgets: { charsPerToken: 3.4, node: 100, index: 200, files: { 'CLAUDE.md': 300, 'docs/ledger/STATUS.md': 50 } },
  tokens: {
    typical: ['CLAUDE.md', 'docs/brain/INDEX.md', '@largestNodes:2', 'docs/ledger/STATUS.md', '@largestPhase'],
    naive: ['CLAUDE.md', 'docs/SPEC.md', 'missing.md'],
  },
};
const FILES = {
  'CLAUDE.md': 'c'.repeat(340),
  'docs/brain/INDEX.md': 'i'.repeat(170),
  'docs/brain/nodes/a.md': 'a'.repeat(34),
  'docs/brain/nodes/b.md': 'b'.repeat(340),
  'docs/brain/nodes/c.md': 'c'.repeat(170),
  'docs/ledger/STATUS.md': 's'.repeat(34),
  'docs/ledger/phase-01-x.md': 'p'.repeat(68),
  'docs/ledger/phase-02-y.md': 'q'.repeat(680),
  'docs/SPEC.md': 'z'.repeat(3400),
};
const doc = (root, rel = 'docs/brain/tokens.json') => JSON.parse(readFileSync(join(root, rel), 'utf8'));

test('estimates, scenarios and macros', async () => {
  const repo = makeRepo(CONFIG, FILES);
  const r = await runTokens(repo.root);
  assert.equal(r.status, 0, r.stdout + r.stderr);
  const d = doc(repo.root);
  assert.deepEqual(d.files['CLAUDE.md'], { chars: 340, tokens: tok(340) });
  assert.equal(d.files['docs/brain/nodes/b.md'].tokens, 100);
  assert.equal(d.files['docs/SPEC.md'].tokens, 1000);
  // typical: CLAUDE + INDEX + two largest nodes (b, c) + STATUS + largest phase (02)
  assert.deepEqual(d.scenarios.typical.files, ['CLAUDE.md', 'docs/brain/INDEX.md', 'docs/brain/nodes/b.md', 'docs/brain/nodes/c.md', 'docs/ledger/STATUS.md', 'docs/ledger/phase-02-y.md']);
  assert.equal(d.scenarios.typical.tokens, tok(340) + tok(170) + tok(340) + tok(170) + tok(34) + tok(680));
  assert.deepEqual(d.scenarios.naive.files, ['CLAUDE.md', 'docs/SPEC.md']);
  assert.equal(d.scenarios.naive.tokens, tok(340) + 1000);
  const saving = Math.round((1 - d.scenarios.typical.tokens / d.scenarios.naive.tokens) * 1000) / 10;
  assert.equal(d.scenarios.savingPct, saving);
  assert.equal(d.budgets.pass, true);
  assert.match(d.method, /3\.4/);
});

test('tokens.json has sorted keys, 2-space indent, trailing newline, and is deterministic', async () => {
  const repo = makeRepo(CONFIG, FILES);
  await runTokens(repo.root);
  const text = readFileSync(join(repo.root, 'docs/brain/tokens.json'), 'utf8');
  assert.ok(text.endsWith('}\n'));
  assert.ok(text.includes('\n  "budgets"'));
  const keys = Object.keys(JSON.parse(text));
  assert.deepEqual(keys, [...keys].sort());
  const files = Object.keys(JSON.parse(text).files);
  assert.deepEqual(files, [...files].sort());
  await runTokens(repo.root);
  assert.equal(readFileSync(join(repo.root, 'docs/brain/tokens.json'), 'utf8'), text);
});

test('--dry-run writes nothing; --out-dir redirects; --json prints the document', async () => {
  const repo = makeRepo(CONFIG, FILES);
  let r = await runTokens(repo.root, '--dry-run');
  assert.equal(r.status, 0);
  assert.match(r.stdout, /dry run/);
  assert.ok(!existsSync(join(repo.root, 'docs/brain/tokens.json')));
  const out = mkdtempSync(join(tmpdir(), 'ps-tok-'));
  r = await runTokens(repo.root, '--out-dir', out);
  assert.equal(r.status, 0);
  assert.ok(existsSync(join(out, 'tokens.json')));
  assert.ok(!existsSync(join(repo.root, 'docs/brain/tokens.json')));
  r = await runTokens(repo.root, '--dry-run', '--json');
  assert.equal(JSON.parse(r.stdout).scenarios.typical.tokens, doc(out, 'tokens.json').scenarios.typical.tokens);
});

test('--check fails on exceeded budgets (and does not write); plain run also exits 1', async () => {
  const over = makeRepo({ ...CONFIG, budgets: { ...CONFIG.budgets, node: 50 } }, FILES);
  let r = await runTokens(over.root, '--check');
  assert.equal(r.status, 1);
  assert.match(r.stderr, /nodes\/b\.md: 100 > 50/);
  assert.ok(!existsSync(join(over.root, 'docs/brain/tokens.json')));
  r = await runTokens(over.root);
  assert.equal(r.status, 1);
  assert.equal(doc(over.root).budgets.pass, false);
  const ok = makeRepo(CONFIG, FILES);
  assert.equal((await runTokens(ok.root, '--check')).status, 0);
});

test('CRLF files count the same as LF', async () => {
  const lf = makeRepo(CONFIG, { ...FILES, 'CLAUDE.md': 'line\n'.repeat(60) });
  const crlf = makeRepo(CONFIG, { ...FILES, 'CLAUDE.md': 'line\r\n'.repeat(60) });
  await runTokens(lf.root);
  await runTokens(crlf.root);
  assert.deepEqual(doc(lf.root).files['CLAUDE.md'], doc(crlf.root).files['CLAUDE.md']);
});

test('usage errors exit 2; version works; macro expansion unit', async () => {
  const repo = makeRepo(CONFIG, FILES);
  assert.equal((await runTokens(repo.root, '--nope')).status, 2);
  assert.equal((await runTokens(repo.root, 'version')).stdout.trim(), 'project-setup 0.3.0');
  const m = { nodes: [{ path: 'n/a', tokens: 1 }, { path: 'n/b', tokens: 5 }], phases: [{ path: 'p/1', tokens: 2 }] };
  assert.deepEqual(expandScenario(['x', '@largestNodes:1', '@largestPhase', 'x'], m), ['x', 'n/b', 'p/1']);
  assert.deepEqual(expandScenario(['@largestPhase'], { nodes: [], phases: [] }), []);
});

test('budgets.typical: the typical scenario gets a budget of its own', async () => {
  const over = makeRepo({ ...CONFIG, budgets: { ...CONFIG.budgets, typical: 100 } }, FILES);
  const r = await runTokens(over.root, '--check');
  assert.equal(r.status, 1);
  assert.match(r.stderr, /x scenario:typical: \d+ > 100/);
  const ok = makeRepo({ ...CONFIG, budgets: { ...CONFIG.budgets, typical: 100000 } }, FILES);
  assert.equal((await runTokens(ok.root)).status, 0);
  assert.equal(doc(ok.root).budgets.limits.typical, 100000);
  const off = makeRepo(CONFIG, FILES);
  await runTokens(off.root);
  assert.equal('typical' in doc(off.root).budgets.limits, false);
});

test('--exact: counter uses count_tokens through an injected fetch (no network in tests)', async () => {
  const calls = [];
  const fakeFetch = async (url, init) => {
    const body = JSON.parse(init.body);
    calls.push({ url, headers: init.headers, body });
    return { ok: true, json: async () => ({ input_tokens: 7 + body.messages[0].content.length }) };
  };
  const count = await createExactCounter('test-key', 'some-model', fakeFetch);
  assert.equal(await count('hello'), 4, 'minus the baseline of a one-character message');
  assert.equal(calls[0].url, 'https://api.anthropic.com/v1/messages/count_tokens');
  assert.equal(calls[0].headers['x-api-key'], 'test-key');
  assert.deepEqual(calls[1].body, { model: 'some-model', messages: [{ role: 'user', content: 'hello' }] });
  assert.equal((await createExactCounter('k', undefined, fakeFetch)) instanceof Function, true);
  assert.equal(calls.at(-1).body.model, DEFAULT_COUNT_MODEL);
  await assert.rejects(createExactCounter('k', 'm', async () => ({ ok: false, status: 401, text: async () => 'nope' })), /count_tokens answered 401: nope/);
  await assert.rejects(createExactCounter('k', 'm', async () => ({ ok: true, json: async () => ({}) })), /no input_tokens/);
  await assert.rejects(createExactCounter('k', 'm', null), /fetch is not available/);
});

test('--exact without ANTHROPIC_API_KEY falls back to the estimates and sends nothing', async () => {
  const repo = makeRepo(CONFIG, FILES);
  const env = { ...process.env };
  delete env.ANTHROPIC_API_KEY;
  const r = spawnSync(process.execPath, [TOKENS, '--exact', '--dry-run'], { cwd: repo.root, encoding: 'utf8', env });
  assert.equal(r.status, 0, r.stdout + r.stderr);
  assert.match(r.stdout, /i --exact: ANTHROPIC_API_KEY is not set; showing estimates only\./);
  assert.doesNotMatch(r.stdout, /API~/);
});

test('a stale tokens.json is a warning in --check, brain check and the gate, never a failure', async () => {
  const repo = makeRepo({ ...CONFIG, gate: { steps: [{ name: 'tokens', run: '@tokens' }] } }, FILES);
  const outputs = async () => {
    const t = await runTokens(repo.root, '--check');
    const b = await run(BRAIN, ['check', '--json'], repo.root);
    const g = await runGate(repo.root);
    assert.equal(t.status, 0, t.stdout + t.stderr);
    assert.equal(g.status, 0, g.stdout + g.stderr);
    const j = await runTokens(repo.root, '--check', '--json');
    assert.equal(j.status, 0);
    JSON.parse(j.stdout);
    return [t.stderr, JSON.stringify(JSON.parse(b.stdout).warnings), g.stdout, j.stderr];
  };
  const STALE = /tokens\.json is out of date \(docs\/SPEC\.md\); run `node tools\/project-setup\/tokens\.mjs`/;
  for (const o of await outputs()) assert.doesNotMatch(o, /out of date/, 'no tokens.json yet: nothing to compare');
  await runTokens(repo.root);
  for (const o of await outputs()) assert.doesNotMatch(o, /out of date/);
  // keys a project adds next to the script's own do not count
  write(repo.root, 'docs/brain/tokens.json', JSON.stringify({ ...doc(repo.root), project: 1 }));
  for (const o of await outputs()) assert.doesNotMatch(o, /out of date/);
  write(repo.root, 'docs/SPEC.md', 'z'.repeat(3000));
  for (const o of await outputs()) assert.match(o, STALE);
  assert.match((await outputs())[1], /TOKENS_STALE/);
  write(repo.root, 'docs/brain/tokens.json', '{broken');
  assert.match((await outputs())[0], /out of date/);
  await runTokens(repo.root);
  for (const o of await outputs()) assert.doesNotMatch(o, /out of date/);
});

test('brain check --staged says nothing about tokens.json, and a file that cannot be measured does not break brain check', async () => {
  const repo = makeRepo();
  assert.equal((await run(BRAIN, ['build'], repo.root)).status, 0);
  write(repo.root, 'docs/brain/tokens.json', '{}');
  repo.commit('stale tokens.json');
  const full = await run(BRAIN, ['check'], repo.root);
  assert.match(full.stdout + full.stderr, /TOKENS_STALE/);
  const staged = await run(BRAIN, ['check', '--staged', '--message', 'x'], repo.root);
  assert.doesNotMatch(staged.stdout + staged.stderr, /TOKENS_STALE|out of date/);
  write(repo.root, 'docs/brain/brain.config.json', JSON.stringify({ ...JSON.parse(readFileSync(join(repo.root, 'docs/brain/brain.config.json'), 'utf8')), budgets: { files: { docs: 10 } } }));
  assert.notEqual((await run(BRAIN, ['check'], repo.root)).status, 3);
});
