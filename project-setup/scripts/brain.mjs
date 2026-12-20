// project-setup v0.1.0
import { execSync } from 'node:child_process';
import { existsSync, readFileSync } from 'node:fs';
import { join, resolve } from 'node:path';
import { pathToFileURL } from 'node:url';
import { runCheck, domainOrphans, touchedNodes } from './lib/check.mjs';
import { ConfigError, findRoot, loadConfig } from './lib/config.mjs';
import { EXIT, parseArgs, printReport, UsageError } from './lib/cli.mjs';
import { normalizeEol, toPosix, VERSION, writeText } from './lib/fsutil.mjs';
import { changedFiles, isNullRef, refExists } from './lib/git.mjs';
import { buildGraphJson, buildIndexMd, impact } from './lib/graph.mjs';
import { loadNodes } from './lib/node.mjs';

const USAGE = `usage:
  brain.mjs build   [--out-dir <dir>] [--dry-run] [--json]
  brain.mjs check   [--since <ref>] [--phase] [--json]
  brain.mjs impact  <id> [--depth 1] [--budget 3000] [--json]
  brain.mjs touched --since <ref> [--json]
  brain.mjs version
common: [--root <dir>] [--config <file>]`;

const COMMON = ['root', 'config'];

function context(flags) {
  // --config without --root: the current directory is the root (the config may live elsewhere).
  const root = flags.root ? findRoot(process.cwd(), flags.root) : flags.config ? resolve(process.cwd()) : findRoot(process.cwd());
  return { root, config: loadConfig(root, flags.config) };
}

function cmdBuild(args) {
  const { flags, positionals } = parseArgs(args, { booleans: ['dry-run', 'json'], strings: ['out-dir', ...COMMON] });
  if (positionals.length) throw new UsageError(`unexpected argument: ${positionals[0]}`);
  const { root, config } = context(flags);
  const { nodes, errors } = loadNodes(root, config);
  if (errors.length > 0) {
    for (const e of errors) console.error(`x [${e.code}] ${e.file}: ${e.message}`);
    console.error(`\nbuild aborted: ${errors.length} node(s) failed to parse. Run \`brain.mjs check\`.`);
    return EXIT.FAIL;
  }
  const outDir = flags['out-dir'] ? resolve(flags['out-dir']) : join(root, config.paths.brain);
  const outputs = [
    ['INDEX.md', buildIndexMd(nodes, config)],
    ['graph.json', buildGraphJson(nodes, config)],
  ];
  const results = [];
  for (const [name, content] of outputs) {
    const abs = join(outDir, name);
    const prev = existsSync(abs) ? readFileSync(abs, 'utf8') : null;
    const status = prev === null ? 'new' : normalizeEol(prev) === content ? 'unchanged' : 'changed';
    if (!flags['dry-run']) writeText(abs, content);
    results.push({ path: toPosix(abs), status });
  }
  if (!flags['dry-run'] && config.format) {
    try {
      execSync(`${config.format} ${results.map((r) => JSON.stringify(r.path)).join(' ')}`, { cwd: root, stdio: 'pipe' });
    } catch (err) {
      console.error(`format command failed: ${err.message}`);
      return EXIT.FAIL;
    }
  }
  if (flags.json) {
    process.stdout.write(`${JSON.stringify({ ok: true, dryRun: !!flags['dry-run'], files: results }, null, 2)}\n`);
  } else {
    for (const r of results) console.log(`${flags['dry-run'] ? 'would write' : 'wrote'} ${r.path} (${r.status})`);
    console.log(`${nodes.length} node(s).`);
  }
  return EXIT.OK;
}

function cmdCheck(args) {
  const { flags, positionals } = parseArgs(args, { booleans: ['phase', 'json'], strings: ['since', ...COMMON] });
  if (positionals.length) throw new UsageError(`unexpected argument: ${positionals[0]}`);
  const { root, config } = context(flags);
  const result = runCheck(root, config, { since: flags.since, phase: !!flags.phase });
  return printReport(result, { json: !!flags.json, label: 'brain:check', extra: ` in ${result.nodeCount} node(s)` });
}

