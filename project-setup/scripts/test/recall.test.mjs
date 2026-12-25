// project-setup v0.4.1
// The PreToolUse hook that brings the rules of a file back after a context compaction.
import assert from 'node:assert/strict';
import { spawnSync } from 'node:child_process';
import { appendFileSync, cpSync, mkdirSync, renameSync, rmSync, writeFileSync } from 'node:fs';
import { delimiter, dirname, join } from 'node:path';
import { after, test } from 'node:test';
import { cleanup, CONFIG, git, GIT_ENV, installScripts, makeRepo, NODES, read, runScript, tmp, write, writeNode } from './fixtures/brain-helpers.mjs';

after(cleanup);

const SID = '0f0e0d0c-0b0a-4908-8706-050403020100';
const STATE = tmp('ps2-recall-state-');
const ENV = { ...GIT_ENV, TMPDIR: STATE, TMP: STATE, TEMP: STATE };

const BILLING = { id: 'billing', prefix: 'BIL', code: ['src/billing'], rules: ['- **BIL-001** Invoices are numbered. → `src/billing/a.js`', '- **BIL-002** Credit never exceeds the debt. → `src/billing/b.js`', '- ~~**BIL-003**~~ Removed rule.'] };
const ALL = [...NODES, BILLING];

/** A committed project with the scripts copied in and the claude hooks installed. */
function project(nodes = ALL, config = CONFIG) {
  const root = makeRepo({ nodes, config });
  const dir = installScripts(root);
  const r = runScript(join(root, dir, 'install-hooks.mjs'), root, ['--apply', '--targets', 'claude', '--recall']);
  assert.equal(r.code, 0, r.out + r.err);
  git(root, 'add', '-A');
  git(root, 'commit', '-q', '--no-verify', '-m', 'hooks');
  return root;
}
const ROOT = project();

// ---- transcripts, in the shape Claude Code writes them ----
const user = (text) => ({ parentUuid: 'p', isSidechain: false, type: 'user', message: { role: 'user', content: text } });
const boundary = () => ({ parentUuid: null, logicalParentUuid: 'x', isSidechain: false, type: 'system', subtype: 'compact_boundary', content: 'Conversation compacted', level: 'info', compactMetadata: { trigger: 'auto', preTokens: 366842 } });
let ids = 0;
const call = (name, input, { error, sidechain = false } = {}) => {
  const id = `toolu_${++ids}`;
  const use = { isSidechain: sidechain, type: 'assistant', message: { role: 'assistant', content: [{ type: 'tool_use', id, name, input }] } };
  const result = { isSidechain: sidechain, type: 'user', message: { role: 'user', content: [{ type: 'tool_result', tool_use_id: id, ...(error ? { is_error: true } : {}), content: 'out' }] } };
  return [use, result];
};
const bash = (command, opts) => call('Bash', { command }, opts);
const jsonl = (lines) => lines.flat().map((l) => `${typeof l === 'string' ? l : JSON.stringify(l)}\n`).join('');

/** A session folder: main transcript and, on demand, subagent transcripts. */
function session(...lines) {
  const dir = tmp('ps2-session-');
  const main = `${dir}/${SID}.jsonl`;
  writeFileSync(main, jsonl([user('hi'), ...lines]));
  return {
    main,
    add: (...more) => appendFileSync(main, jsonl(more)),
    agent: (id, more, sub = '') => {
      const file = `${dir}/${SID}/subagents/${sub}agent-${id}.jsonl`;
      mkdirSync(dirname(file), { recursive: true });
      writeFileSync(file, jsonl([user('task'), ...more]));
      return file;
    },
  };
}

const payload = (s, file, { root = ROOT, agent, tool = 'Edit', key = 'file_path', input, ...rest } = {}) => ({
  session_id: SID,
  transcript_path: s.main,
  cwd: root,
  hook_event_name: 'PreToolUse',
  tool_name: tool,
  tool_input: input ?? { [key]: file.startsWith('!') ? file.slice(1) : join(root, file) },
  ...(agent ? { agent_id: agent, agent_type: 'general-purpose' } : {}),
  ...rest,
});

