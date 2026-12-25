// project-setup v0.4.1
// Shared helpers for gate/tokens tests: temp git repos with fake steps, services and evals.
import { spawn, spawnSync } from 'node:child_process';
import { mkdirSync, mkdtempSync, writeFileSync } from 'node:fs';
import { createServer } from 'node:net';
import { tmpdir } from 'node:os';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';

const HERE = dirname(fileURLToPath(import.meta.url));
export const SCRIPTS = join(HERE, '..', '..');
export const GATE = join(SCRIPTS, 'gate.mjs');
export const TOKENS = join(SCRIPTS, 'tokens.mjs');
export const BRAIN = join(SCRIPTS, 'brain.mjs');
/** Absolute node path, quoted, with forward slashes: safe inside shell commands on Windows. */
export const NODE = `"${process.execPath.replace(/\\/g, '/')}"`;

export function git(cwd, ...args) {
  const r = spawnSync('git', args, { cwd, encoding: 'utf8' });
  if (r.status !== 0) throw new Error(`git ${args.join(' ')} failed: ${r.stderr}`);
  return r.stdout.trim();
}

export function write(root, rel, text) {
  const abs = join(root, rel);
  mkdirSync(dirname(abs), { recursive: true });
  writeFileSync(abs, text);
}

const STEP_SCRIPTS = {
  'fake/pass.mjs': `console.log('pass ok');`,
  'fake/fail.mjs': `console.log('about to fail'); process.exit(1);`,
  'fake/noisy-fail.mjs': `for (let i = 1; i <= 500; i++) console.log('noisy line ' + i + ' lorem ipsum dolor sit amet'); process.exit(1);`,
  'fake/noisy-pass.mjs': `for (let i = 1; i <= 500; i++) console.log('noisy line ' + i + ' lorem ipsum dolor sit amet');`,
  'fake/echo-env.mjs': `console.log('VAL=' + (process.env[process.argv[2]] ?? '<unset>'));`,
  'fake/probe-leak.mjs': `console.log('connect postgres://admin:hunter2@db failed'); console.error('password=hunter2'); process.exit(1);`,
  'fake/probe-slow.mjs': `import { writeFileSync } from 'node:fs'; setTimeout(() => { writeFileSync(process.argv[2], 'late'); }, 3000);`,
  'fake/marker.mjs': `console.log('MARK=' + process.argv[2]);`,
  // fake eval: node fake/eval.mjs <mode> <reportPath>
  'fake/eval.mjs': `import { mkdirSync, writeFileSync } from 'node:fs';
import { dirname } from 'node:path';
const [mode, path] = process.argv.slice(2);
const w = (o) => { mkdirSync(dirname(path), { recursive: true }); writeFileSync(path, typeof o === 'string' ? o : JSON.stringify(o)); };
if (mode === 'valid') w({ selected: 2, ran: 2, passed: 2, tokens: 1000, costUsd: 0.5 });
else if (mode === 'empty') w({ selected: 0, ran: 0, passed: 0, tokens: 0, costUsd: 0 });
else if (mode === 'cost') w({ selected: 2, ran: 2, passed: 2, tokens: 1000, costUsd: 9 });
else if (mode === 'tokens') w({ selected: 2, ran: 2, passed: 2, tokens: 999999, costUsd: 0.1 });
else if (mode === 'nocost') w({ selected: 2, ran: 2, passed: 2, tokens: 1000 });
else if (mode === 'invalid') w('{not json');
else if (mode === 'missing') {}
console.log('eval mode ' + mode);`,
};

/**
 * Creates a temp git repo with a config, the fake step scripts and an initial commit.
 * `config` is merged over a minimal base. Returns {root, commit(msg), sha()}.
 */
export function makeRepo(config = {}, files = {}) {
  const root = mkdtempSync(join(tmpdir(), 'ps-gate-')).replace(/\\/g, '/');
  git(root, 'init', '-q');
  git(root, 'config', 'user.email', 't@example.com');
  git(root, 'config', 'user.name', 'T');
  git(root, 'config', 'core.autocrlf', 'false');
  write(root, '.gitignore', '.gate/\n');
  write(root, 'docs/brain/brain.config.json', JSON.stringify({ version: 1, ...config }, null, 2));
  for (const [rel, text] of Object.entries(STEP_SCRIPTS)) write(root, rel, text);
  for (const [rel, text] of Object.entries(files)) write(root, rel, text);
  const repo = {
    root,
    commit(msg = 'c') {
      git(root, 'add', '-A');
      git(root, 'commit', '-q', '--allow-empty', '-m', msg);
      return git(root, 'rev-parse', 'HEAD');
    },
    sha: () => git(root, 'rev-parse', 'HEAD'),
  };
  repo.commit('init');
  return repo;
}

export const run = (file, args, cwd) =>
  new Promise((resolve) => {
    const child = spawn(process.execPath, [file, ...args], { cwd });
    let stdout = '';
    let stderr = '';
    child.stdout.on('data', (d) => (stdout += d));
    child.stderr.on('data', (d) => (stderr += d));
    child.on('close', (status) => resolve({ status, stdout, stderr }));
  });

export const runGate = (root, ...args) => run(GATE, args, root);
export const runTokens = (root, ...args) => run(TOKENS, args, root);

/** Fake TCP service on a random port. */
export function listen() {
  return new Promise((resolve) => {
    const server = createServer((s) => s.destroy());
    server.listen(0, '127.0.0.1', () => resolve({ port: server.address().port, close: () => new Promise((r) => server.close(r)) }));
  });
}

/** A port nothing listens on. */
export async function closedPort() {
  const s = await listen();
  await s.close();
  return s.port;
}

export const step = (name, script, extra = {}) => ({ name, run: `${NODE} fake/${script}`, ...extra });
