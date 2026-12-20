// project-setup v0.1.0
import assert from 'node:assert/strict';
import { existsSync, mkdtempSync, readFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { test } from 'node:test';
import { expandScenario } from '../tokens.mjs';
import { makeRepo, runTokens, write } from './fixtures/gate-helpers.mjs';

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
  assert.equal((await runTokens(repo.root, 'version')).stdout.trim(), 'project-setup 0.1.0');
  const m = { nodes: [{ path: 'n/a', tokens: 1 }, { path: 'n/b', tokens: 5 }], phases: [{ path: 'p/1', tokens: 2 }] };
  assert.deepEqual(expandScenario(['x', '@largestNodes:1', '@largestPhase', 'x'], m), ['x', 'n/b', 'p/1']);
  assert.deepEqual(expandScenario(['@largestPhase'], { nodes: [], phases: [] }), []);
});