/** Runs the hook; asserts it never fails; returns the additionalContext ('' when silent). */
function hook(s, file, opts = {}) {
  const root = opts.root ?? ROOT;
  const env = { ...ENV, CLAUDE_PROJECT_DIR: opts.project ?? root, ...opts.env };
  const stdin = opts.stdin ?? JSON.stringify(payload(s, file, opts));
  const r = spawnSync(process.execPath, [join(root, 'tools/project-setup/recall.mjs')], { cwd: root, input: stdin, encoding: 'utf8', env });
  assert.equal(r.status, 0, `${r.error ?? ""} ${r.signal ?? ""} ${r.stderr}`);
  assert.equal(r.stderr, '');
  if (r.stdout === '') return '';
  const doc = JSON.parse(r.stdout);
  assert.deepEqual(Object.keys(doc), ['hookSpecificOutput']);
  assert.deepEqual(Object.keys(doc.hookSpecificOutput), ['hookEventName', 'additionalContext'], 'it never decides a permission');
  assert.equal(doc.hookSpecificOutput.hookEventName, 'PreToolUse');
  return doc.hookSpecificOutput.additionalContext;
}
const rulesIn = (text) => [...text.matchAll(/^- \*\*([A-Z]+-\d{3})\*\*/gm)].map((m) => m[1]);

// 1
test('without a compaction it is silent; each context is judged by its own transcript', () => {
  const quiet = session(bash('ls'));
  quiet.agent('a1', [bash('ls')]);
  assert.equal(hook(quiet, 'src/orders.js'), '');
  assert.equal(hook(quiet, 'src/orders.js', { agent: 'a1' }), '');

  const main = session(boundary());
  main.agent('a1', [bash('ls')]);
  assert.equal(hook(main, 'src/orders.js', { agent: 'a1' }), '', 'the subagent was not compacted');
  assert.deepEqual(rulesIn(hook(main, 'src/orders.js')), ['ORD-001', 'ORD-002']);

  const sub = session();
  const file = sub.agent('a1', [boundary()]);
  assert.equal(hook(sub, 'src/orders.js'), '', 'the session was not compacted');
  assert.deepEqual(rulesIn(hook(sub, 'src/orders.js', { agent: 'a1' })), ['ORD-001', 'ORD-002']);
  // transcript_path may already be the subagent's own file
  assert.match(hook({ main: file }, 'src/mailer.js', { agent: 'a1' }), /MAI-001/);
  // agents of a workflow sit deeper
  sub.agent('a2', [boundary()], 'workflows/wf_1/');
  assert.match(hook(sub, 'src/orders.js', { agent: 'a2' }), /ORD-001/);
});

test('the text "compact_boundary" inside a tool output is not a compaction', () => {
  const nested = { type: 'user', message: { role: 'user', content: 'x' }, toolUseResult: { type: 'system', subtype: 'compact_boundary' } };
  const s = session(nested, user(JSON.stringify(boundary())));
  assert.equal(hook(s, 'src/orders.js'), '');
});

// 2
test('after a compaction: once per file and per rule; a new compaction starts over', () => {
  const s = session(bash('ls'));
  assert.equal(hook(s, 'src/orders.js'), '');
  s.add(boundary()); // appended after a run that saw no compaction
  const first = hook(s, 'src/orders.js', { tool: 'Write' });
  assert.match(first.split('\n')[0], /compacted.*src\/orders\.js/);
  assert.match(first, /^orders \(docs\/brain\/nodes\/orders\.md\)$/m);
  assert.match(first, /\*\*ORD-001\*\* An order has at least one line\./);
  assert.match(first, /Tests of each rule: `node tools\/project-setup\/brain\.mjs where "src\/orders\.js"`/);
  assert.doesNotMatch(first, /orders\.test\.js/, 'the tests that cite a rule are not searched: too slow for a hook');
  assert.match(first, /if code and node disagree, the code wins/);
  assert.equal(hook(s, 'src/orders.js'), '', 'once per file');
  // the rules anchored at each file; a rule already shown is not shown again
  assert.deepEqual(rulesIn(hook(s, 'src/billing/a.js')), ['BIL-001']);
  assert.deepEqual(rulesIn(hook(s, 'src/billing/b.js')), ['BIL-002']);
  assert.equal(hook(s, 'src/billing/c.js'), '', 'nothing left of that node');
  // a file covered only by the folder brings the rules of the node (never the struck ones)
  const other = session(boundary());
  assert.deepEqual(rulesIn(hook(other, 'src/billing/c.js')), ['BIL-001', 'BIL-002']);
  assert.equal(hook(other, 'src/billing/a.js'), '');
  // the next compaction drops the rules again
  s.add(user('more work'), boundary());
  assert.deepEqual(rulesIn(hook(s, 'src/orders.js')), ['ORD-001', 'ORD-002']);
  assert.equal(git(ROOT, 'status', '--porcelain'), '', 'the marks are not in the project');
});

