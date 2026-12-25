// project-setup v0.4.1
import assert from 'node:assert/strict';
import { existsSync, readFileSync } from 'node:fs';
import { setTimeout as delay } from 'node:timers/promises';
import { join } from 'node:path';
import { test } from 'node:test';
import { checkService, evaluateReport, hostPort, ledgerEntry, phaseNumber, substitute } from '../gate-lib.mjs';
import { BRAIN, closedPort, listen, makeRepo, NODE, run, runGate, step, write } from './fixtures/gate-helpers.mjs';

const readJson = (root, rel) => JSON.parse(readFileSync(join(root, rel), 'utf8'));
const readLog = (root, rel) => readFileSync(join(root, rel), 'utf8');

test('unit: substitute, hostPort, phaseNumber, evaluateReport', () => {
  assert.equal(substitute('a {base} {report} {x}', { base: 'abc', report: 'r.json' }), 'a abc r.json {x}');
  assert.equal(substitute('{base}', { base: '' }), '');
  assert.deepEqual(hostPort('postgres://u:p@db.local:6543/app'), { host: 'db.local', port: 6543 });
  assert.deepEqual(hostPort('postgres://localhost/app'), { host: 'localhost', port: 5432 });
  assert.deepEqual(hostPort('redis://localhost'), { host: 'localhost', port: 6379 });
  assert.deepEqual(hostPort('localhost:9000'), { host: 'localhost', port: 9000 });
  assert.equal(hostPort('not a url'), null);
  assert.equal(phaseNumber('F03'), '03');
  assert.equal(phaseNumber('F3'), '03');
  assert.equal(phaseNumber('x'), null);
  const rules = { minScenarios: 1, maxTokens: 100, maxCostUsd: 1 };
  const rep = (o) => JSON.stringify({ selected: 1, ran: 1, passed: 1, tokens: 5, costUsd: 0.1, ...o });
  assert.equal(evaluateReport(rep({}), rules).ok, true);
  assert.match(evaluateReport(null, rules).reasons[0], /missing/);
  assert.match(evaluateReport('{x', rules).reasons[0], /JSON/);
  assert.match(evaluateReport('[]', rules).reasons[0], /invalid/);
  assert.match(evaluateReport(rep({ ran: 0, selected: 0, passed: 0 }), rules).reasons[0], /minScenarios/);
  assert.match(evaluateReport(rep({ tokens: 500 }), rules).reasons[0], /maxTokens/);
  assert.match(evaluateReport(rep({ costUsd: undefined }), rules).reasons[0], /costUsd unknown/);
  // structural validation
  for (const bad of [
    { selected: 0, ran: 1, passed: 'erro', tokens: -1, costUsd: -1 },
    { ran: 3 },
    { selected: 3, ran: 3 },
    { selected: 3, ran: 3, passed: 2 },
    { selected: 1, ran: 2, passed: 2 },
    { selected: 1.5, ran: 1, passed: 1 },
    { selected: 1, ran: 1, passed: 1, tokens: -1 },
    { selected: 1, ran: 1, passed: 1, costUsd: '1' },
  ]) {
    const r = evaluateReport(JSON.stringify(bad), {});
    assert.equal(r.ok, false, JSON.stringify(bad));
    assert.match(r.reasons[0], /report invalid/);
  }
});

