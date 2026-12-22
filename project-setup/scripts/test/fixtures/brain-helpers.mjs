// project-setup v0.3.0
// Shared helpers for the brain tests added in v0.2: temp git repos with a built, committed brain.
import { spawnSync } from 'node:child_process';
import { cpSync, mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { delimiter, dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { expectedGenerated } from '../../lib/check.mjs';
import { loadConfig } from '../../lib/config.mjs';
import { loadNodes } from '../../lib/node.mjs';

const HERE = dirname(fileURLToPath(import.meta.url));
export const SCRIPTS = join(HERE, '..', '..');
export const SKILL = join(SCRIPTS, '..');
export const BRAIN = join(SCRIPTS, 'brain.mjs');

const tmps = [];
export function cleanup() {
  for (const d of tmps) rmSync(d, { recursive: true, force: true });
}
export function tmp(prefix = 'ps2-') {
  const d = mkdtempSync(join(tmpdir(), prefix)).replace(/\\/g, '/');
  tmps.push(d);
  return d;
}

// The user's global git config (hooks path, templates, signing) must not leak into the tests.
const EMPTY_GLOBAL = join(tmp('ps2-gitcfg-'), 'gitconfig');
writeFileSync(EMPTY_GLOBAL, '');
export const GIT_ENV = {
  ...process.env,
  PATH: `${dirname(process.execPath)}${delimiter}${process.env.PATH ?? ''}`,
  GIT_CONFIG_GLOBAL: EMPTY_GLOBAL,
  GIT_AUTHOR_NAME: 't',
  GIT_AUTHOR_EMAIL: 't@t',
  GIT_COMMITTER_NAME: 't',
  GIT_COMMITTER_EMAIL: 't@t',
};

/** Runs git; returns {code, out, err}. */
export function gitRaw(root, args, env = GIT_ENV) {
  const r = spawnSync('git', args, { cwd: root, encoding: 'utf8', env });
  return { code: r.status, out: r.stdout ?? '', err: r.stderr ?? '' };
}

/** Runs git and throws on failure; returns trimmed stdout. */
export function git(root, ...args) {
  const r = gitRaw(root, args);
  if (r.code !== 0) throw new Error(`git ${args.join(' ')} failed (${r.code}): ${r.err}${r.out}`);
  return r.out.trim();
}

export function write(root, rel, text) {
  mkdirSync(dirname(join(root, rel)), { recursive: true });
  writeFileSync(join(root, rel), text);
}
export const read = (root, rel) => readFileSync(join(root, rel), 'utf8');

export const CONFIG = {
  version: 1,
  language: 'en',
  project: 'Shop',
  modules: { sales: 'Sales', infra: 'Infra' },
  domainPaths: ['src'],
  tests: { patterns: ['test/**/*.test.js'] },
};

export function nodeMd(o) {
  const L = (k, v) => `${k}: [${(v ?? []).join(', ')}]`;
  return [
    '---',
    `id: ${o.id}`,
    `title: ${o.title ?? o.id}`,
    `module: ${o.module ?? 'sales'}`,
    `prefix: ${o.prefix}`,
    L('depends_on', o.depends_on),
    L('emits', o.emits),
    L('code', o.code),
    L('tests', o.tests),
    L('spec', o.spec),
    ...(o.verified ? [`verified: ${o.verified}`] : []),
    '---',
    '## Rules',
    '',
    ...(o.rules ?? []),
    '',
    '## Integrations',
    '',
    ...[...(o.depends_on ?? []).map((t) => `- → ${t}`), ...(o.emits ?? []).map((t) => `- ⇢ ${t}`)],
    '',
    ...(o.divergences ? ['## Divergences and open questions', '', ...o.divergences, ''] : []),
    '## History',
    '',
    ...(o.history ?? ['- 2026-01-01 · created']),
    '',
  ].join('\n');
}

export const NODES = [
  { id: 'orders', prefix: 'ORD', depends_on: ['catalog'], emits: ['mailer'], code: ['src/orders.js'], tests: ['test/orders.test.js'], rules: ['- **ORD-001** An order has at least one line. → `src/orders.js#createOrder`', '- **ORD-002** Totals round once. → `src/orders.js#total`'] },
  { id: 'catalog', prefix: 'CAT', code: ['src/catalog'], rules: ['- **CAT-001** Prices come from the catalog. → `src/catalog/prices.js#priceOf`'] },
  { id: 'mailer', module: 'infra', prefix: 'MAI', code: ['src/mailer.js'], rules: ['- **MAI-001** One mail per order. → `src/mailer.js#send`'] },
];
export const FILES = {
  'src/orders.js': 'export function createOrder() {}\nexport const total = 1;\n',
  'src/catalog/prices.js': 'export function priceOf() {}\n',
  'src/mailer.js': 'export function send() {}\n',
  'test/orders.test.js': "test('[ORD-001] rejects an empty order', () => {});\n",
};

export function writeNode(root, o) {
  write(root, `docs/brain/nodes/${o.id}.md`, nodeMd(o));
}

/** Writes every generated file the config asks for (INDEX, graph.json, GRAPH.md in overview). */
export function rebuild(root) {
  const cfg = loadConfig(root);
  const { nodes } = loadNodes(root, cfg);
  for (const [rel, content] of expectedGenerated(nodes, cfg)) write(root, rel, content);
}

/** Temp git repo with a config, source files, nodes, a fresh build and (by default) one commit. */
export function makeRepo({ nodes = NODES, files = FILES, config = CONFIG, build = true, commit: doCommit = true } = {}) {
  const root = tmp('ps2-brain-');
  git(root, 'init', '-q');
  write(root, 'docs/brain/brain.config.json', JSON.stringify(config, null, 2));
  for (const [p, c] of Object.entries(files)) write(root, p, c);
  for (const n of nodes) writeNode(root, n);
  if (build) rebuild(root);
  if (doCommit) commit(root, 'init');
  return root;
}

export function commit(root, msg) {
  git(root, 'add', '-A');
  git(root, 'commit', '-q', '--no-verify', '-m', msg);
  return git(root, 'rev-parse', 'HEAD');
}

export const withNode = (id, patch, nodes = NODES) => nodes.map((n) => (n.id === id ? { ...n, ...patch } : n));

export function cli(root, ...args) {
  const r = spawnSync(process.execPath, [BRAIN, ...args], { cwd: root, encoding: 'utf8', env: GIT_ENV });
  return { code: r.status, out: r.stdout, err: r.stderr };
}

export function runScript(script, root, args, env = GIT_ENV) {
  const r = spawnSync(process.execPath, [script, ...args], { cwd: root, encoding: 'utf8', env });
  return { code: r.status, out: r.stdout, err: r.stderr };
}

/** Copies the skill scripts (without tests) into the repo, as the setup step does. */
export function installScripts(root, dir = 'tools/project-setup') {
  cpSync(SCRIPTS, join(root, dir), { recursive: true, filter: (src) => !/[\\/]test([\\/]|$)/.test(src.slice(SCRIPTS.length)) });
  return dir;
}

export const codes = (r) => r.errors.map((e) => e.code);
export const warnCodes = (r) => r.warnings.map((e) => e.code);