test('a compaction line still being written is found on the next edit', () => {
  const s = session();
  const line = JSON.stringify(boundary());
  appendFileSync(s.main, line.slice(0, line.length - 40));
  assert.equal(hook(s, 'src/orders.js'), '');
  appendFileSync(s.main, `${line.slice(line.length - 40)}\n`);
  assert.match(hook(s, 'src/orders.js'), /ORD-001/);
});

// 3
test('silent when the context already ran `where` or read the node since the compaction', () => {
  const abs = join(ROOT, 'src/orders.js');
  const node = join(ROOT, 'docs/brain/nodes/orders.md');
  const seen = {
    'brain.mjs where': bash('node tools/project-setup/brain.mjs where src/orders.js'),
    'package script from a subfolder': bash('cd src && pnpm brain:where orders.js'),
    'PowerShell, backslashes': call('PowerShell', { command: 'node tools\\project-setup\\brain.mjs where src\\orders.js 2>$null' }),
    'bin/brain, absolute path': bash(`sh tools/project-setup/bin/brain where "${abs}"`),
    'Read of the node': call('Read', { file_path: node }),
    'cat of the node': bash('cat docs/brain/nodes/orders.md | head -40'),
    'cat of the node, stderr dropped': bash('cat docs/brain/nodes/orders.md 2>/dev/null'),
    'Get-Content with options that have an i': call('PowerShell', { command: `Get-Content -LiteralPath "${node}" -Encoding utf8 -ErrorAction SilentlyContinue` }),
    'sed with > inside quotes': bash("sed -n '/->/p' docs/brain/nodes/orders.md"),
    'sed -n of the node, absolute path': bash(`sed -n 1,80p "${node}"`),
  };
  for (const [name, lines] of Object.entries(seen)) assert.equal(hook(session(boundary(), lines), 'src/orders.js'), '', name);
  const notSeen = {
    'where before the compaction': [bash('node tools/project-setup/brain.mjs where src/orders.js'), boundary()],
    'where of another file': [boundary(), bash('node tools/project-setup/brain.mjs where src/mailer.js')],
    'where that failed': [boundary(), bash('node tools/project-setup/brain.mjs where src/orders.js', { error: true })],
    'where of a bare name that is not at the root': [boundary(), bash('node tools/project-setup/brain.mjs where orders.js')],
    'sed -i on the node': [boundary(), bash("sed -i 's/a/b/' docs/brain/nodes/orders.md")],
    'cat >> on the node': [boundary(), bash('cat >> docs/brain/nodes/orders.md <<EOF')],
    'Read of a slice of the node': [boundary(), call('Read', { file_path: node, limit: 3 })],
    'Read of a copy': [boundary(), call('Read', { file_path: `${node}.bak` })],
    'Read of the same node in another repo': [boundary(), call('Read', { file_path: join(dirname(ROOT), 'other/docs/brain/nodes/orders.md') })],
    'git add of the node': [boundary(), bash('git add docs/brain/nodes/orders.md')],
    'Read of another node': [boundary(), call('Read', { file_path: join(ROOT, 'docs/brain/nodes/mailer.md') })],
    'only the summary mentions it': [boundary(), { type: 'user', isCompactSummary: true, message: { role: 'user', content: 'I ran brain.mjs where src/orders.js and read docs/brain/nodes/orders.md' } }],
    'a subagent ran it, not this context': [boundary(), bash('node tools/project-setup/brain.mjs where src/orders.js', { sidechain: true })],
  };
  for (const [name, lines] of Object.entries(notSeen)) assert.match(hook(session(...lines), 'src/orders.js'), /ORD-001/, name);
  // read after the hook already ran once, and the project's own `where` command
  const s = session(boundary());
  assert.match(hook(s, 'src/mailer.js'), /MAI-001/);
  s.add(bash('node tools/project-setup/brain.mjs where src/orders.js'));
  assert.equal(hook(s, 'src/orders.js'), '');
  const root = project(ALL, { ...CONFIG, commands: { where: 'make lookup' } });
  assert.equal(hook(session(boundary(), bash('make lookup src/orders.js')), 'src/orders.js', { root }), '');
});

