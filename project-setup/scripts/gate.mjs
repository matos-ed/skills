// project-setup v0.4.0
// End-of-phase gate: runs the configured steps, logs to .gate/logs, prints a summary only.
import { appendFileSync, existsSync, mkdirSync, readFileSync, rmSync, writeFileSync } from 'node:fs';
import { join, resolve } from 'node:path';
import { runCheck } from './lib/check.mjs';
import { EXIT, parseArgs, runCli, UsageError } from './lib/cli.mjs';
import { findRoot, loadConfig } from './lib/config.mjs';
import { VERSION, writeJsonSorted } from './lib/fsutil.mjs';
import { changedFiles, isNullRef } from './lib/git.mjs';
import { hasWaiver, waiversSince } from './lib/waiver.mjs';
import {
  anyMatch, checkService, evaluateReport, isMain, ledgerEntry, localDate, readPhaseBase,
  runLogged, seconds, shortHead, substitute, tailLines, phaseNumber,
} from './gate-lib.mjs';
import { measureRepo, staleTokens } from './tokens.mjs';

const USAGE = `usage: gate.mjs [--phase <Fxx>] [--since <ref>] [--evals] [--skip <flag>]... [--verbose] [--json]
                [--root <dir>] [--config <file>]
       gate.mjs version`;

const slug = (s) => String(s).replace(/[^A-Za-z0-9._-]+/g, '-').replace(/^-+|-+$/g, '') || 'step';

/** Resolves the base ref: --since, else the phase file's `Base:` line, else none. */
function resolveBase(root, config, flags, notes) {
  if (flags.since) return flags.since;
  if (flags.phase) {
    const r = readPhaseBase(root, config.paths.ledger, flags.phase);
    if (r.error && !r.file && !phaseNumber(flags.phase)) throw new UsageError(r.error);
    if (r.error) notes.push(`base: ${r.error}; affected steps run in full and the brain coupling/orphan check (--since/--phase) is skipped`);
    return r.sha;
  }
  return null;
}

function builtinBrainCheck(root, config, base, phase, logFile) {
  const t0 = Date.now();
  const lines = [];
  let ok;
  try {
    const r = runCheck(root, config, { since: base ?? undefined, phase: !!phase });
    for (const n of r.notices) lines.push(`i ${n}`);
    for (const w of r.warnings) lines.push(`! [${w.code}] ${w.node}: ${w.message}`);
    for (const e of r.errors) lines.push(`x [${e.code}] ${e.node}: ${e.message}`);
    lines.push(r.ok ? `brain check ok (${r.warnings.length} warning(s))` : `brain check failed (${r.errors.length} error(s))`);
    ok = r.ok;
  } catch (err) {
    lines.push(`x ${err.message}`);
    ok = false;
  }
  return { ok, ms: Date.now() - t0, text: `${lines.join('\n')}\n` };
}

function builtinTokens(root, config) {
  const t0 = Date.now();
  const m = measureRepo(root, config);
  const failed = m.budgets.results.filter((r) => !r.pass);
  const lines = failed.map((r) => `x ${r.target}: ${r.tokens} > ${r.limit}`);
  lines.push(`tokens: ${m.budgets.results.length - failed.length}/${m.budgets.results.length} budgets ok; typical ${m.scenarios.typical.tokens}, naive ${m.scenarios.naive.tokens}`);
  const stale = staleTokens(root, config, m);
  if (stale) lines.push(`! ${stale}`);
  return { ok: failed.length === 0, stale, ms: Date.now() - t0, text: `${lines.join('\n')}\n` };
}

/** Step/eval names must map to distinct log files (case-insensitive: Windows). */
export function checkUniqueLogNames(config) {
  const seen = new Map();
  const add = (log, label) => {
    const key = log.toLowerCase();
    if (seen.has(key)) throw new UsageError(`gate: ${label} and ${seen.get(key)} would share the log file ${log}; rename one`);
    seen.set(key, label);
  };
  for (const s of config.gate.steps ?? []) add(`${slug(s.name)}.log`, `step "${s.name}"`);
  for (const e of config.gate.evals ?? []) add(`eval-${slug(e.name)}.log`, `eval "${e.name}"`);
}

