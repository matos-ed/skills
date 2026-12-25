// project-setup v0.4.1
import assert from 'node:assert/strict';
import { execFileSync, spawnSync } from 'node:child_process';
import { mkdirSync, mkdtempSync, readFileSync, writeFileSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { dirname, join } from 'node:path';
import { after, test } from 'node:test';
import { fileURLToPath } from 'node:url';
import { runCheck } from '../lib/check.mjs';
import { findRoot, loadConfig, ConfigError } from '../lib/config.mjs';
import { estimateTokens, matchesEntry, writeJsonSorted } from '../lib/fsutil.mjs';
import { changedFiles } from '../lib/git.mjs';
import { buildGraphJson, buildIndexMd, findCycles, impact } from '../lib/graph.mjs';
import { loadNodes } from '../lib/node.mjs';

const BRAIN = join(dirname(fileURLToPath(import.meta.url)), '..', 'brain.mjs');
const tmps = [];
after(() => tmps.forEach((d) => rmSync(d, { recursive: true, force: true })));

const CONFIG = {
  version: 1,
  language: 'pt-BR',
  modules: { scheduling: 'Agenda', ordering: 'Pedidos' },
  domainPaths: ['src'],
  budgets: { node: 1300, index: 2000 },
  index: { mermaid: 'inline' },
};

function nodeMd(o) {
  const L = (k, v) => `${k}: [${(v ?? []).join(', ')}]`;
  return [
    '---',
    `id: ${o.id}`,
    `title: ${o.title ?? o.id}`,
    `module: ${o.module ?? 'scheduling'}`,
    `prefix: ${o.prefix}`,
    L('depends_on', o.depends_on),
    L('emits', o.emits),
    L('code', o.code),
    L('tests', o.tests),
    L('spec', o.spec),
    '---',
    '## Regras',
    '',
    ...(o.rules ?? []),
    '',
    '## Integrações',
    '',
    ...(o.integrations ?? [
      ...(o.depends_on ?? []).map((t) => `- → ${t}`),
      ...(o.emits ?? []).map((t) => `- ⇢ ${t}`),
    ]),
    '',
    ...(o.divergences ? ['## Divergências e questões em aberto', ''] : []),
    '## Histórico',
    '',
    ...(o.history ?? ['- 2026-01-01 · criado']),
    '',
  ].join('\n');
}

const BASE = [
  { id: 'booking', prefix: 'BKG', depends_on: ['availability'], emits: ['notifier'], code: ['src/booking.ts'], tests: ['test/booking.test.ts'], rules: ['- **BKG-001** Marca. → `src/booking.ts#createBooking`', '- ~~BKG-002~~ (removida em 2026-01-02: obsoleta)'] },
  { id: 'availability', prefix: 'AVL', code: ['src/slots'], rules: ['- **AVL-001** Slots. → `src/slots/find.ts#findSlots`'] },
  { id: 'notifier', module: 'ordering', prefix: 'NTF', code: ['src/notifier.ts'] },
];
const FILES = {
  'src/booking.ts': 'export function createBooking() {}\n',
  'src/slots/find.ts': 'export const findSlots = 1;\n',
  'src/notifier.ts': 'export {};\n',
  'src/orphan/other.ts': 'export {};\n',
  'test/booking.test.ts': '// t\n',
};

function git(root, ...args) {
  return execFileSync('git', args, {
    cwd: root, encoding: 'utf8', stdio: 'pipe',
    env: { ...process.env, GIT_AUTHOR_NAME: 't', GIT_AUTHOR_EMAIL: 't@t', GIT_COMMITTER_NAME: 't', GIT_COMMITTER_EMAIL: 't@t' },
  }).trim();
}

function write(root, rel, text) {
  mkdirSync(dirname(join(root, rel)), { recursive: true });
  writeFileSync(join(root, rel), text);
}

/** Temp git repo with a built, committed brain. */
function makeRepo({ nodes = BASE, files = FILES, config = CONFIG, build = true } = {}) {
  const root = mkdtempSync(join(tmpdir(), 'brain-test-'));
  tmps.push(root);
  git(root, 'init', '-q');
  write(root, 'docs/brain/brain.config.json', JSON.stringify(config));
  for (const [p, c] of Object.entries(files)) write(root, p, c);
  for (const n of nodes) write(root, `docs/brain/nodes/${n.id}.md`, nodeMd(n));
  if (build) rebuild(root, config);
  git(root, 'add', '-A');
  git(root, '-c', 'commit.gpgsign=false', 'commit', '-qm', 'init');
  return root;
}

function rebuild(root, config = CONFIG) {
  const cfg = loadConfig(root);
  const { nodes } = loadNodes(root, cfg);
  write(root, 'docs/brain/INDEX.md', buildIndexMd(nodes, cfg));
  write(root, 'docs/brain/graph.json', buildGraphJson(nodes, cfg));
}

const run = (root) => runCheck(root, loadConfig(root));
const codes = (r) => r.errors.map((e) => e.code);
function commit(root, msg) {
  git(root, 'add', '-A');
  git(root, '-c', 'commit.gpgsign=false', 'commit', '-qm', msg);
}

function withNode(id, patch) {
  return BASE.map((n) => (n.id === id ? { ...n, ...patch } : n));
}

// --- check: clean and each error code -------------------------------------------------------

test('consistent brain passes', () => {
  const r = run(makeRepo());
  assert.deepEqual(r.errors, []);
  assert.equal(r.ok, true);
  assert.equal(r.nodeCount, 3);
});

test('PARSE: no frontmatter and bad YAML', () => {
  const root = makeRepo();
  write(root, 'docs/brain/nodes/x.md', '# no fm\n');
  write(root, 'docs/brain/nodes/y.md', '---\nid: y\ntitle: [oops\n---\n');
  const r = run(root);
  assert.equal(r.errors.filter((e) => e.code === 'PARSE').length, 2);
  assert.match(r.errors.find((e) => e.node.endsWith('y.md')).message, /line 3/);
});

test('SCHEMA: unknown key, bad module, bad prefix, bad id', () => {
  const root = makeRepo();
  write(root, 'docs/brain/nodes/z.md', '---\nid: Z\ntitle: t\nmodule: nope\nprefix: abc\nextra: 1\n---\n');
  const m = run(root).errors.find((e) => e.code === 'SCHEMA').message;
  for (const s of ['extra: unknown key', 'module: "nope"', 'prefix: "abc"', 'id: use kebab-case']) assert.ok(m.includes(s), s);
});

test('ID_MISMATCH', () => {
  const root = makeRepo();
  write(root, 'docs/brain/nodes/availability.md', nodeMd({ id: 'slots', prefix: 'AVL', code: ['src/slots'] }));
  assert.ok(codes(run(root)).includes('ID_MISMATCH'));
});

test('SECTION_MISSING', () => {
  const root = makeRepo();
  write(root, 'docs/brain/nodes/notifier.md', nodeMd(BASE[2]).replace('## Histórico', '## Outra'));
  assert.ok(codes(run(root)).includes('SECTION_MISSING'));
});

test('RULE_PREFIX, RULE_NO_ANCHOR, ANCHOR_EMPTY_SYMBOL', () => {
  const root = makeRepo({
    nodes: withNode('booking', { rules: ['- **AVL-009** x → `src/booking.ts#createBooking`', '- **BKG-003** sem âncora', '- **BKG-004** x → `src/booking.ts#`'] }),
    build: true,
  });
  const c = codes(run(root));
  for (const k of ['RULE_PREFIX', 'RULE_NO_ANCHOR', 'ANCHOR_EMPTY_SYMBOL']) assert.ok(c.includes(k), k);
});

test('ANCHOR_MISSING_PATH, ANCHOR_SYMBOL_ON_DIR, ANCHOR_SYMBOL_NOT_FOUND', () => {
  const root = makeRepo({
    nodes: withNode('booking', { rules: ['- **BKG-001** a → `src/gone.ts#x`', '- **BKG-003** b → `src/slots#x`', '- **BKG-004** c → `src/booking.ts#nope`'] }),
  });
  const c = codes(run(root));
  for (const k of ['ANCHOR_MISSING_PATH', 'ANCHOR_SYMBOL_ON_DIR', 'ANCHOR_SYMBOL_NOT_FOUND']) assert.ok(c.includes(k), k);
});

test('removed rule needs no anchor; prose arrow is not an anchor', () => {
  const root = makeRepo({ nodes: withNode('booking', { rules: ['- **BKG-001** a → b then c → `src/booking.ts`'] }) });
  assert.deepEqual(run(root).errors, []);
  const r2 = makeRepo({ nodes: withNode('booking', { rules: ['- **BKG-001** vai → para sempre'] }) });
  assert.ok(codes(run(r2)).includes('RULE_NO_ANCHOR'));
});

test('EDGE_SELF, EDGE_UNKNOWN', () => {
  const root = makeRepo({ nodes: withNode('booking', { depends_on: ['booking', 'ghost'] }) });
  const c = codes(run(root));
  assert.ok(c.includes('EDGE_SELF') && c.includes('EDGE_UNKNOWN'));
});

test('EDGE_NO_INTEGRATION and INTEGRATION_NO_EDGE', () => {
  const a = makeRepo({ nodes: withNode('booking', { integrations: ['- ⇢ notifier'] }) });
  assert.ok(codes(run(a)).includes('EDGE_NO_INTEGRATION'));
  const b = makeRepo({ nodes: withNode('booking', { integrations: ['- → availability', '- ⇢ notifier', '- → notifier'] }) });
  assert.ok(codes(run(b)).includes('INTEGRATION_NO_EDGE'));
});

test('CODE_MISSING, TESTS_MISSING', () => {
  const root = makeRepo({ nodes: withNode('booking', { code: ['src/none.ts'], tests: ['test/none.ts'] }) });
  const c = codes(run(root));
  assert.ok(c.includes('CODE_MISSING') && c.includes('TESTS_MISSING'));
});

test('HISTORY_TOO_LONG', () => {
  const root = makeRepo({ nodes: withNode('booking', { history: Array.from({ length: 6 }, (_, i) => `- 2026-01-0${i + 1} · e`) }) });
  assert.ok(codes(run(root)).includes('HISTORY_TOO_LONG'));
});

test('NODE_OVER_BUDGET and INDEX_OVER_BUDGET', () => {
  const root = makeRepo({ nodes: withNode('booking', { history: ['- ' + 'x'.repeat(5000)] }) });
  assert.ok(codes(run(root)).includes('NODE_OVER_BUDGET'));
  const small = makeRepo({ config: { ...CONFIG, budgets: { index: 10 } } });
  assert.ok(codes(run(small)).includes('INDEX_OVER_BUDGET'));
});

test('PREFIX_DUPLICATE and RULE_DUPLICATE', () => {
  const root = makeRepo({ nodes: withNode('availability', { prefix: 'BKG', rules: ['- **BKG-001** dup → `src/slots/find.ts#findSlots`'] }) });
  const c = codes(run(root));
  assert.ok(c.includes('PREFIX_DUPLICATE') && c.includes('RULE_DUPLICATE'));
});

test('GENERATED_MISSING and GENERATED_STALE (and CRLF tolerance)', () => {
  const root = makeRepo();
  const idx = readFileSync(join(root, 'docs/brain/INDEX.md'), 'utf8');
  writeFileSync(join(root, 'docs/brain/INDEX.md'), idx.replace(/\n/g, '\r\n'));
  assert.deepEqual(run(root).errors, []);
  writeFileSync(join(root, 'docs/brain/INDEX.md'), idx + 'x');
  rmSync(join(root, 'docs/brain/graph.json'));
  const c = codes(run(root));
  assert.ok(c.includes('GENERATED_STALE') && c.includes('GENERATED_MISSING'));
});

test('CYCLE is a warning only', () => {
  const root = makeRepo({
    nodes: [
      { id: 'a', prefix: 'AAA', depends_on: ['b'] },
      { id: 'b', prefix: 'BBB', depends_on: ['a'] },
    ],
    files: {},
  });
  const r = run(root);
  assert.equal(r.ok, true);
  assert.equal(r.warnings[0].code, 'CYCLE');
  assert.deepEqual(findCycles(loadNodes(root, loadConfig(root)).nodes), [['a', 'b', 'a']]);
});

test('anchorMode word requires word boundaries', () => {
  const files = { ...FILES, 'src/booking.ts': 'export function createBookingX() {}\n' };
  const sub = makeRepo({ files });
  assert.deepEqual(run(sub).errors, []);
  const word = makeRepo({ files, config: { ...CONFIG, anchorMode: 'word' } });
  assert.ok(codes(run(word)).includes('ANCHOR_SYMBOL_NOT_FOUND'));
  const ok = makeRepo({ config: { ...CONFIG, anchorMode: 'word' } });
  assert.deepEqual(run(ok).errors, []);
});

// --- coupling, waiver, orphans --------------------------------------------------------------

test('coupling: changed code without node update is an error; updating the node clears it', () => {
  const root = makeRepo();
  const base = git(root, 'rev-parse', 'HEAD');
  write(root, 'src/slots/find.ts', 'export const findSlots = 2;\n');
  const r = runCheck(root, loadConfig(root), { since: base });
  assert.deepEqual(r.errors.map((e) => [e.code, e.node]), [['COUPLING_STALE', 'docs/brain/nodes/availability.md']]);
  write(root, 'docs/brain/nodes/availability.md', nodeMd(BASE[1]).replace('criado', 'criado e mudou'));
  rebuild(root);
  assert.equal(runCheck(root, loadConfig(root), { since: base }).ok, true);
});

test('coupling: waiver in commit log dispenses (notice)', () => {
  const root = makeRepo();
  const base = git(root, 'rev-parse', 'HEAD');
  write(root, 'src/slots/find.ts', 'export const findSlots = 2;\n');
  commit(root, 'refactor\n\nBrain: n/a');
  const cfg = loadConfig(root);
  const r = runCheck(root, cfg, { since: base });
  assert.equal(r.ok, true);
  assert.ok(r.notices.some((n) => n.includes('waived')));
});

test('coupling: anchor paths and untracked files count; test files too', () => {
  const root = makeRepo();
  const base = git(root, 'rev-parse', 'HEAD');
  write(root, 'test/booking.test.ts', '// changed\n');
  write(root, 'src/slots/new-untracked.ts', 'x\n');
  const r = runCheck(root, loadConfig(root), { since: base });
  assert.deepEqual(r.errors.map((e) => e.node).sort(), ['docs/brain/nodes/availability.md', 'docs/brain/nodes/booking.md']);
});

test('since: empty / zeros ref is a notice; unknown ref is an error', () => {
  const root = makeRepo();
  const cfg = loadConfig(root);
  for (const ref of ['', '0000000000000000000000000000000000000000']) {
    const r = runCheck(root, cfg, { since: ref });
    assert.equal(r.ok, true);
    assert.equal(r.notices.length, 1);
  }
  const bad = runCheck(root, cfg, { since: 'does-not-exist' });
  assert.deepEqual(codes(bad), ['REF_INVALID']);
});

test('domain orphans: warning, error with --phase, waived by commit', () => {
  const root = makeRepo();
  const base = git(root, 'rev-parse', 'HEAD');
  write(root, 'src/orphan/other.ts', 'export const y = 1;\n');
  const cfg = loadConfig(root);
  const warn = runCheck(root, cfg, { since: base });
  assert.equal(warn.ok, true);
  assert.equal(warn.warnings[0].code, 'DOMAIN_ORPHAN');
  assert.match(warn.warnings[0].message, /src\/orphan\/other\.ts/);
  const phase = runCheck(root, cfg, { since: base, phase: true });
  assert.deepEqual(codes(phase), ['DOMAIN_ORPHAN']);
  commit(root, 'wip\n\nBrain: n/a');
  const waived = runCheck(root, cfg, { since: base, phase: true });
  assert.equal(waived.ok, true);
  assert.equal(waived.warnings.length, 0);
});

test('files outside domainPaths are not orphans; claimed files are not orphans', () => {
  const root = makeRepo({ files: { ...FILES, 'docs/x.md': 'a' } });
  const base = git(root, 'rev-parse', 'HEAD');
  write(root, 'docs/x.md', 'b');
  const r = runCheck(root, loadConfig(root), { since: base, phase: true });
  assert.equal(r.warnings.length + r.errors.length, 0);
});

test('git helpers: changedFiles uses / paths and includes untracked', () => {
  const root = makeRepo();
  const base = git(root, 'rev-parse', 'HEAD');
  write(root, 'src/slots/deep/new.ts', 'x');
  assert.ok(changedFiles(root, base).has('src/slots/deep/new.ts'));
});

// --- config, utils --------------------------------------------------------------------------

test('config defaults and validation', () => {
  const root = mkdtempSync(join(tmpdir(), 'brain-cfg-'));
  tmps.push(root);
  write(root, 'docs/brain/brain.config.json', '{}');
  const c = loadConfig(root);
  assert.equal(c.language, 'en');
  assert.equal(c.sections.rules, 'Rules');
  assert.equal(c.prefixPattern, '^[A-Z]{3}$');
  assert.equal(c.waiver, 'Brain: n/a');
  assert.equal(c.anchorMode, 'substring');
  assert.deepEqual([c.budgets.charsPerToken, c.budgets.node, c.budgets.index], [2.1, 2105, 3238]);
  write(root, 'docs/brain/brain.config.json', JSON.stringify({ ...CONFIG, budgets: { charsPerToken: 3.4 } }));
  const old = loadConfig(root).budgets; // a config from v0.2 keeps the limits it had
  assert.deepEqual([old.charsPerToken, old.node, old.index], [3.4, 1300, 2000]);
  assert.equal(findRoot(join(root, 'docs'), undefined), root);
  write(root, 'docs/brain/brain.config.json', '{"anchorMode":"x"}');
  assert.throws(() => loadConfig(root), ConfigError);
  write(root, 'docs/brain/brain.config.json', '{bad');
  assert.throws(() => loadConfig(root), /not valid JSON/);
  assert.throws(() => findRoot(tmpdir() + '/nonexistent-dir-xyz', undefined), ConfigError);
});

test('utils: estimateTokens, matchesEntry, writeJsonSorted', () => {
  assert.equal(estimateTokens('a'.repeat(34), 3.4), 10);
  assert.equal(estimateTokens(''), 0);
  assert.ok(matchesEntry('a/b/c.ts', 'a/b/') && matchesEntry('a/b', 'a/b') && !matchesEntry('a/bc', 'a/b'));
  const d = mkdtempSync(join(tmpdir(), 'brain-json-'));
  tmps.push(d);
  writeJsonSorted(join(d, 'sub/x.json'), { b: 1, a: { d: 1, c: [{ z: 1, y: 2 }] } });
  assert.equal(readFileSync(join(d, 'sub/x.json'), 'utf8'), '{\n  "a": {\n    "c": [\n      {\n        "y": 2,\n        "z": 1\n      }\n    ],\n    "d": 1\n  },\n  "b": 1\n}\n');
});

// --- build, impact, CLI ---------------------------------------------------------------------

test('build is deterministic and graph shape/order are right', () => {
  const root = makeRepo();
  const cfg = loadConfig(root);
  const a = loadNodes(root, cfg).nodes;
  const b = [...a].reverse();
  assert.equal(buildIndexMd(a, cfg), buildIndexMd(b, cfg));
  assert.equal(buildGraphJson(a, cfg), buildGraphJson(b, cfg));
  const g = JSON.parse(buildGraphJson(a, cfg));
  assert.deepEqual(g.nodes.map((n) => n.id), ['availability', 'booking', 'notifier']);
  assert.deepEqual(g.nodes[1].rules, ['BKG-001']);
  assert.deepEqual(g.nodes[1].removedRules, ['BKG-002']);
  assert.deepEqual(g.edges.map((e) => `${e.from}>${e.to}:${e.type}`), ['booking>availability:depends_on', 'booking>notifier:emits']);
  const idx = buildIndexMd(a, cfg);
  assert.match(idx, /3 nós, 2 regras ativas\./);
  assert.match(idx, /subgraph mod_scheduling\["Agenda"\]/);
  assert.match(idx, /booking --> availability/);
  assert.match(idx, /booking -\.-> notifier/);
});

test('impact: neighbours, depth, budget and omitted', () => {
  const root = makeRepo();
  const cfg = loadConfig(root);
  const { nodes } = loadNodes(root, cfg);
  const full = impact(nodes, cfg, 'booking', { depth: 1, budget: 3000 });
  assert.deepEqual(full.blocks.map((b) => b.id), ['booking', 'availability', 'notifier']);
  assert.match(full.blocks[0].text, /^booking — booking \(scheduling\)\n {2}\*\*BKG-001\*\*/);
  assert.doesNotMatch(full.blocks[0].text, /BKG-002/);
  assert.deepEqual(full.omitted, []);
  const d0 = impact(nodes, cfg, 'booking', { depth: 0 });
  assert.deepEqual(d0.blocks.map((b) => b.id), ['booking']);
  const tight = impact(nodes, cfg, 'booking', { depth: 1, budget: 1 });
  assert.deepEqual(tight.blocks.map((b) => b.id), ['booking']);
  assert.deepEqual(tight.omitted, ['availability', 'notifier']);
  assert.equal(impact(nodes, cfg, 'nope').found, false);
  // depth 1 from a leaf sees the reverse edge
  assert.deepEqual(impact(nodes, cfg, 'availability').blocks.map((b) => b.id), ['availability', 'booking']);
});

function cli(root, ...args) {
  const r = spawnSync(process.execPath, [BRAIN, ...args], { cwd: root, encoding: 'utf8' });
  return { code: r.status, out: r.stdout, err: r.stderr };
}

test('CLI: version, usage errors, exit codes, --json', () => {
  const root = makeRepo();
  assert.equal(cli(root, 'version').out.trim(), 'project-setup 0.4.1');
  assert.equal(cli(root, 'nope').code, 2);
  assert.equal(cli(root, 'check', '--bogus').code, 2);
  assert.equal(cli(root, 'impact').code, 2);
  assert.equal(cli(root, 'impact', 'ghost').code, 2);
  assert.equal(cli(root, 'touched').code, 2);
  assert.equal(cli(tmpdir(), 'check', '--root', join(tmpdir(), 'no-such-dir-zz')).code, 2);
  const ok = cli(root, 'check', '--json');
  assert.equal(ok.code, 0);
  assert.deepEqual(Object.keys(JSON.parse(ok.out)), ['ok', 'errors', 'warnings', 'notices']);
  rmSync(join(root, 'docs/brain/INDEX.md'));
  const bad = cli(root, 'check', '--json');
  assert.equal(bad.code, 1);
  assert.equal(JSON.parse(bad.out).errors[0].code, 'GENERATED_MISSING');
});

test('CLI: build writes, --dry-run does not, --out-dir redirects', () => {
  const root = makeRepo({ build: false });
  const dry = cli(root, 'build', '--dry-run');
  assert.equal(dry.code, 0);
  assert.match(dry.out, /would write .*INDEX\.md \(new\)/);
  assert.equal(cli(root, 'check').code, 1);
  const out = join(root, 'out-x');
  assert.equal(cli(root, 'build', '--out-dir', out).code, 0);
  assert.match(readFileSync(join(out, 'INDEX.md'), 'utf8'), /3 nós/);
  assert.equal(cli(root, 'build').code, 0);
  assert.match(cli(root, 'build').out, /\(unchanged\)/);
  assert.equal(cli(root, 'check').code, 0);
});

test('CLI: touched lists nodes and orphans; impact prints omitted', () => {
  const root = makeRepo();
  const base = git(root, 'rev-parse', 'HEAD');
  write(root, 'src/booking.ts', 'export function createBooking() { }\n');
  write(root, 'src/orphan/other.ts', 'export const q = 1;\n');
  const t = JSON.parse(cli(root, 'touched', '--since', base, '--json').out);
  assert.deepEqual(t.nodes, ['booking']);
  assert.deepEqual(t.orphans, ['src/orphan/other.ts']);
  const human = cli(root, 'touched', '--since', base);
  assert.match(human.out, /nodes: booking/);
  const imp = cli(root, 'impact', 'booking', '--budget', '1');
  assert.match(imp.out, /omitted: availability, notifier/);
});

test('CLI: --config with --root reads an external config', () => {
  const root = makeRepo();
  const cfgPath = join(tmpdir(), `brain-ext-${Date.now()}.json`);
  tmps.push(cfgPath);
  writeFileSync(cfgPath, JSON.stringify({ ...CONFIG, modules: { scheduling: 'Agenda', ordering: 'Ped' } }));
  const r = cli(root, 'check', '--root', root, '--config', cfgPath);
  assert.equal(r.code, 1); // INDEX has the old label
  assert.match(r.err, /GENERATED_STALE/);
});

test('normPath and matchesEntry handle ./ and trailing /', async () => {
  const { normPath } = await import('../lib/fsutil.mjs');
  assert.equal(normPath('./src//'), 'src');
  assert.equal(normPath('.\\a\\b.ts'), 'a/b.ts');
  assert.ok(matchesEntry('src/a.ts', './src'));
  assert.ok(matchesEntry('./src/a.ts', 'src/'));
});

test('coupling works with ./-prefixed code and anchors', () => {
  const root = makeRepo({ nodes: withNode('availability', { code: ['./src/slots/'], rules: ['- **AVL-001** S. → `./src/slots/find.ts#findSlots`'] }) });
  assert.deepEqual(run(root).errors, []);
  const base = git(root, 'rev-parse', 'HEAD');
  write(root, 'src/slots/find.ts', 'export const findSlots = 3;\n');
  assert.deepEqual(codes(runCheck(root, loadConfig(root), { since: base })), ['COUPLING_STALE']);
});

test('RULE_MALFORMED: short number, 4 digits, lowercase prefix', () => {
  const root = makeRepo({
    nodes: withNode('booking', { rules: ['- **BKG-001** ok → `src/booking.ts`', '- **BKG-01** a → `src/booking.ts`', '- **BKG-1000** b → `src/booking.ts`', '- **bkg-002** c → `src/booking.ts`', '- ~~BKG-3~~ x'] }),
  });
  assert.equal(run(root).errors.filter((e) => e.code === 'RULE_MALFORMED').length, 4);
});

test('git: filenames with " -> ", quotes and renames', () => {
  const root = makeRepo();
  const base = git(root, 'rev-parse', 'HEAD');
  const odd = process.platform === 'win32' ? ['src/a b.ts'] : ['src/a -> b.ts', 'src/q"uote.ts']; // Windows forbids > and "
  for (const f of odd) write(root, f, 'x');
  git(root, 'mv', 'src/notifier.ts', 'src/notifier2.ts');
  const c = changedFiles(root, base);
  for (const f of [...odd, 'src/notifier2.ts', 'src/notifier.ts']) assert.ok(c.has(f), f);
});

test('RULE_MALFORMED: mismatched delimiters', () => {
  const root = makeRepo({ nodes: withNode('booking', { rules: ['- **BKG-001** ok → `src/booking.ts`', '- **BKG-002~~ x', '- ~~BKG-003** y'] }) });
  assert.equal(run(root).errors.filter((e) => e.code === 'RULE_MALFORMED').length, 2);
});

test('domainPaths "." and "./" mean the repo root', () => {
  for (const d of ['.', './']) {
    const root = makeRepo({ config: { ...CONFIG, domainPaths: [d] }, files: { ...FILES, 'lib/x.ts': 'a' } });
    const base = git(root, 'rev-parse', 'HEAD');
    write(root, 'lib/x.ts', 'b');
    const r = runCheck(root, loadConfig(root), { since: base, phase: true });
    assert.deepEqual(codes(r), ['DOMAIN_ORPHAN'], d);
  }
});

test('graph.json comparison ignores key order but not content', () => {
  const root = makeRepo();
  const p = join(root, 'docs/brain/graph.json');
  const g = JSON.parse(readFileSync(p, 'utf8'));
  const reorder = (o) => Array.isArray(o) ? o.map(reorder) : o && typeof o === 'object' ? Object.fromEntries(Object.keys(o).sort().reverse().map((k) => [k, reorder(o[k])])) : o;
  writeFileSync(p, JSON.stringify(reorder(g)));
  assert.deepEqual(run(root).errors, []);
  g.nodes[0].title = 'changed';
  writeFileSync(p, JSON.stringify(g));
  assert.deepEqual(codes(run(root)), ['GENERATED_STALE']);
});