// 4
test('unmapped, brain folder and outside the project are silent; spaces, accents, notebooks, worktrees work', () => {
  const docs = { id: 'docs', prefix: 'DOC', code: ['docs'], rules: ['- **DOC-001** Docs are short.'] };
  const source = project([...ALL, docs]);
  const parent = tmp('ps2-recall-path-');
  const root = join(parent, 'meu projeto ção').replace(/\\/g, '/');
  renameSync(source, root); // not cpSync: Node 22 garbles a non-ASCII destination on Windows
  const at = (file, opts = {}) => hook(session(boundary()), file, { root, ...opts });

  assert.equal(at('src/unmapped.js'), '');
  assert.match(at('docs/guide.md'), /DOC-001/, 'the node maps docs/');
  assert.equal(at('docs/brain/nodes/orders.md'), '', 'but not the brain itself');
  assert.equal(at('docs/brain/README.md'), '');

  assert.equal(at(`!${join(tmp(), 'loose.js')}`), '', 'outside any project');
  assert.equal(at(`!${join(ROOT, 'src/orders.js')}`), '', 'another project, even with a brain');
  assert.match(at(`!${join(ROOT, 'src/orders.js')}`, { project: ROOT }), /ORD-001/);

  assert.match(at('src/catalog/preço novo.js'), /src\/catalog\/preço novo\.js:\n[\s\S]*CAT-001/, 'a new file with spaces and accents');
  assert.match(at('!src/orders.js'), /ORD-001/, 'a relative path');
  assert.match(at('', { tool: 'NotebookEdit', input: { notebook_path: join(root, 'src/catalog/a.ipynb') } }), /CAT-001/);
  if (process.platform === 'win32') {
    const win = join(root, 'src/orders.js'); // backslashes
    assert.match(at(`!${win}`), /Rules that cover src\/orders\.js:/);
    assert.match(at(`!${win.toUpperCase()}`), /Rules that cover src\/orders\.js:/, 'case does not matter on Windows');
    assert.match(at(`!${win[0].toLowerCase()}${win.slice(1)}`), /ORD-001/);
    // nothing of src/billing exists yet, so the disk cannot correct the case
    assert.match(at('SRC\\Billing\\A.js'), /BIL-001/);
  }

  const wt = join(parent, 'wt').replace(/\\/g, '/');
  git(root, 'worktree', 'add', '-q', '-b', 'side', wt);
  assert.match(hook(session(boundary()), `!${join(wt, 'src/orders.js')}`, { root }), /ORD-001/, 'a worktree of the same repo');
});

// 5
test('at most 3000 characters, saying how to see the rest', () => {
  const rules = Array.from({ length: 40 }, (_, i) => `- **BIG-${String(i + 1).padStart(3, '0')}** ${'a long rule '.repeat(15)}→ \`src/big.js\``);
  const huge = { id: 'huge', prefix: 'HUG', code: ['src/huge.js'], rules: [`- **HUG-001** ${'x'.repeat(5000)}`] };
  const root = project([{ id: 'big', prefix: 'BIG', code: ['src/big.js'], rules }, huge]);
  const s = session(boundary());
  const text = hook(s, 'src/big.js', { root });
  assert.ok(text.length <= 3000, `${text.length} characters`);
  const shown = rulesIn(text).length;
  assert.ok(shown > 5 && shown < 40, `${shown} rules`);
  assert.ok(text.includes(`${40 - shown} line(s) left out: run \`node tools/project-setup/brain.mjs where "src/big.js"\` and open the node files.`), text.slice(-300));
  assert.match(text, /the code wins\.$/);
  assert.equal(hook(s, 'src/big.js', { root }), '', 'once per file, even with rules left out');
  const clipped = hook(session(boundary()), 'src/huge.js', { root });
  assert.deepEqual(rulesIn(clipped), ['HUG-001'], 'a huge rule is cut, not dropped');
  assert.ok(clipped.length < 1200);
});

