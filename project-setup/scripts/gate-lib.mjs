// project-setup v0.4.0
// Helpers for gate.mjs (kept separate so they can be unit-tested without spawning the gate).
import { spawn, spawnSync } from 'node:child_process';
import { appendFileSync, existsSync, mkdirSync, readdirSync, readFileSync, realpathSync, writeFileSync } from 'node:fs';
import { connect } from 'node:net';
import { dirname, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

import { normalizeEol, toPosix } from './lib/fsutil.mjs';
import { shortHead } from './lib/git.mjs';

export { shortHead };

/** True when `metaUrl` is the entry script (so modules can double as libraries). */
export function isMain(metaUrl) {
  if (!process.argv[1]) return false;
  try {
    const a = realpathSync(fileURLToPath(metaUrl));
    const b = realpathSync(resolve(process.argv[1]));
    return a.toLowerCase() === b.toLowerCase();
  } catch {
    return false;
  }
}


export function seconds(ms) {
  return `${(ms / 1000).toFixed(1)}s`;
}

export function localDate(d = new Date()) {
  const p = (n) => String(n).padStart(2, '0');
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}`;
}

/** Last `n` lines of a text file (CRLF safe). */
export function tailLines(file, n = 40) {
  if (!existsSync(file)) return [];
  const lines = normalizeEol(readFileSync(file, 'utf8')).split('\n');
  while (lines.length && lines[lines.length - 1] === '') lines.pop();
  return lines.slice(-n);
}

/** `{base}` / `{report}` substitution. Missing values become ''. */
export function substitute(template, vars) {
  return String(template).replace(/\{(\w+)\}/g, (m, k) => (k in vars ? String(vars[k] ?? '') : m));
}

/** True when `file` equals `target` or lives inside it (directory prefix). */
export function pathMatches(file, target) {
  const f = toPosix(file).replace(/^\.\//, '');
  const t = toPosix(target).replace(/^\.\//, '').replace(/\/+$/, '');
  return f === t || f.startsWith(`${t}/`);
}

export function anyMatch(files, targets) {
  return (targets ?? []).some((t) => files.some((f) => pathMatches(f, t)));
}

/** `F03` -> `03`. Returns null for an invalid phase id. */
export function phaseNumber(phase) {
  const m = /^F?(\d{1,3})$/i.exec(String(phase));
  return m ? m[1].padStart(2, '0') : null;
}

/** Reads `Base: <sha>` from `<ledger>/phase-NN-*.md`. Returns {sha, file, error}. */
export function readPhaseBase(root, ledgerDir, phase) {
  const nn = phaseNumber(phase);
  if (!nn) return { sha: null, file: null, error: `invalid phase "${phase}" (expected Fxx)` };
  const dir = resolve(root, ledgerDir);
  const name = existsSync(dir) ? readdirSync(dir).sort().find((f) => f.startsWith(`phase-${nn}-`) && f.endsWith('.md')) : null;
  if (!name) return { sha: null, file: null, error: `no phase file ${ledgerDir}/phase-${nn}-*.md` };
  const file = `${toPosix(ledgerDir)}/${name}`;
  const text = normalizeEol(readFileSync(resolve(dir, name), 'utf8'));
  const m = /^[ \t>*_-]*Base[ \t]*:[ \t*_]*`?([0-9a-fA-F]{7,40})`?/m.exec(text);
  return m ? { sha: m[1], file, error: null } : { sha: null, file, error: `${file} has no "Base: <sha>" line` };
}

const DEFAULT_PORTS = { postgres: 5432, postgresql: 5432, redis: 6379, rediss: 6379, mysql: 3306, mongodb: 27017, amqp: 5672, http: 80, https: 443, smtp: 25 };

/** `scheme://host:port/...` or `host:port` -> {host, port}. */
export function hostPort(url) {
  const s = String(url ?? '').trim();
  if (!s) return null;
  if (/^[\w.-]+:\d+$/.test(s)) {
    const [host, port] = s.split(':');
    return { host, port: Number(port) };
  }
  try {
    const u = new URL(s);
    const port = Number(u.port) || DEFAULT_PORTS[u.protocol.replace(':', '')];
    if (!u.hostname || !port) return null;
    return { host: u.hostname.replace(/^\[|\]$/g, ''), port };
  } catch {
    return null;
  }
}

export function canConnect(host, port, timeoutMs = 2000) {
  return new Promise((done) => {
    const socket = connect({ host, port });
    let settled = false;
    const finish = (ok) => {
      if (settled) return;
      settled = true;
      socket.destroy();
      done(ok);
    };
    socket.setTimeout(timeoutMs, () => finish(false));
    socket.once('connect', () => finish(true));
    socket.once('error', () => finish(false));
  });
}

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

/** Runs a shell command silently; resolves to {code, output, timedOut}. On timeout the whole process tree is killed. */
export function runQuiet(command, { cwd, env, timeoutMs = 30000 }) {
  return new Promise((done) => {
    const child = spawn(command, { cwd, env, shell: true, windowsHide: true });
    let output = '';
    let timedOut = false;
    const timer = setTimeout(() => {
      timedOut = true;
      if (process.platform === 'win32' && child.pid) spawnSync('taskkill', ['/pid', String(child.pid), '/T', '/F'], { windowsHide: true });
      else child.kill('SIGKILL');
    }, Math.max(0, timeoutMs));
    child.stdout.on('data', (d) => (output += d));
    child.stderr.on('data', (d) => (output += d));
    child.on('error', (e) => { clearTimeout(timer); done({ code: 1, output: String(e), timedOut }); });
    child.on('close', (code) => { clearTimeout(timer); done({ code: timedOut ? 1 : (code ?? 1), output, timedOut }); });
  });
}

/**
 * Checks one service: TCP connect to the host:port of `env`/`default`, then `probe`.
 * `timeoutSec` is the total deadline; up to `retries` attempts, `intervalSec` (default 1) apart.
 * Returns {ok, message, detail}; `detail` (probe output) is for the step log only, never the message.
 */
export async function checkService(service, { cwd, env = process.env } = {}) {
  const url = (service.env && env[service.env]) || service.default;
  const target = hostPort(url);
  if (!target) {
    return { ok: false, message: `service "${service.name}": ${service.env ? `$${service.env}` : 'default url'} is not set or is not a valid host:port URL` };
  }
  const retries = Math.max(1, Number(service.retries ?? 1));
  const timeoutMs = Math.max(0, Number(service.timeoutSec ?? 30)) * 1000;
  const intervalMs = Math.max(0, Number(service.intervalSec ?? 1)) * 1000;
  const probeEnv = { ...env, ...(service.env ? { [service.env]: url } : {}) };
  const t0 = Date.now();
  const remaining = () => t0 + timeoutMs - Date.now();
  let last = '';
  let detail = '';
  let attempts = 0;
  for (let attempt = 1; attempt <= retries; attempt++) {
    if (remaining() <= 0) { last = last || 'timeout reached before the first attempt'; break; }
    attempts = attempt;
    if (await canConnect(target.host, target.port, Math.min(2000, remaining()))) {
      if (!service.probe) return { ok: true, message: '' };
      const r = await runQuiet(service.probe, { cwd, env: probeEnv, timeoutMs: remaining() });
      if (r.code === 0) return { ok: true, message: '' };
      last = r.timedOut ? 'probe timed out (see log)' : `probe failed (exit ${r.code}, see log)`;
      detail = `probe output:\n${normalizeEol(r.output).trim().split('\n').slice(-20).join('\n')}`;
    } else {
      last = `nothing listening on ${target.host}:${target.port}`;
    }
    if (attempt < retries) {
      if (remaining() <= intervalMs) break;
      await sleep(intervalMs);
    }
  }
  return { ok: false, message: `service "${service.name}" is not available: ${last} (${attempts} of ${retries} attempt(s) in ${Math.round((Date.now() - t0) / 100) / 10}s). Start it and retry.`, detail };
}

/**
 * Runs `command` in the platform shell, sending stdout+stderr to `logFile`
 * (and to the console when `verbose`). Resolves to {code, ms}.
 */
export function runLogged(command, { cwd, env, logFile, verbose = false, toStderr = false }) {
  mkdirSync(dirname(logFile), { recursive: true });
  writeFileSync(logFile, '');
  const sink = toStderr ? process.stderr : process.stdout;
  return new Promise((done) => {
    const t0 = Date.now();
    const child = spawn(command, { cwd, env, shell: true, windowsHide: true });
    const onData = (d) => {
      appendFileSync(logFile, d);
      if (verbose) sink.write(d);
    };
    child.stdout.on('data', onData);
    child.stderr.on('data', onData);
    child.on('error', (e) => {
      appendFileSync(logFile, `[gate] could not start: ${e.message}\n`);
      done({ code: 1, ms: Date.now() - t0 });
    });
    child.on('close', (code, signal) => {
      const c = code ?? 1;
      if (c !== 0) appendFileSync(logFile, `\n[gate] exit code ${c}${signal ? ` (${signal})` : ''}\n`);
      done({ code: c, ms: Date.now() - t0 });
    });
  });
}

/** Validates an eval report against the rules. Returns {ok, reasons[], report}. */
export function evaluateReport(text, rules) {
  const reasons = [];
  let report = null;
  if (text == null) return { ok: false, reasons: ['report missing'], report };
  try {
    report = JSON.parse(text.replace(/^\uFEFF/, ''));
  } catch {
    return { ok: false, reasons: ['report is not valid JSON'], report };
  }
  const isInt = (v) => Number.isInteger(v) && v >= 0;
  const isNum = (v) => typeof v === 'number' && Number.isFinite(v) && v >= 0;
  const problems = [];
  if (!report || typeof report !== 'object' || Array.isArray(report)) problems.push('not an object');
  else {
    for (const k of ['selected', 'ran', 'passed']) if (!isInt(report[k])) problems.push(`${k} must be an integer >= 0`);
    if (isInt(report.selected) && isInt(report.ran) && report.ran > report.selected) problems.push('ran > selected');
    if (isInt(report.ran) && isInt(report.passed) && report.passed !== report.ran) problems.push(`passed ${report.passed} !== ran ${report.ran}`);
    for (const k of ['tokens', 'costUsd']) if (report[k] !== undefined && !isNum(report[k])) problems.push(`${k} must be a number >= 0`);
  }
  if (problems.length) return { ok: false, reasons: [`report invalid: ${problems.join('; ')}`], report };
  const min = Number.isFinite(rules.minScenarios) ? rules.minScenarios : 1;
  if (report.ran < min) reasons.push(`ran ${report.ran} < minScenarios ${min}`);
  if (rules.maxTokens != null) {
    if (report.tokens === undefined) reasons.push('tokens unknown but maxTokens is set');
    else if (report.tokens > rules.maxTokens) reasons.push(`tokens ${report.tokens} > maxTokens ${rules.maxTokens}`);
  }
  if (rules.maxCostUsd != null) {
    if (report.costUsd === undefined) reasons.push('costUsd unknown but maxCostUsd is set');
    else if (report.costUsd > rules.maxCostUsd) reasons.push(`costUsd ${report.costUsd} > maxCostUsd ${rules.maxCostUsd}`);
  }
  return { ok: reasons.length === 0, reasons, report };
}

const LABELS = {
  pt: { type: 'teste', summary: 'Resumo', evidence: 'Evidência', passed: 'passou', failed: 'falhou', steps: 'passos', skipped: 'pulado', report: 'relatório em' },
  en: { type: 'test', summary: 'Summary', evidence: 'Evidence', passed: 'passed', failed: 'failed', steps: 'steps', skipped: 'skipped', report: 'report in' },
};
export function ledgerLabels(language) {
  return /^pt/i.test(String(language ?? '')) ? LABELS.pt : LABELS.en;
}

export function ledgerEntry({ date, commit, phase, steps, evals = [], totalMs, command, ok, language = 'en' }) {
  const L = ledgerLabels(language);
  const all = [...steps, ...evals];
  const mark = (r) => (r.status === 'ok' ? '✓' : r.status === 'failed' ? '✗' : '–');
  const detail = all
    .map((r) => `${r.name} ${mark(r)}${r.status === 'skipped' ? ` (${L.skipped})` : ` ${seconds(r.ms)}`}`)
    .join(' · ');
  const passed = all.filter((r) => r.status === 'ok').length;
  const nn = phase ? phaseNumber(phase) : null;
  const id = `${nn ? `F${nn}` : 'Fxx'}-???`;
  return [
    `### ${id} · ${date} · ${L.type}`,
    '',
    `**${L.summary}:** \`${command}\` ${ok ? L.passed : L.failed} (${passed}/${all.length} ${L.steps}, ${seconds(totalMs)}).`,
    `**${L.evidence}:** commit \`${commit}\`; ${detail}; ${L.report} \`.gate/report.json\`.`,
  ].join('\n');
}
