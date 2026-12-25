// project-setup v0.4.1
import assert from 'node:assert/strict';
import { after, test } from 'node:test';
import { runCheck } from '../lib/check.mjs';
import { ConfigError, loadConfig } from '../lib/config.mjs';
import { globToRegExp } from '../lib/fsutil.mjs';
import { loadNodes } from '../lib/node.mjs';
import { listTestFiles, nodesForPath, ruleCitations, ruleCoverage } from '../lib/where.mjs';
import { cleanup, cli, CONFIG, makeRepo, write } from './fixtures/brain-helpers.mjs';

after(cleanup);

test('globToRegExp: **, *, ? and {a,b}', () => {
  const m = (g, p) => globToRegExp(g).test(p);
  assert.ok(m('**/*.test.ts', 'a.test.ts'));
  assert.ok(m('**/*.test.ts', 'pkg/src/a.test.ts'));
  assert.ok(!m('**/*.test.ts', 'pkg/src/a.test.tsx'));
  assert.ok(m('tests/**/*.py', 'tests/unit/deep/test_x.py'));
  assert.ok(m('tests/**/*.py', 'tests/test_x.py'));
  assert.ok(!m('tests/*.py', 'tests/unit/test_x.py'));
  assert.ok(m('**/test_?.{py,pyi}', 'a/test_x.pyi'));
  assert.ok(m('**/*.test.*', 'a/b.test.mjs'));
});

test('nodesForPath: code, tests, anchored rules; most specific first', () => {
  const root = makeRepo();
  const cfg = loadConfig(root);
  const { nodes } = loadNodes(root, cfg);
  const cites = ruleCitations(root, cfg);
  const hits = nodesForPath(nodes, './src/orders.js', cites);
  assert.deepEqual(hits.map((h) => h.node), ['orders']);
  assert.deepEqual(hits[0].via, {
    code: true,
    tests: false,
    rules: [{ id: 'ORD-001', tests: ['test/orders.test.js'] }, { id: 'ORD-002', tests: [] }],
  });
  // a folder entry in `code` covers files inside it
  assert.deepEqual(nodesForPath(nodes, 'src/catalog/new.js', cites).map((h) => [h.node, h.via.code, h.via.rules.length]), [['catalog', true, 0]]);
  assert.deepEqual(nodesForPath(nodes, 'test/orders.test.js', cites)[0].via.tests, true);
  assert.deepEqual(nodesForPath(nodes, 'README.md', cites), []);
});

test('rule <-> test coverage: tests.patterns, [ID] citations, notice and --json', () => {
  const root = makeRepo();
  write(root, 'node_modules/x/y.test.js', "it('[ORD-002] ignored: dependency folder')\n");
  write(root, 'test/other.test.js', "it('[CAT-001] price'); it('[ZZZ-999] unknown rule is ignored')\n");
  const cfg = loadConfig(root);
  assert.deepEqual(listTestFiles(root, cfg), ['test/orders.test.js', 'test/other.test.js']);
  const { nodes } = loadNodes(root, cfg);
  assert.deepEqual(ruleCoverage(root, cfg, nodes), { total: 4, tested: ['CAT-001', 'ORD-001'], untested: ['MAI-001', 'ORD-002'] });
  const r = runCheck(root, cfg);
  assert.equal(r.ok, true);
  assert.deepEqual(r.ruleCoverage.untested, ['MAI-001', 'ORD-002']);
  assert.ok(r.notices.some((n) => /2 of 4 active rules are cited in tests/.test(n)));
  const j = JSON.parse(cli(root, 'check', '--json').out);
  assert.deepEqual(j.ruleCoverage.tested, ['CAT-001', 'ORD-001']);
});

test('coverage is off without tests.patterns; tests.ignore skips paths', () => {
  const root = makeRepo({ config: { ...CONFIG, tests: undefined } });
  const r = runCheck(root, loadConfig(root));
  assert.equal(r.ruleCoverage, undefined);
  assert.ok(!r.notices.some((n) => n.includes('cited in tests')));
  const root2 = makeRepo({ config: { ...CONFIG, tests: { patterns: ['**/*.test.js'], ignore: ['test'] } } });
  assert.deepEqual(listTestFiles(root2, loadConfig(root2)), []);
});

test('CLI where: text, --json, several paths, unknown path', () => {
  const root = makeRepo();
  const t = cli(root, 'where', 'src/orders.js', 'README.md');
  assert.equal(t.code, 0);
  assert.match(t.out, /src\/orders\.js:\n {2}orders — docs\/brain\/nodes\/orders\.md \(code · rules ORD-001, ORD-002\)/);
  assert.match(t.out, /ORD-001 tests: test\/orders\.test\.js/);
  assert.match(t.out, /ORD-002 tests: \(none cite it\)/);
  assert.match(t.out, /README\.md: no brain node covers this path/);
  const j = JSON.parse(cli(root, 'where', 'src/orders.js', '--json').out);
  assert.equal(j.ok, true);
  assert.equal(j.paths[0].path, 'src/orders.js');
  assert.deepEqual(j.paths[0].nodes[0].via.rules[0], { id: 'ORD-001', tests: ['test/orders.test.js'] });
  assert.equal(cli(root, 'where').code, 2);
});

test('config: generalized keys, defaults and validation', () => {
  const root = makeRepo();
  const c = loadConfig(root);
  assert.equal(c.project, 'Shop');
  assert.equal(c.commands.check, 'node tools/project-setup/brain.mjs check');
  assert.equal(c.index.mermaid, 'overview');
  assert.equal(c.index.subgraphPrefix, 'mod_');
  assert.deepEqual(c.impact.hubs, []);
  assert.equal(c.budgets.typical, null);
  assert.equal(c.budgets.divergences, 5);
  assert.deepEqual(c.skillCopies, ['.claude/skills/brain', '.agents/skills/brain']);
  const bad = (patch, re) => {
    write(root, 'docs/brain/brain.config.json', JSON.stringify({ ...CONFIG, ...patch }));
    assert.throws(() => loadConfig(root), (e) => e instanceof ConfigError && re.test(e.message));
  };
  bad({ commands: { chek: 'x' } }, /unknown key commands\.chek/);
  bad({ index: { mermaid: 'side' } }, /index\.mermaid/);
  bad({ anchorMode: 'exact' }, /anchorMode/);
  bad({ tests: { patterns: 'x' } }, /tests\.patterns/);
  bad({ impact: { hubs: [1] } }, /impact\.hubs/);
  write(root, 'docs/brain/brain.config.json', JSON.stringify({ ...CONFIG, commands: { check: 'pnpm brain:check' }, anchorMode: 'declared' }));
  const c2 = loadConfig(root);
  assert.equal(c2.commands.check, 'pnpm brain:check');
  assert.equal(c2.commands.build, 'node tools/project-setup/brain.mjs build');
  assert.equal(c2.anchorMode, 'declared');
});