// 6
test('any problem is silence and exit 0', () => {
  const ok = () => session(boundary());
  assert.equal(hook({ main: join(tmp(), 'missing.jsonl') }, 'src/orders.js'), '');
  assert.equal(hook(ok(), 'src/orders.js', { agent: 'nobody' }), '', 'no transcript of the subagent');
  assert.equal(hook(ok(), 'src/orders.js', { stdin: 'not json' }), '');
  assert.equal(hook(ok(), 'src/orders.js', { stdin: '' }), '');
  assert.equal(hook(ok(), 'src/orders.js', { input: {} }), '');
  // broken lines in the transcript are skipped, not fatal
  assert.match(hook(session('{ broken "tool_use" where', boundary(), '"tool_use" where {'), 'src/orders.js'), /ORD-001/);
  const file = join(tmp(), 'not-a-folder');
  writeFileSync(file, 'x');
  assert.equal(hook(ok(), 'src/orders.js', { env: { TMPDIR: file, TMP: file, TEMP: file } }), '', 'no mark can be kept');

  const root = project();
  writeNode(root, { ...NODES[0], prefix: 'bad prefix' });
  assert.equal(hook(ok(), 'src/orders.js', { root }), '', 'the node of the file is broken');
  write(root, 'docs/brain/brain.config.json', '{ broken');
  assert.equal(hook(ok(), 'src/mailer.js', { root }), '', 'the config is broken');
});

const sh = spawnSync(process.platform === 'win32' ? 'where' : 'which', ['sh'], { encoding: 'utf8', env: GIT_ENV });
const SH = sh.status === 0 ? sh.stdout.split(/\r?\n/)[0].trim() : null;

test('the command written to settings.json: runs the hook, finds node off PATH, never exits non-zero', { skip: !SH && 'sh is not available' }, () => {
  const root = join(tmp('ps2-recall-cmd-'), 'um projeto').replace(/\\/g, '/');
  cpSync(project(), root, { recursive: true });
  const group = JSON.parse(read(root, '.claude/settings.json')).hooks.PreToolUse[0];
  assert.equal(group.matcher, 'Edit|Write|MultiEdit|NotebookEdit');
  const run = (env = {}) => {
    const input = JSON.stringify(payload(session(boundary()), 'src/orders.js', { root }));
    const projectDir = process.platform === 'win32' ? root.replace(/\//g, '\\') : root;
    const r = spawnSync(SH, ['-c', group.hooks[0].command], { cwd: root, input, encoding: 'utf8', env: { ...ENV, CLAUDE_PROJECT_DIR: projectDir, ...env } });
    return { code: r.status, out: r.stdout, err: r.stderr };
  };
  const normal = run();
  assert.equal(normal.code, 0, normal.err);
  assert.match(normal.out, /ORD-001/);

  // node off PATH: hooks/find-node.sh finds it
  const bare = { HOME: tmp(), PATH: dirname(SH), Path: dirname(SH), NVM_SYMLINK: dirname(process.execPath), NVM_HOME: '', LOCALAPPDATA: '' };
  assert.match(run(bare).out, /ORD-001/);

  // a node that cannot run the script (too old: it dies with a syntax error)
  const fake = tmp('ps2-oldnode-');
  writeFileSync(join(fake, 'node'), '#!/bin/sh\necho "SyntaxError: boom" >&2\nexit 1\n', { mode: 0o755 });
  assert.deepEqual(run({ PATH: `${fake}${delimiter}${ENV.PATH}` }), { code: 0, out: '', err: '' });

  // scripts that are not there (another branch, incomplete copy): exit 2 would block the edit
  const silent = { code: 0, out: '', err: '' };
  for (const gone of ['hooks/find-node.sh', 'hooks/recall.sh']) {
    rmSync(join(root, 'tools/project-setup', gone));
    assert.deepEqual(run(bare), silent, gone);
    if (gone.endsWith('find-node.sh')) assert.equal(spawnSync(SH, [join(root, 'tools/project-setup/hooks/recall.sh').replace(/\\/g, '/')], { input: '{}', env: { ...ENV, ...bare } }).status, 0, 'the wrapper alone');
  }
  assert.match(run().out, /ORD-001/, 'with node on PATH the wrapper is not needed');
  rmSync(join(root, 'tools/project-setup/recall.mjs'));
  assert.deepEqual(run(), silent, 'recall.mjs');
});
