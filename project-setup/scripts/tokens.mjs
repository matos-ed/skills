// project-setup v0.3.0
// Token estimates for the context files an agent loads, scenarios (typical vs naive) and budgets.
import { existsSync, readdirSync } from 'node:fs';
import { join, resolve } from 'node:path';
import { findRoot, loadConfig } from './lib/config.mjs';
import { EXIT, parseArgs, runCli, UsageError } from './lib/cli.mjs';
import { estimateTokens, normalizeEol, readText, stringifyJsonSorted, toPosix, VERSION, writeJsonSorted } from './lib/fsutil.mjs';
import { isMain } from './gate-lib.mjs';

const USAGE = `usage: tokens.mjs [--json] [--out-dir <dir>] [--dry-run] [--check] [--exact [--model <id>]] [--root <dir>] [--config <file>]
       tokens.mjs version`;

const COUNT_URL = 'https://api.anthropic.com/v1/messages/count_tokens';
export const DEFAULT_COUNT_MODEL = 'claude-haiku-5-5';

/**
 * Counter backed by Anthropic's count_tokens endpoint (native fetch, no dependency): returns
 * async (text) => tokens, minus the count of a one-character message (role markers). Close to
 * exact, still an approximation; `--exact` only prints it, tokens.json keeps the estimates.
 */
export async function createExactCounter(apiKey, model = DEFAULT_COUNT_MODEL, fetchImpl = globalThis.fetch) {
  if (typeof fetchImpl !== 'function') throw new Error('fetch is not available (Node >= 18 required)');
  const countOnce = async (text) => {
    const res = await fetchImpl(COUNT_URL, {
      method: 'POST',
      headers: { 'x-api-key': apiKey, 'anthropic-version': '2023-06-01', 'content-type': 'application/json' },
      body: JSON.stringify({ model, messages: [{ role: 'user', content: text }] }),
    });
    if (!res.ok) throw new Error(`count_tokens answered ${res.status}: ${String(await res.text()).slice(0, 200)}`);
    const body = await res.json();
    if (typeof body.input_tokens !== 'number') throw new Error('count_tokens answer has no input_tokens');
    return body.input_tokens;
  };
  const baseline = await countOnce('.');
  return async (text) => Math.max(0, (await countOnce(text)) - baseline);
}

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
  if (config.budgets.typical) add('typical', 'scenario:typical', config.budgets.typical, scenarios.typical.tokens);

  const files = Object.fromEntries([...all.values()].map((f) => [f.path, { chars: f.chars, tokens: f.tokens }]));
  return {
    files,
    nodes,
    phases,
    scenarios,
    budgets: {
      limits: { files: config.budgets.files, index: config.budgets.index, node: config.budgets.node, ...(config.budgets.typical ? { typical: config.budgets.typical } : {}) },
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

/** Why the committed tokens.json no longer describes the files ('' when it does, or when there is none). */
export function staleTokens(root, config, measured) {
  const rel = `${toPosix(config.paths.brain)}/tokens.json`;
  if (!existsSync(join(root, rel))) return '';
  let doc;
  try {
    doc = tokensDocument(measured ?? measureRepo(root, config));
  } catch {
    return ''; // a file that cannot be measured is for tokens.mjs to report, not for `brain check`
  }
  let old;
  try {
    old = JSON.parse(readText(join(root, rel)));
  } catch {
    old = null;
  }
  const same = (a, b) => stringifyJsonSorted({ v: a ?? null }) === stringifyJsonSorted({ v: b ?? null });
  // Only the keys this script writes: a project may add its own next to them.
  if (old && Object.keys(doc).every((k) => same(old[k], doc[k]))) return '';
  const paths = [...new Set([...Object.keys(old?.files ?? {}), ...Object.keys(doc.files)])].sort();
  const changed = paths.filter((p) => !same(old?.files?.[p], doc.files[p]));
  const what = changed.length ? `${changed.slice(0, 3).join(', ')}${changed.length > 3 ? ` and ${changed.length - 3} more` : ''}` : 'budgets or scenarios';
  return `${rel} is out of date (${what}); run \`${config.commands.tokens}\``;
}

async function main(argv) {
  if (argv[0] === 'version') {
    console.log(`project-setup ${VERSION}`);
    return EXIT.OK;
  }
  const { flags, positionals } = parseArgs(argv, {
    booleans: ['json', 'dry-run', 'check', 'exact', 'help'],
    strings: ['out-dir', 'root', 'config', 'model'],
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

  // --exact: optional, printed only. Sends each measured file to the count_tokens endpoint.
  let exact = null;
  if (flags.exact && !flags.json && !flags.check) {
    const key = process.env.ANTHROPIC_API_KEY;
    if (!key) console.log('i --exact: ANTHROPIC_API_KEY is not set; showing estimates only.');
    else {
      try {
        exact = await createExactCounter(key, flags.model || process.env.BRAIN_COUNT_MODEL || DEFAULT_COUNT_MODEL);
      } catch (err) {
        console.log(`i --exact failed (${err.message}); showing estimates only.`);
      }
    }
  }

  if (flags.json) {
    process.stdout.write(`${JSON.stringify(doc, null, 2)}\n`);
  } else {
    const { typical, naive, savingPct } = m.scenarios;
    if (!flags.check) {
      console.log(`Estimated tokens (chars / ${config.budgets.charsPerToken})${exact ? '; API~ = count_tokens (not written to tokens.json)' : ''}`);
      for (const [p, f] of Object.entries(m.files)) {
        let col = '';
        if (exact) {
          try {
            col = `  API~ ${String(await exact(normalizeEol(readText(join(root, p))))).padStart(7)}`;
          } catch (err) {
            col = `  API~ failed (${err.message})`;
            exact = null;
          }
        }
        console.log(`  ${p.padEnd(48)} ${String(f.tokens).padStart(7)}${col}`);
      }
    }
    console.log(`typical ${typical.tokens} (${typical.files.join(' + ') || '-'})`);
    console.log(`naive   ${naive.tokens} (${naive.files.join(' + ') || '-'})`);
    console.log(`saving  ${savingPct}%`);
    for (const r of failed) console.error(`x ${r.target}: ${r.tokens} > ${r.limit}`);
    console.log(`budgets: ${m.budgets.results.length - failed.length}/${m.budgets.results.length} ok`);
  }
  const stale = flags.check ? staleTokens(root, config, m) : '';
  if (stale) console.error(`! ${stale}`);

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

if (isMain(import.meta.url)) await runCli(main, USAGE);