function cmdImpact(args) {
  const { flags, positionals } = parseArgs(args, { booleans: ['json'], strings: ['depth', 'budget', ...COMMON] });
  if (positionals.length !== 1) throw new UsageError('impact needs exactly one <id>');
  const depth = flags.depth === undefined ? 1 : Number(flags.depth);
  const budget = flags.budget === undefined ? 3000 : Number(flags.budget);
  if (!Number.isInteger(depth) || depth < 0) throw new UsageError('--depth must be a non-negative integer');
  if (!Number.isFinite(budget) || budget <= 0) throw new UsageError('--budget must be a positive number');
  const { root, config } = context(flags);
  const { nodes } = loadNodes(root, config);
  const r = impact(nodes, config, positionals[0], { depth, budget });
  if (!r.found) throw new UsageError(`unknown node: ${positionals[0]}`);
  if (flags.json) {
    process.stdout.write(`${JSON.stringify({ ok: true, nodes: r.blocks, omitted: r.omitted }, null, 2)}\n`);
  } else {
    console.log(r.blocks.map((b) => b.text).join('\n\n'));
    if (r.omitted.length) console.log(`\nomitted: ${r.omitted.join(', ')}`);
  }
  return EXIT.OK;
}

function cmdTouched(args) {
  const { flags, positionals } = parseArgs(args, { booleans: ['json'], strings: ['since', ...COMMON] });
  if (positionals.length) throw new UsageError(`unexpected argument: ${positionals[0]}`);
  if (flags.since === undefined) throw new UsageError('touched needs --since <ref>');
  const { root, config } = context(flags);
  const notices = [];
  const errors = [];
  let touched = [];
  let orphans = [];
  if (isNullRef(flags.since)) {
    notices.push(`--since "${flags.since || '(empty)'}" is empty or the all-zeros SHA: nothing to compare against.`);
  } else if (!refExists(root, flags.since)) {
    errors.push({ node: config.paths.brain, code: 'REF_INVALID', message: `--since "${flags.since}" does not exist in git` });
  } else {
    const { nodes } = loadNodes(root, config);
    const changed = changedFiles(root, flags.since);
    touched = touchedNodes(changed, nodes);
    orphans = domainOrphans(changed, nodes, config);
  }
  const ok = errors.length === 0;
  if (flags.json) {
    process.stdout.write(`${JSON.stringify({ ok, nodes: touched, orphans, errors, warnings: [], notices }, null, 2)}\n`);
  } else {
    for (const n of notices) console.log(`i ${n}`);
    for (const e of errors) console.error(`x [${e.code}] ${e.node}: ${e.message}`);
    if (ok) {
      console.log(`nodes: ${touched.join(', ') || '(none)'}`);
      console.log(`orphans: ${orphans.join(', ') || '(none)'}`);
    }
  }
  return ok ? EXIT.OK : EXIT.FAIL;
}

export function main(argv) {
  const [cmd, ...rest] = argv;
  try {
    switch (cmd) {
      case 'version':
        console.log(`project-setup ${VERSION}`);
        return EXIT.OK;
      case 'build':
        return cmdBuild(rest);
      case 'check':
        return cmdCheck(rest);
      case 'impact':
        return cmdImpact(rest);
      case 'touched':
        return cmdTouched(rest);
      default:
        throw new UsageError(cmd ? `unknown command: ${cmd}` : 'missing command');
    }
  } catch (err) {
    if (err instanceof UsageError || err instanceof ConfigError) {
      console.error(`error: ${err.message}`);
      if (err instanceof UsageError) console.error(USAGE);
      return EXIT.USAGE;
    }
    throw err;
  }
}

if (process.argv[1] && import.meta.url === pathToFileURL(resolve(process.argv[1])).href) {
  process.exitCode = main(process.argv.slice(2));
}