/** Runs the whole gate. Returns {report, ok, lines, failedLog}. Output is printed by the caller. */
export async function runGate(root, config, flags, argv = []) {
  const start = Date.now();
  const verbose = !!flags.verbose;
  const json = !!flags.json;
  const say = (text) => (json ? process.stderr : process.stdout).write(`${text}\n`);
  checkUniqueLogNames(config);
  const notes = [];
  const base = resolveBase(root, config, flags, notes);
  const gateDir = join(root, '.gate');
  const logsDir = join(gateDir, 'logs');
  rmSync(logsDir, { recursive: true, force: true }); // stale logs must never be reported
  mkdirSync(logsDir, { recursive: true });

  let changed = new Set();
  let baseNote = null;
  if (base) {
    if (isNullRef(base)) baseNote = `base ${base} is empty; treated as no base`;
    else {
      try {
        changed = new Set([...changedFiles(root, base)].filter((f) => !f.startsWith('.gate/')));
      } catch (err) {
        throw new UsageError(`cannot resolve base "${base}": ${String(err.message).split('\n')[0]}`);
      }
    }
  }
  const effBase = base && !isNullRef(base) ? base : null;
  if (baseNote) notes.push(baseNote);
  const triggers = config.gate.fullRunTriggers ?? [];
  const full = !effBase || anyMatch([...changed], triggers);
  const skip = new Set(flags.skip ?? []);
  const vars = { base: effBase ?? '' };

  const results = [];
  const serviceState = new Map();
  let failed = false;

  const stepEnv = (step) => {
    const env = { ...process.env };
    for (const name of step.requires ?? []) {
      const svc = config.services.find((s) => s.name === name);
      if (svc?.env && !env[svc.env] && svc.default) env[svc.env] = svc.default;
    }
    for (const [k, v] of Object.entries(step.env ?? {})) {
      const val = substitute(v, vars);
      if (val === '' && /\{base\}/.test(String(v))) continue; // no base: leave unset
      env[k] = val;
    }
    return env;
  };

  for (const step of config.gate.steps ?? []) {
    const log = `.gate/logs/${slug(step.name)}.log`;
    const logFile = join(root, log);
    const rec = { name: step.name, status: 'skipped', ms: 0, log: null };
    results.push(rec);
    if (failed) continue;
    if (step.optional && skip.has(step.optional)) continue;
    rec.log = log;
    const stepStart = Date.now();
    if (verbose) say(`> ${step.name}`);

    // Services first.
    let serviceError = null;
    let serviceDetail = '';
    for (const name of step.requires ?? []) {
      if (!serviceState.has(name)) {
        const svc = config.services.find((s) => s.name === name);
        serviceState.set(name, svc ? await checkService(svc, { cwd: root, env: process.env }) : { ok: false, message: `step "${step.name}" requires unknown service "${name}"` });
      }
      const st = serviceState.get(name);
      if (!st.ok) { serviceError = st.message; serviceDetail = st.detail ?? ''; break; }
    }
    if (serviceError) {
      mkdirSync(logsDir, { recursive: true });
      writeFileSync(logFile, `${serviceError}\n${serviceDetail ? `${serviceDetail}\n` : ''}`);
      rec.service = true; // console shows the message only; probe output stays in the log
      rec.reasons = [serviceError];
      if (verbose) say(serviceError);
      rec.ms = Date.now() - stepStart;
      rec.status = 'failed';
      failed = true;
      continue;
    }

    if (step.run === '@brain-check' || step.run === '@tokens') {
      const r = step.run === '@tokens' ? builtinTokens(root, config) : builtinBrainCheck(root, config, effBase, flags.phase, logFile);
      writeFileSync(logFile, r.text);
      if (r.stale) notes.push(r.stale); // a passing step shows no log: say it in the summary
      if (verbose) process[json ? 'stderr' : 'stdout'].write(r.text);
      rec.ms = r.ms;
      rec.status = r.ok ? 'ok' : 'failed';
    } else {
      const template = !full && step.affected ? step.affected : step.run;
      const r = await runLogged(substitute(template, vars), { cwd: root, env: stepEnv(step), logFile, verbose, toStderr: json });
      rec.ms = r.ms;
      rec.status = r.code === 0 ? 'ok' : 'failed';
    }
    if (rec.status === 'failed') failed = true;
  }

  // Evals.
  const evalResults = [];
  for (const ev of config.gate.evals ?? []) {
    const selected = !!flags.evals || anyMatch([...changed], ev.paths ?? []);
    if (!selected) continue;
    const reportRel = `.gate/evals/${slug(ev.name)}.json`;
    const log = `.gate/logs/eval-${slug(ev.name)}.log`;
    const rec = { name: `eval ${ev.name}`, status: 'skipped', ms: 0, log: null, report: reportRel, reasons: [] };
    evalResults.push(rec);
    if (failed) continue;
    rec.log = log;
    mkdirSync(join(gateDir, 'evals'), { recursive: true });
    const reportFile = join(root, reportRel);
    rmSync(reportFile, { force: true });
    if (verbose) say(`> ${rec.name}`);
    const r = await runLogged(substitute(ev.run, { ...vars, report: reportRel }), { cwd: root, env: { ...process.env }, logFile: join(root, log), verbose, toStderr: json });
    rec.ms = r.ms;
    const text = existsSync(reportFile) ? readFileSync(reportFile, 'utf8') : null;
    const ver = evaluateReport(text, ev);
    if (ver.report && typeof ver.report === 'object') {
      for (const k of ['selected', 'ran', 'passed', 'tokens', 'costUsd']) if (k in ver.report) rec[k] = ver.report[k];
    }
    rec.reasons = ver.reasons;
    if (r.code !== 0) rec.reasons.unshift(`eval command exited with code ${r.code}`);
    rec.status = rec.reasons.length === 0 ? 'ok' : 'failed';
    if (rec.status === 'failed') {
      failed = true;
      appendFileSync(join(root, log), `\n[gate] eval failed: ${rec.reasons.join('; ')}\n`);
    }
  }

  const totalMs = Date.now() - start;
  const commit = shortHead(root);
  const date = localDate();
  const command = ['gate.mjs', ...argv].join(' ');
  // Commits of the range that carry the waiver trailer (each covers only its own files).
  let waived = [];
  if (effBase) {
    try {
      waived = waiversSince(root, effBase, config.waiver)
        .filter((c) => hasWaiver(c.waiver))
        .map((c) => ({ commit: c.sha.slice(0, 7), global: c.waiver.global, nodes: [...c.waiver.nodes].sort() }));
    } catch { waived = []; }
  }
  const report = {
    date, commit, base: effBase, command, ok: !failed, totalMs,
    steps: results, evals: evalResults,
    waiver: { used: waived.length > 0, range: effBase ? `${effBase}..HEAD` : null, commits: waived },
  };
  writeJsonSorted(join(gateDir, 'report.json'), report);
  return { report, failed, notes, full };
}