test('ledger entry is localized by config language', () => {
  const base = { date: '2026-01-02', commit: 'abc1234', phase: 'F03', steps: [{ name: 'a', status: 'ok', ms: 1500 }, { name: 'b', status: 'skipped', ms: 0 }], totalMs: 2000, command: 'gate.mjs', ok: true };
  const pt = ledgerEntry({ ...base, language: 'pt-BR' });
  assert.match(pt, /^### F03-\?\?\? · 2026-01-02 · teste/);
  assert.match(pt, /\*\*Resumo:\*\*/);
  assert.match(pt, /\*\*Evidência:\*\*/);
  assert.match(pt, /b – \(pulado\)/);
  const en = ledgerEntry({ ...base, language: 'en' });
  assert.match(en, /^### F03-\?\?\? · 2026-01-02 · test\n/);
  assert.match(en, /\*\*Summary:\*\* .*passed/);
  assert.match(en, /\*\*Evidence:\*\*/);
  assert.match(en, /b – \(skipped\)/);
  assert.match(ledgerEntry({ ...base, language: undefined }), /\*\*Summary:\*\*/);
  assert.match(ledgerEntry({ ...base, phase: undefined }), /^### Fxx-\?\?\?/);
});

test('gate end to end: ledger entry language comes from config', async () => {
  for (const [language, type, label] of [['pt-BR', 'teste', 'Resumo'], ['en', 'test', 'Summary']]) {
    const repo = makeRepo({ language, gate: { steps: [step('one', 'pass.mjs')] } });
    const r = await runGate(repo.root, '--phase', 'F02');
    assert.equal(r.status, 0, r.stdout + r.stderr);
    assert.match(r.stdout, new RegExp(`### F02-\\?\\?\\? · \\d{4}-\\d{2}-\\d{2} · ${type}`));
    assert.ok(r.stdout.includes(`**${label}:**`));
  }
});

test('passing gate: summary only, logs and report written', async () => {
  const repo = makeRepo({ gate: { steps: [step('alpha', 'noisy-pass.mjs'), step('beta', 'pass.mjs')] } });
  const r = await runGate(repo.root);
  assert.equal(r.status, 0, r.stdout + r.stderr);
  assert.match(r.stdout, /✓ alpha/);
  assert.match(r.stdout, /✓ beta/);
  assert.ok(!r.stdout.includes('noisy line 1 '), 'step output must not reach the console');
  assert.ok(readLog(repo.root, '.gate/logs/alpha.log').includes('noisy line 500'));
  const report = readJson(repo.root, '.gate/report.json');
  assert.equal(report.ok, true);
  assert.equal(report.base, null);
  assert.deepEqual(report.steps.map((s) => [s.name, s.status, s.log]), [['alpha', 'ok', '.gate/logs/alpha.log'], ['beta', 'ok', '.gate/logs/beta.log']]);
  assert.deepEqual(report.waiver, { used: false, range: null, commits: [] });
  assert.equal(report.commit, repo.sha().slice(0, report.commit.length));
  assert.match(r.stdout, /### Fxx-\?\?\? · .* · test/);
});

test('failing gate: stops at first failure, shows last 40 log lines only', async () => {
  const repo = makeRepo({ gate: { steps: [step('first', 'pass.mjs'), step('boom', 'noisy-fail.mjs'), step('never', 'pass.mjs')] } });
  const r = await runGate(repo.root);
  assert.equal(r.status, 1);
  assert.match(r.stdout, /✓ first/);
  assert.match(r.stdout, /✗ boom/);
  assert.match(r.stdout, /– never/);
  assert.ok(r.stdout.includes('noisy line 500'));
  assert.ok(r.stdout.includes('noisy line 470')); // within the tail
  assert.ok(!r.stdout.includes('noisy line 100 '));
  assert.ok(!existsSync(join(repo.root, '.gate/logs/never.log')) || readLog(repo.root, '.gate/logs/never.log') === '');
  const report = readJson(repo.root, '.gate/report.json');
  assert.equal(report.ok, false);
  assert.deepEqual(report.steps.map((s) => s.status), ['ok', 'failed', 'skipped']);
  assert.match(r.stdout, /falhou|failed/);
});

test('--verbose streams step output live; summary mode does not', async () => {
  const repo = makeRepo({ gate: { steps: [step('noisy', 'noisy-pass.mjs')] } });
  const quiet = await runGate(repo.root);
  const loud = await runGate(repo.root, '--verbose');
  assert.equal(loud.status, 0);
  assert.ok(loud.stdout.includes('noisy line 1 '));
  assert.ok(loud.stdout.includes('noisy line 500'));
  assert.ok(loud.stdout.length > quiet.stdout.length * 5);
});

test('--json prints the report only', async () => {
  const repo = makeRepo({ gate: { steps: [step('a', 'pass.mjs')] } });
  const r = await runGate(repo.root, '--json');
  const parsed = JSON.parse(r.stdout);
  assert.equal(parsed.ok, true);
  assert.equal(parsed.steps[0].name, 'a');
});

test('optional steps are skipped with --skip <flag>', async () => {
  const repo = makeRepo({ gate: { steps: [step('a', 'pass.mjs'), step('build', 'fail.mjs', { optional: 'skip-build' })] } });
  assert.equal((await runGate(repo.root)).status, 1);
  const r = await runGate(repo.root, '--skip', 'skip-build');
  assert.equal(r.status, 0, r.stdout);
  assert.match(r.stdout, /– build/);
  assert.equal(readJson(repo.root, '.gate/report.json').steps[1].status, 'skipped');
});

test('affected vs full run, fullRunTriggers and {base} env', async () => {
  const gate = {
    fullRunTriggers: ['pnpm-lock.yaml'],
    steps: [{ name: 't', run: `${NODE} fake/marker.mjs FULL`, affected: `${NODE} fake/marker.mjs AFFECTED`, env: { MY_BASE: '{base}' } },
      { name: 'env', run: `${NODE} fake/echo-env.mjs MY_BASE`, env: { MY_BASE: '{base}' } }],
  };
  const repo = makeRepo({ gate });
  const base = repo.sha();
  // no base: full
  await runGate(repo.root);
  assert.match(readLog(repo.root, '.gate/logs/t.log'), /MARK=FULL/);
  assert.match(readLog(repo.root, '.gate/logs/env.log'), /VAL=<unset>/);
  // base + ordinary change: affected
  write(repo.root, 'src/a.txt', 'x');
  repo.commit('change');
  let r = await runGate(repo.root, '--since', base);
  assert.equal(r.status, 0, r.stdout);
  assert.match(readLog(repo.root, '.gate/logs/t.log'), /MARK=AFFECTED/);
  assert.ok(readLog(repo.root, '.gate/logs/env.log').includes(`VAL=${base}`));
  assert.equal(readJson(repo.root, '.gate/report.json').base, base);
  // trigger changed: full
  write(repo.root, 'pnpm-lock.yaml', 'lock');
  repo.commit('lock');
  r = await runGate(repo.root, '--since', base);
  assert.match(readLog(repo.root, '.gate/logs/t.log'), /MARK=FULL/);
});

test('--phase reads Base: from the ledger phase file; --since wins', async () => {
  const gate = { fullRunTriggers: [], steps: [{ name: 't', run: `${NODE} fake/marker.mjs FULL`, affected: `${NODE} fake/marker.mjs AFFECTED` }] };
  const repo = makeRepo({ gate });
  const base = repo.sha();
  write(repo.root, 'docs/ledger/phase-03-agent.md', `# Phase 03\n\nBase: ${base}\n\nstate\n`);
  repo.commit('phase');
  let r = await runGate(repo.root, '--phase', 'F03');
  assert.equal(r.status, 0, r.stdout);
  assert.equal(readJson(repo.root, '.gate/report.json').base, base);
  assert.match(readLog(repo.root, '.gate/logs/t.log'), /MARK=AFFECTED/);
  assert.match(r.stdout, /### F03-\?\?\?/);
  // --since beats the ledger
  const head = repo.sha();
  r = await runGate(repo.root, '--phase', 'F03', '--since', head);
  assert.equal(readJson(repo.root, '.gate/report.json').base, head);
  // missing phase file: note + full run
  r = await runGate(repo.root, '--phase', 'F09');
  assert.equal(r.status, 0);
  assert.match(r.stdout, /no phase file/);
  assert.match(readLog(repo.root, '.gate/logs/t.log'), /MARK=FULL/);
});

test('waiver usage in base..HEAD is reported', async () => {
  const repo = makeRepo({ gate: { steps: [step('a', 'pass.mjs')] } });
  const base = repo.sha();
  repo.commit('feat: x\n\nBrain: n/a');
  await runGate(repo.root, '--since', base);
  const w = readJson(repo.root, '.gate/report.json').waiver;
  assert.equal(w.used, true);
  assert.equal(w.range, `${base}..HEAD`);
  assert.equal(w.commits.length, 1);
  assert.deepEqual([w.commits[0].global, w.commits[0].nodes], [true, []]);
});

test('services: open port passes, closed port fails the step with a clear message', async () => {
  const open = await listen();
  const port = await closedPort();
  try {
    const services = [
      { name: 'up', env: 'UP_URL', default: `postgres://127.0.0.1:${open.port}/x`, retries: 2, timeoutSec: 2, intervalSec: 0.05 },
      { name: 'down', env: 'DOWN_URL', default: `redis://127.0.0.1:${port}`, retries: 2, timeoutSec: 2, intervalSec: 0.05 },
      { name: 'probed', default: `127.0.0.1:${open.port}`, probe: `${NODE} fake/fail.mjs`, retries: 2, timeoutSec: 2, intervalSec: 0.05 },
    ];
    let repo = makeRepo({ services, gate: { steps: [step('ok-step', 'pass.mjs', { requires: ['up'] })] } });
    let r = await runGate(repo.root);
    assert.equal(r.status, 0, r.stdout);

    repo = makeRepo({ services, gate: { steps: [step('first', 'pass.mjs'), step('needs-down', 'pass.mjs', { requires: ['down'] }), step('after', 'pass.mjs')] } });
    r = await runGate(repo.root);
    assert.equal(r.status, 1);
    assert.match(r.stdout, /✗ needs-down/);
    assert.match(r.stdout, /service "down" is not available/);
    assert.match(r.stdout, new RegExp(`127\\.0\\.0\\.1:${port}`));
    assert.match(r.stdout, /– after/);

    repo = makeRepo({ services, gate: { steps: [step('needs-probe', 'pass.mjs', { requires: ['probed'] })] } });
    r = await runGate(repo.root);
    assert.equal(r.status, 1);
    assert.match(r.stdout, /probe failed/);

    // service default env is exported to the step
    repo = makeRepo({ services, gate: { steps: [{ name: 'e', run: `${NODE} fake/echo-env.mjs UP_URL`, requires: ['up'] }] } });
    await runGate(repo.root);
    assert.ok(readLog(repo.root, '.gate/logs/e.log').includes(`127.0.0.1:${open.port}`));
  } finally {
    await open.close();
  }
});

test('evals: validation rules', async () => {
  const mk = (mode, rules = {}) =>
    makeRepo({ gate: { steps: [step('a', 'pass.mjs')], evals: [{ name: 'sch', paths: ['src/agent'], run: `${NODE} fake/eval.mjs ${mode} {report}`, minScenarios: 1, maxTokens: 5000, maxCostUsd: 2, ...rules }] } });
  const cases = [
    ['valid', 0, null],
    ['empty', 1, /minScenarios/],
    ['cost', 1, /maxCostUsd/],
    ['tokens', 1, /maxTokens/],
    ['nocost', 1, /costUsd unknown/],
    ['invalid', 1, /not valid JSON/],
    ['missing', 1, /report missing/],
  ];
  for (const [mode, status, re] of cases) {
    const repo = mk(mode);
    const r = await runGate(repo.root, '--evals');
    assert.equal(r.status, status, `${mode}: ${r.stdout}`);
    if (re) assert.match(r.stdout, re, mode);
    const report = readJson(repo.root, '.gate/report.json');
    assert.equal(report.evals.length, 1);
    assert.equal(report.evals[0].status, status === 0 ? 'ok' : 'failed');
  }
  // nocost passes when maxCostUsd is not configured
  const repo = mk('nocost', { maxCostUsd: undefined });
  assert.equal((await runGate(repo.root, '--evals')).status, 0);
});

test('evals: selected by changed paths since base, otherwise not run', async () => {
  const repo = makeRepo({ gate: { fullRunTriggers: [], steps: [step('a', 'pass.mjs')], evals: [{ name: 'sch', paths: ['src/agent'], run: `${NODE} fake/eval.mjs valid {report}`, minScenarios: 1 }] } });
  const base = repo.sha();
  write(repo.root, 'src/other/x.txt', '1');
  repo.commit('other');
  await runGate(repo.root, '--since', base);
  assert.equal(readJson(repo.root, '.gate/report.json').evals.length, 0);
  write(repo.root, 'src/agent/y.txt', '1');
  repo.commit('agent');
  const r = await runGate(repo.root, '--since', base);
  assert.equal(r.status, 0, r.stdout);
  const ev = readJson(repo.root, '.gate/report.json').evals;
  assert.equal(ev.length, 1);
  assert.equal(ev[0].ran, 2);
  assert.ok(existsSync(join(repo.root, '.gate/evals/sch.json')));
  assert.match(r.stdout, /✓ eval sch/);
});

test('built-in @tokens and @brain-check run in-process', async () => {
  const big = 'x'.repeat(400);
  const repo = makeRepo(
    { budgets: { files: { 'CLAUDE.md': 10 } }, gate: { steps: [{ name: 'tokens', run: '@tokens' }] } },
    { 'CLAUDE.md': big },
  );
  let r = await runGate(repo.root);
  assert.equal(r.status, 1);
  assert.match(r.stdout, /CLAUDE\.md: 191 > 10/);
  write(repo.root, 'CLAUDE.md', 'short');
  r = await runGate(repo.root);
  assert.equal(r.status, 0, r.stdout);

  const b = makeRepo({ gate: { steps: [{ name: 'brain', run: '@brain-check' }] } });
  r = await runGate(b.root);
  assert.equal(r.status, 1); // INDEX/graph not built yet
  assert.match(readLog(b.root, '.gate/logs/brain.log'), /GENERATED_MISSING/);
  const built = await run(BRAIN, ['build'], b.root);
  assert.equal(built.status, 0, built.stdout + built.stderr);
  b.commit('built');
  r = await runGate(b.root);
  assert.equal(r.status, 0, r.stdout + r.stderr);
});

test('usage errors exit 2; version works', async () => {
  const repo = makeRepo({ gate: { steps: [] } });
  assert.equal((await runGate(repo.root, '--bogus')).status, 2);
  assert.equal((await runGate(repo.root, '--skip')).status, 2);
  assert.equal((await runGate(repo.root, '--phase', 'zz')).status, 2);
  assert.equal((await runGate(repo.root, '--since', 'no-such-ref-xyz')).status, 2);
  const v = await runGate(repo.root, 'version');
  assert.equal(v.status, 0);
  assert.equal(v.stdout.trim(), 'project-setup 0.4.1');
});

test('skipped steps have no log, stale logs are cleaned, service failure records elapsed time', async () => {
  const port = await closedPort();
  const services = [{ name: 'down', env: 'DOWN_URL', default: `redis://user:secret@127.0.0.1:${port}`, retries: 3, timeoutSec: 5, intervalSec: 0.1 }];
  const repo = makeRepo({ services, gate: { steps: [step('a', 'pass.mjs'), step('b', 'pass.mjs', { requires: ['down'] }), step('c', 'pass.mjs')] } });
  write(repo.root, '.gate/logs/c.log', 'STALE');
  const r = await runGate(repo.root);
  assert.equal(r.status, 1);
  assert.ok(!existsSync(join(repo.root, '.gate/logs/c.log')));
  const rep = readJson(repo.root, '.gate/report.json');
  assert.equal(rep.steps[2].log, null);
  assert.equal(rep.steps[1].status, 'failed');
  assert.ok(rep.steps[1].ms >= 150, 'elapsed ms recorded: ' + rep.steps[1].ms);
  assert.match(r.stdout, /3 of 3 attempt\(s\)/);
  assert.ok(!r.stdout.includes('secret'));
});

test('invalid service URL never echoes the URL', async () => {
  const repo = makeRepo({ services: [{ name: 'bad', env: 'BAD_URL', default: 'user:pa55word@@@not a url' }], gate: { steps: [step('a', 'pass.mjs', { requires: ['bad'] })] } });
  const r = await runGate(repo.root);
  assert.equal(r.status, 1);
  assert.match(r.stdout, /\$BAD_URL/);
  assert.ok(!r.stdout.includes('pa55word'));
});

test('--phase without a Base: line says the brain coupling check is skipped', async () => {
  const repo = makeRepo({ gate: { steps: [step('a', 'pass.mjs')] } }, { 'docs/ledger/phase-04-x.md': '# Phase\n\nno base here\n' });
  const r = await runGate(repo.root, '--phase', 'F04');
  assert.equal(r.status, 0);
  assert.match(r.stdout, /has no "Base: <sha>" line.*coupling\/orphan check.*skipped/);
});

test('probe failure output stays in the step log, not in the message or console', async () => {
  const open = await listen();
  try {
    const services = [{ name: 'p', default: `127.0.0.1:${open.port}`, probe: `${NODE} fake/probe-leak.mjs`, retries: 1, timeoutSec: 5 }];
    const repo = makeRepo({ services, gate: { steps: [step('needs', 'pass.mjs', { requires: ['p'] })] } });
    const r = await runGate(repo.root);
    assert.equal(r.status, 1);
    assert.match(r.stdout, /probe failed \(exit 1, see log\)/);
    assert.ok(!r.stdout.includes('hunter2'));
    assert.ok(readLog(repo.root, '.gate/logs/needs.log').includes('hunter2'));
    const direct = await checkService(services[0], { cwd: repo.root });
    assert.ok(!direct.message.includes('hunter2'));
  } finally {
    await open.close();
  }
});

test('timeoutSec is a total deadline and a timed-out probe tree is killed', async () => {
  const open = await listen();
  const marker = join(makeRepo({}).root, 'late.txt');
  try {
    const svc = { name: 's', default: `127.0.0.1:${open.port}`, probe: `${NODE} fake/probe-slow.mjs "${marker}"`, retries: 5, timeoutSec: 1, intervalSec: 0.1 };
    const root = makeRepo({}).root;
    const t0 = Date.now();
    const r = await checkService(svc, { cwd: root });
    const ms = Date.now() - t0;
    assert.equal(r.ok, false);
    assert.ok(ms < 2500, 'deadline respected: ' + ms);
    assert.match(r.message, /timed out/);
    await delay(3500);
    assert.ok(!existsSync(marker), 'probe process tree was killed');
  } finally {
    await open.close();
  }
  // zero deadline: no attempt at all
  const none = await checkService({ name: 'z', default: '127.0.0.1:9', retries: 3, timeoutSec: 0 });
  assert.equal(none.ok, false);
  assert.match(none.message, /0 of 3 attempt/);
});

test('step/eval names must give unique log slugs (case-insensitive), exit 2', async () => {
  let repo = makeRepo({ gate: { steps: [step('Build', 'pass.mjs'), step('build', 'pass.mjs')] } });
  let r = await runGate(repo.root);
  assert.equal(r.status, 2);
  assert.match(r.stderr, /share the log file/);
  repo = makeRepo({ gate: { steps: [step('a b', 'pass.mjs'), step('a/b', 'pass.mjs')] } });
  assert.equal((await runGate(repo.root)).status, 2);
  repo = makeRepo({ gate: { steps: [step('eval-x', 'pass.mjs')], evals: [{ name: 'X', run: 'x' }] } });
  assert.equal((await runGate(repo.root)).status, 2);
  repo = makeRepo({ gate: { steps: [step('a', 'pass.mjs'), step('b', 'pass.mjs')] } });
  assert.equal((await runGate(repo.root)).status, 0);
});
