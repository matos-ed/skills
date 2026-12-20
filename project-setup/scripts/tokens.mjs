// project-setup v0.1.0
// Token estimates for the context files an agent loads, scenarios (typical vs naive) and budgets.
import { existsSync, readdirSync } from 'node:fs';
import { join, resolve } from 'node:path';
import { ConfigError, findRoot, loadConfig } from './lib/config.mjs';
import { EXIT, parseArgs, UsageError } from './lib/cli.mjs';
import { estimateTokens, normalizeEol, readText, toPosix, VERSION, writeJsonSorted } from './lib/fsutil.mjs';
import { isMain } from './gate-lib.mjs';

const USAGE = `usage: tokens.mjs [--json] [--out-dir <dir>] [--dry-run] [--check] [--root <dir>] [--config <file>]
       tokens.mjs version`;

function measureFile(root, path, cpt) {
  const abs = join(root, path);
  if (!existsSync(abs)) return null;
  const text = normalizeEol(readText(abs));
  return { path, chars: text.length, tokens: estimateTokens(text, cpt) };
}

function listMd(root, dir, filter = () => true) {
  const abs = join(root, dir);
  if (!existsSync(abs)) return [];
  return readdirSync(abs)
    .filter((f) => f.endsWith('.md') && filter(f))
    .sort()
    .map((f) => `${toPosix(dir)}/${f}`);
}

const bySizeDesc = (a, b) => b.tokens - a.tokens || (a.path < b.path ? -1 : a.path > b.path ? 1 : 0);

/** Expands `@largestNodes:N` / `@largestPhase`; plain entries are file paths. */
export function expandScenario(entries, { nodes, phases }) {
  const out = [];
  for (const entry of entries ?? []) {
    const m = /^@largestNodes:(\d+)$/.exec(entry);
    if (m) out.push(...[...nodes].sort(bySizeDesc).slice(0, Number(m[1])).map((f) => f.path));
    else if (entry === '@largestPhase') {
      const p = [...phases].sort(bySizeDesc)[0];
      if (p) out.push(p.path);
    } else out.push(toPosix(entry));
  }
  return [...new Set(out)];
}

/** Measures the repo against `config`. Pure (no writes). */
export function measureRepo(root, config) {
  const cpt = config.budgets.charsPerToken;
  const cache = new Map();
  const get = (path) => {
    if (!cache.has(path)) cache.set(path, measureFile(root, path, cpt));
    return cache.get(path);
  };
  const present = (paths) => paths.map(get).filter(Boolean);

  const nodes = present(listMd(root, config.paths.nodes));
  const phases = present(listMd(root, config.paths.ledger, (f) => f.startsWith('phase-')));
  const index = get(config.indexFile);
  const budgetFiles = Object.keys(config.budgets.files).sort();

  const scenarios = {};
  const scenarioFiles = new Set();
  for (const name of ['typical', 'naive']) {
    const files = present(expandScenario(config.tokens[name], { nodes, phases }));
    files.forEach((f) => scenarioFiles.add(f.path));
    scenarios[name] = { files: files.map((f) => f.path), tokens: files.reduce((s, f) => s + f.tokens, 0) };
  }
  const { typical, naive } = scenarios;
  scenarios.savingPct = naive.tokens > 0 ? Math.round((1 - typical.tokens / naive.tokens) * 1000) / 10 : 0;

  const all = new Map();
  for (const f of [...present(budgetFiles), ...(index ? [index] : []), ...nodes, ...phases, ...present([...scenarioFiles])]) {
    all.set(f.path, f);
  }

  const results = [];
  const add = (key, target, limit, tokens) => results.push({ key, target, limit, tokens, pass: tokens <= limit });
  for (const p of budgetFiles) if (get(p)) add('file', p, config.budgets.files[p], get(p).tokens);
  if (index) add('index', index.path, config.budgets.index, index.tokens);
  for (const n of nodes) add('node', n.path, config.budgets.node, n.tokens);

  const files = Object.fromEntries([...all.values()].map((f) => [f.path, { chars: f.chars, tokens: f.tokens }]));
  return {
    files,
    nodes,
    phases,
    scenarios,
    budgets: {
      limits: { files: config.budgets.files, index: config.budgets.index, node: config.budgets.node },
      results,
      pass: results.every((r) => r.pass),
    },
    method: `estimate: ceil(chars / ${cpt}), line endings normalized; not a tokenizer`,
  };
}

/** The object persisted as tokens.json. */
export function tokensDocument(m) {
  return { files: m.files, scenarios: m.scenarios, budgets: m.budgets, method: m.method };
}

function main(argv) {
  if (argv[0] === 'version') {
    console.log(`project-setup ${VERSION}`);
    return EXIT.OK;
  }
  const { flags, positionals } = parseArgs(argv, {
    booleans: ['json', 'dry-run', 'check', 'help'],
    strings: ['out-dir', 'root', 'config'],
  });
  if (flags.help) {
    console.log(USAGE);
    return EXIT.OK;
  }
  if (positionals.length) throw new UsageError(`unexpected argument: ${positionals[0]}`);
  const root = flags.root ? findRoot(process.cwd(), flags.root) : flags.config ? resolve(process.cwd()) : findRoot(process.cwd());
  const config = loadConfig(root, flags.config);
  const m = measureRepo(root, config);
  const doc = tokensDocument(m);
  const outDir = flags['out-dir'] ? resolve(flags['out-dir']) : join(root, config.paths.brain);
  const target = join(outDir, 'tokens.json');
  const failed = m.budgets.results.filter((r) => !r.pass);

  if (flags.json) {
    process.stdout.write(`${JSON.stringify(doc, null, 2)}\n`);
  } else {
    const { typical, naive, savingPct } = m.scenarios;
    if (!flags.check) {
      console.log(`Estimated tokens (chars / ${config.budgets.charsPerToken})`);
      for (const [p, f] of Object.entries(m.files)) console.log(`  ${p.padEnd(48)} ${String(f.tokens).padStart(7)}`);
    }
    console.log(`typical ${typical.tokens} (${typical.files.join(' + ') || '-'})`);
    console.log(`naive   ${naive.tokens} (${naive.files.join(' + ') || '-'})`);
    console.log(`saving  ${savingPct}%`);
    for (const r of failed) console.error(`x ${r.target}: ${r.tokens} > ${r.limit}`);
    console.log(`budgets: ${m.budgets.results.length - failed.length}/${m.budgets.results.length} ok`);
  }

  if (!flags['dry-run'] && !flags.check) {
    writeJsonSorted(target, doc);
    if (!flags.json) console.log(`-> ${toPosix(target)} written`);
  } else if (flags['dry-run'] && !flags.json) {
    console.log(`dry run: would write ${toPosix(target)} (${Object.keys(doc.files).length} files)`);
  }
  if (failed.length) {
    if (!flags.json) console.error(`${failed.length} budget(s) exceeded.`);
    return EXIT.FAIL;
  }
  return EXIT.OK;
}

if (isMain(import.meta.url)) {
  try {
    process.exitCode = main(process.argv.slice(2));
  } catch (err) {
    if (err instanceof UsageError || err instanceof ConfigError) {
      console.error(`error: ${err.message}`);
      if (err instanceof UsageError) console.error(USAGE);
      process.exitCode = EXIT.USAGE;
    } else throw err;
  }
}