function printSummary(root, result, flags, config) {
  const { report, notes } = result;
  const out = [];
  const mark = (s) => (s === 'ok' ? '✓' : s === 'failed' ? '✗' : '–');
  for (const n of notes) out.push(`i ${n}`);
  const rows = [...report.steps, ...report.evals];
  const w = Math.max(0, ...rows.map((r) => r.name.length));
  for (const r of rows) out.push(`${mark(r.status)} ${r.name.padEnd(w)}  ${r.status === 'skipped' ? '' : seconds(r.ms)}`.trimEnd());
  const bad = rows.find((r) => r.status === 'failed');
  if (bad) {
    if (bad.reasons?.length) out.push(...bad.reasons.map((x) => `  ${x}`));
    if (bad.service) out.push(`  details: ${bad.log}`);
    else if (!flags.verbose) {
      out.push('', `--- ${bad.name}: last 40 lines of ${bad.log} ---`, ...tailLines(join(root, bad.log), 40));
    } else out.push(`  full log: ${bad.log}`);
  }
  out.push('', ledgerEntry({
    date: report.date, commit: report.commit, phase: flags.phase, steps: report.steps,
    evals: report.evals, totalMs: report.totalMs, command: report.command, ok: report.ok, language: config.language,
  }));
  return out.join('\n');
}

async function main(argv) {
  if (argv[0] === 'version') {
    console.log(`project-setup ${VERSION}`);
    return EXIT.OK;
  }
  const { flags, positionals } = parseArgs(argv, {
    booleans: ['evals', 'verbose', 'json', 'help'],
    strings: ['phase', 'since', 'root', 'config'],
    repeatable: ['skip'],
  });
  if (flags.help) { console.log(USAGE); return EXIT.OK; }
  if (positionals.length) throw new UsageError(`unexpected argument: ${positionals[0]}`);
  if (flags.phase && !phaseNumber(flags.phase)) throw new UsageError(`invalid --phase "${flags.phase}" (expected Fxx)`);
  const root = flags.root ? findRoot(process.cwd(), flags.root) : flags.config ? resolve(process.cwd()) : findRoot(process.cwd());
  const config = loadConfig(root, flags.config);
  const result = await runGate(root, config, flags, argv);
  if (flags.json) process.stdout.write(`${JSON.stringify(result.report, null, 2)}\n`);
  else console.log(printSummary(root, result, flags, config));
  return result.failed ? EXIT.FAIL : EXIT.OK;
}

if (isMain(import.meta.url)) await runCli(main, USAGE);
