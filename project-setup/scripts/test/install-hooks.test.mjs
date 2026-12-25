// project-setup v0.4.1
import assert from 'node:assert/strict';
import { spawnSync } from 'node:child_process';
import { existsSync, readFileSync, rmSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { after, test } from 'node:test';
import { loadConfig } from '../lib/config.mjs';
import { chainLine, claudeEntry, codexEntry, gitattributesLines, hooksPathScope, mergeHook, preEditEntry, renderSession, SESSION_TEMPLATE } from '../install-hooks.mjs';
import { cleanup, commit, CONFIG, git, GIT_ENV, gitRaw, installScripts, makeRepo, read, runScript, SKILL, tmp, write } from './fixtures/brain-helpers.mjs';

after(cleanup);

function setup(config = CONFIG) {
  const root = makeRepo({ config });
  const dir = installScripts(root);
  return { root, script: join(root, dir, 'install-hooks.mjs') };
}
const run = (s, ...args) => runScript(s.script, s.root, args);
const hooksPath = (root) => gitRaw(root, ['config', '--get', 'core.hooksPath']).out.trim();
const template = (name) => readFileSync(join(SKILL, 'templates', name), 'utf8').replace(/\r\n/g, '\n');

test('templates stay equal to what the installer generates', () => {
  const root = makeRepo();
  const cfg = loadConfig(root);
  assert.equal(template('hooks/brain-session.txt'), SESSION_TEMPLATE);
  const claude = template('hooks/claude-settings.fragment.json').replace('{sessionFile}', cfg.sessionFile);
  assert.deepEqual(JSON.parse(claude), { hooks: { SessionStart: [claudeEntry(cfg)] } });
  const reminder = template('hooks/claude-recall.fragment.json').replace('{scriptsDir}', 'tools/project-setup');
  assert.deepEqual(JSON.parse(reminder), { hooks: { PreToolUse: [preEditEntry('tools/project-setup')] } });
  const codex = codexEntry(cfg, root);
  const win = codex.hooks[0].commandWindows.match(/"(.+)"$/)[1];
  assert.match(win, /^[A-Za-z]:\\.+\\docs\\brain\\session\.txt$|^\\.+session\.txt$/);
  const fragment = template('hooks/codex-hooks.fragment.json').replace('{sessionFile}', cfg.sessionFile).replace('{sessionFileWindowsAbsolute}', win.replace(/\\/g, '\\\\'));
  assert.deepEqual(JSON.parse(fragment), { hooks: { SessionStart: [codex] } });
  assert.deepEqual(template('gitattributes-snippet').trim().split('\n'), gitattributesLines('tools/project-setup', cfg));
  // without a config: only the script lines (the generated files are located by the config)
  assert.deepEqual(gitattributesLines('tools/project-setup'), template('gitattributes-snippet').trim().split('\n').slice(0, 4));
  const session = renderSession(cfg);
  assert.match(session, /Business-rules brain \(Shop\)/);
  assert.match(session, /`node tools\/project-setup\/brain\.mjs where <file>`/);
  assert.doesNotMatch(session, /\{\w+\}/);
});

test('mergeHook: adds once, keeps other hooks, updates a changed field', () => {
  const entry = { hooks: [{ type: 'command', command: 'cat x', timeout: 10 }] };
  const existing = { permissions: { ask: ['a'] }, hooks: { PreToolUse: [{ matcher: 'Bash', hooks: [{ type: 'command', command: 'other' }] }], SessionStart: [{ hooks: [{ type: 'command', command: 'mine' }] }] } };
  const first = mergeHook(existing, 'SessionStart', entry);
  assert.deepEqual([first.changed, first.how], [true, 'added']);
  assert.deepEqual(first.doc.permissions, existing.permissions);
  assert.deepEqual(first.doc.hooks.PreToolUse, existing.hooks.PreToolUse);
  assert.deepEqual(first.doc.hooks.SessionStart.map((g) => g.hooks[0].command), ['mine', 'cat x']);
  assert.equal(existing.hooks.SessionStart.length, 1, 'input is not mutated');
  const second = mergeHook(first.doc, 'SessionStart', entry);
  assert.deepEqual([second.changed, second.how], [false, 'present']);
  const moved = mergeHook(first.doc, 'SessionStart', { hooks: [{ type: 'command', command: 'cat x', timeout: 20 }] });
  assert.deepEqual([moved.changed, moved.how], [true, 'updated timeout']);
  assert.equal(moved.doc.hooks.SessionStart.length, 2);
  assert.deepEqual(mergeHook({}, 'SessionStart', entry).doc, { hooks: { SessionStart: [entry] } });
});

test('dry run is the default and writes nothing', () => {
  const s = setup();
  const before = git(s.root, 'status', '--porcelain');
  const r = run(s, '--targets', 'git,claude,codex');
  assert.equal(r.code, 0);
  assert.match(r.out, /~ \[git\] core\.hooksPath: would set to tools\/project-setup\/hooks/);
  assert.match(r.out, /~ \[claude\] \.claude\/settings\.json: would: SessionStart hook added \(new file\)/);
  assert.match(r.out, /~ \[codex\] \.codex\/hooks\.json/);
  assert.match(r.out, /~ \[session\] docs\/brain\/session\.txt: would create/);
  assert.match(r.out, /dry run: \d+ change\(s\) pending, nothing written\. Rerun with --apply\./);
  assert.equal(git(s.root, 'status', '--porcelain'), before);
  assert.equal(hooksPath(s.root), '');
  for (const f of ['.claude/settings.json', '.codex/hooks.json', 'docs/brain/session.txt', '.gitattributes']) assert.equal(existsSync(join(s.root, f)), false, f);
});

test('--apply installs; a second run changes nothing; existing hooks are kept', () => {
  const s = setup();
  write(s.root, '.claude/settings.json', JSON.stringify({ enabledMcpjsonServers: ['x'], hooks: { PreToolUse: [{ matcher: 'Bash', hooks: [{ type: 'command', command: 'echo mine' }] }], SessionStart: [{ hooks: [{ type: 'command', command: 'echo hello' }] }] } }));
  write(s.root, '.gitattributes', '*.png binary\n');
  const r = run(s, '--apply', '--targets', 'git,claude,codex');
  assert.equal(r.code, 0, r.out + r.err);
  assert.equal(hooksPath(s.root), 'tools/project-setup/hooks');
  const settings = JSON.parse(read(s.root, '.claude/settings.json'));
  assert.deepEqual(settings.enabledMcpjsonServers, ['x']);
  // a PreToolUse hook of the project stays as it was, and the reminder is not added
  assert.deepEqual(settings.hooks.PreToolUse, [{ matcher: 'Bash', hooks: [{ type: 'command', command: 'echo mine' }] }]);
  assert.deepEqual(settings.hooks.SessionStart.map((g) => g.hooks[0].command), ['echo hello', 'cat "${CLAUDE_PROJECT_DIR:-.}/docs/brain/session.txt"']);
  const codex = JSON.parse(read(s.root, '.codex/hooks.json')).hooks.SessionStart[0].hooks[0];
  assert.equal(codex.command, 'cat "$(git rev-parse --show-toplevel)/docs/brain/session.txt"');
  assert.match(codex.commandWindows, /^cmd\.exe \/d \/c type ".*session\.txt"$/);
  assert.match(read(s.root, '.gitignore'), /^\.codex\/hooks\.json$/m);
  assert.equal(gitRaw(s.root, ['check-ignore', '-q', '.codex/hooks.json']).code, 0);
  assert.match(read(s.root, 'docs/brain/session.txt'), /Business-rules brain \(Shop\)/);
  const attrs = read(s.root, '.gitattributes');
  assert.match(attrs, /^\*\.png binary\ntools\/project-setup\/hooks\/commit-msg text eol=lf\n/);
  // idempotent
  const snapshot = ['.claude/settings.json', '.codex/hooks.json', '.gitattributes', '.gitignore', 'docs/brain/session.txt'].map((f) => read(s.root, f));
  const again = run(s, '--apply', '--targets', 'git,claude,codex', '--json');
  assert.equal(again.code, 0);
  const doc = JSON.parse(again.out);
  assert.deepEqual(doc.actions.filter((a) => a.status !== 'ok'), []);
  assert.deepEqual(['.claude/settings.json', '.codex/hooks.json', '.gitattributes', '.gitignore', 'docs/brain/session.txt'].map((f) => read(s.root, f)), snapshot);
  // the session text is a project doc: an edited copy is never overwritten
  write(s.root, 'docs/brain/session.txt', 'custom\n');
  run(s, '--apply');
  assert.equal(read(s.root, 'docs/brain/session.txt'), 'custom\n');
});

const GENERATED = ['INDEX.md', 'GRAPH.md', 'graph.json', 'tokens.json'];

test('.gitattributes pins the generated brain files to LF, at the paths of the config', () => {
  const s = setup({ ...CONFIG, paths: { brain: 'knowledge/brain' } });
  const cfg = loadConfig(s.root);
  assert.deepEqual(gitattributesLines('tools/project-setup', cfg).slice(4), GENERATED.map((f) => `knowledge/brain/${f} text eol=lf`));
  const r = run(s, '--apply', '--targets', 'git');
  assert.equal(r.code, 0, r.out + r.err);
  const lines = read(s.root, '.gitattributes').split('\n');
  for (const f of GENERATED) assert.ok(lines.includes(`knowledge/brain/${f} text eol=lf`), f);
  assert.equal(lines.some((l) => l.startsWith('docs/brain/')), false, 'no hardcoded default path');
  // default layout: the default paths; a rule that is already there is not added twice
  const d = setup();
  write(d.root, '.gitattributes', 'docs/brain/INDEX.md text eol=lf\n');
  assert.equal(run(d, '--apply', '--targets', 'git').code, 0);
  const got = read(d.root, '.gitattributes').split('\n').filter((l) => l.startsWith('docs/brain/'));
  assert.deepEqual(got.sort(), GENERATED.map((f) => `docs/brain/${f} text eol=lf`).sort());
});

test('core.autocrlf=true: after install and a commit, build and tokens leave git status clean', () => {
  const crlf = (root) => {
    git(root, 'config', 'core.autocrlf', 'true');
    // a fresh Windows checkout: every text file comes out with CRLF
    git(root, 'rm', '-rq', '--cached', '.');
    git(root, 'reset', '-q', '--hard');
  };
  const regenerate = (s) => {
    const dir = dirname(s.script);
    for (const [script, args] of [['brain.mjs', ['build']], ['tokens.mjs', []]]) {
      const r = runScript(join(dir, script), s.root, args);
      assert.equal(r.code, 0, r.out + r.err);
    }
    return git(s.root, 'status', '--porcelain');
  };
  const s = setup();
  regenerate(s);
  commit(s.root, 'chore: scripts and tokens.json');
  crlf(s.root);
  for (const f of GENERATED) assert.match(read(s.root, `docs/brain/${f}`), /\r\n/, `${f}: the checkout has CRLF`);
  // the gap: without the rule, a build leaves the four files modified with an empty diff
  assert.deepEqual(regenerate(s).split('\n').map((l) => l.trim()), GENERATED.map((f) => `M docs/brain/${f}`).sort());
  assert.equal(git(s.root, 'diff', '--stat'), '');
  git(s.root, 'reset', '-q', '--hard');
  const dry = run(s, '--targets', 'git');
  assert.match(dry.out, /~ \[git\] docs\/brain\/INDEX\.md: has CRLF line endings: would convert to LF/);
  assert.match(read(s.root, 'docs/brain/INDEX.md'), /\r\n/, 'a dry run converts nothing');
  const r = run(s, '--apply', '--targets', 'git');
  assert.equal(r.code, 0, r.out + r.err);
  for (const f of GENERATED) {
    assert.ok(r.out.includes(`+ [git] docs/brain/${f}: converted CRLF to LF`), r.out);
    assert.equal(read(s.root, `docs/brain/${f}`).includes('\r'), false, f);
  }
  // converted files are not left as phantom changes, even before the commit
  assert.equal(git(s.root, 'status', '--porcelain').split('\n').some((l) => GENERATED.some((f) => l.endsWith(`docs/brain/${f}`))), false);
  commit(s.root, 'chore: hooks');
  assert.equal(regenerate(s), '');
  // a fresh checkout with the rule gets LF and stays clean too
  git(s.root, 'rm', '-rq', '--cached', '.');
  git(s.root, 'reset', '-q', '--hard');
  assert.equal(read(s.root, 'docs/brain/INDEX.md').includes('\r'), false);
  assert.match(read(s.root, 'docs/brain/nodes/orders.md'), /\r\n/, 'other files still follow autocrlf');
  assert.equal(regenerate(s), '');
});

test('core.autocrlf=true: a build that ran before the install (LF on disk, stale size in the index) is fixed too', () => {
  const s = setup();
  const dir = dirname(s.script);
  const regenerate = () => {
    for (const [script, args] of [['brain.mjs', ['build']], ['tokens.mjs', []]]) {
      const r = runScript(join(dir, script), s.root, args);
      assert.equal(r.code, 0, r.out + r.err);
    }
    return git(s.root, 'status', '--porcelain');
  };
  regenerate();
  commit(s.root, 'chore: scripts and tokens.json');
  git(s.root, 'config', 'core.autocrlf', 'true');
  git(s.root, 'rm', '-rq', '--cached', '.');
  git(s.root, 'reset', '-q', '--hard');
  // the build rewrites the four files in LF; the index still has the size of the CRLF checkout
  assert.deepEqual(regenerate().split('\n').map((l) => l.trim()), GENERATED.map((f) => `M docs/brain/${f}`).sort());
  for (const f of GENERATED) assert.equal(read(s.root, `docs/brain/${f}`).includes('\r'), false, f);
  const dry = run(s, '--targets', 'git');
  assert.match(dry.out, /docs\/brain\/INDEX\.md: index keeps a stale size: would refresh the entry \(same blob\)/);
  const before = git(s.root, 'ls-files', '-s', '--', 'docs/brain');
  const r = run(s, '--apply', '--targets', 'git');
  assert.equal(r.code, 0, r.out + r.err);
  for (const f of GENERATED) assert.ok(r.out.includes(`+ [git] docs/brain/${f}: refreshed its index entry (same blob)`), r.out);
  assert.equal(git(s.root, 'ls-files', '-s', '--', 'docs/brain'), before, 'the index gets back the same blobs');
  assert.equal(git(s.root, 'status', '--porcelain').split('\n').some((l) => GENERATED.some((f) => l.endsWith(`docs/brain/${f}`))), false);
  commit(s.root, 'chore: hooks');
  assert.equal(regenerate(), '');
});

test('a real edit of a generated file is never staged by the index refresh', () => {
  const s = setup();
  const dir = dirname(s.script);
  assert.equal(runScript(join(dir, 'brain.mjs'), s.root, ['build']).code, 0);
  commit(s.root, 'chore: build');
  write(s.root, 'docs/brain/INDEX.md', `${read(s.root, 'docs/brain/INDEX.md')}\nhand edit\n`);
  const before = git(s.root, 'ls-files', '-s', '--', 'docs/brain/INDEX.md');
  const r = run(s, '--apply', '--targets', 'git');
  assert.equal(r.code, 0, r.out + r.err);
  assert.equal(r.out.includes('docs/brain/INDEX.md: refreshed'), false, r.out);
  assert.equal(git(s.root, 'ls-files', '-s', '--', 'docs/brain/INDEX.md'), before);
  assert.equal(git(s.root, 'diff', '--cached', '--name-only', '--', 'docs/brain'), '', 'nothing of the brain staged');
  assert.equal(git(s.root, 'diff', '--name-only', '--', 'docs/brain/INDEX.md'), 'docs/brain/INDEX.md', 'the edit stays in the worktree');
});

test('default targets: git + claude; codex only when .codex/ exists', () => {
  const s = setup();
  const r = JSON.parse(run(s, '--json').out);
  assert.deepEqual([...new Set(r.actions.map((a) => a.target))].sort(), ['claude', 'git', 'session']);
  write(s.root, '.codex/config.toml', '');
  const r2 = JSON.parse(run(s, '--json').out);
  assert.ok(r2.actions.some((a) => a.target === 'codex'));
  assert.equal(run(s, '--targets', 'git,nope').code, 2);
});

test('an existing core.hooksPath is not overwritten: manual step with the chain line', () => {
  const s = setup();
  git(s.root, 'config', 'core.hooksPath', '.husky');
  const r = run(s, '--apply', '--targets', 'git');
  assert.equal(r.code, 1);
  assert.equal(hooksPath(s.root), '.husky');
  const line = 'if [ -f tools/project-setup/hooks/commit-msg ]; then sh tools/project-setup/hooks/commit-msg "$1" || exit 1; fi';
  assert.equal(chainLine('tools/project-setup/hooks/commit-msg'), line);
  assert.ok(r.out.includes(`! [git] core.hooksPath: already set to ".husky" (not changed). Chain the brain hook: add this line to .husky/commit-msg (create it, executable, starting with #!/bin/sh, if it does not exist): ${line}`), r.out);
  // the guarded line is a no-op (exit 0) where the scripts are missing, even as the last command
  const lone = tmp('ps2-chain-');
  write(lone, 'hook.sh', `#!/bin/sh\nset -e\n${line}\n`);
  assert.equal(spawnSync('sh', ['hook.sh', 'msg'], { cwd: lone, env: GIT_ENV }).status, 0);
  // once chained, it reports ok
  write(s.root, '.husky/commit-msg', `#!/bin/sh\n${line}\n`);
  const ok = run(s, '--apply', '--targets', 'git');
  assert.equal(ok.code, 0, ok.out);
  assert.match(ok.out, /= \[git\] core\.hooksPath: "\.husky" kept; its commit-msg already chains/);
  // husky >= 9: core.hooksPath is .husky/_ (wrappers); the user's hook file is .husky/commit-msg
  git(s.root, 'config', 'core.hooksPath', '.husky/_');
  const husky9 = run(s, '--apply', '--targets', 'git');
  assert.equal(husky9.code, 0, husky9.out);
  write(s.root, '.husky/commit-msg', '#!/bin/sh\nnpx commitlint --edit "$1"\n');
  const todo = run(s, '--targets', 'git');
  assert.equal(todo.code, 1);
  assert.match(todo.out, /add this line to \.husky\/commit-msg /);
  assert.equal(hooksPath(s.root), '.husky/_');
});

test('active hooks in .git/hooks are not disabled: manual step', () => {
  const s = setup();
  write(s.root, '.git/hooks/pre-commit', '#!/bin/sh\nexit 0\n');
  const r = run(s, '--apply', '--targets', 'git');
  assert.equal(r.code, 1);
  assert.equal(hooksPath(s.root), '');
  assert.match(r.out, /\.git\/hooks has active hooks \(pre-commit\) that core\.hooksPath would disable/);
});

test('CRLF hook scripts are converted; invalid settings JSON is left alone; tracked codex file is flagged', () => {
  const s = setup();
  const hook = 'tools/project-setup/hooks/commit-msg';
  write(s.root, hook, read(s.root, hook).replace(/\n/g, '\r\n'));
  write(s.root, '.claude/settings.json', '{ not json');
  write(s.root, '.codex/hooks.json', '{}');
  git(s.root, 'add', '-f', '.codex/hooks.json');
  const dry = run(s, '--targets', 'git,claude,codex');
  assert.match(dry.out, /has CRLF line endings: would convert to LF/);
  const r = run(s, '--apply', '--targets', 'git,claude,codex');
  assert.equal(r.code, 1);
  assert.equal(read(s.root, hook).includes('\r'), false);
  assert.equal(read(s.root, '.claude/settings.json'), '{ not json');
  assert.match(r.out, /! \[claude\] \.claude\/settings\.json: not valid JSON/);
  assert.match(r.out, /! \[codex\] \.gitignore: \.codex\/hooks\.json is tracked/);
});

test('the installer must run from the copy inside the project', () => {
  const root = makeRepo();
  const r = runScript(join(SKILL, 'scripts', 'install-hooks.mjs'), root, [], GIT_ENV);
  assert.equal(r.code, 2);
  assert.match(r.err, /run the copy that lives inside the project/);
});

test('a core.hooksPath from the global git config is left alone and nothing is chained there', () => {
  const s = setup();
  const globalCfg = join(tmp('ps2-global-'), 'gitconfig');
  write(dirname(globalCfg), 'gitconfig', '[core]\n\thooksPath = ~/.githooks\n');
  const env = { ...GIT_ENV, GIT_CONFIG_GLOBAL: globalCfg };
  const r = runScript(s.script, s.root, ['--apply', '--targets', 'git'], env);
  assert.equal(r.code, 1, r.out + r.err);
  assert.match(r.out, /! \[git\] core\.hooksPath: set to "~\/\.githooks" in the global git config, which applies to every repo of this machine \(not changed, and the brain hook is not chained there\)/);
  assert.match(r.out, /git config --local core\.hooksPath tools\/project-setup\/hooks/);
  assert.doesNotMatch(r.out, /add this line to/);
  assert.equal(gitRaw(s.root, ['config', '--local', '--get', 'core.hooksPath']).out.trim(), '', 'no local value was written');
  assert.equal(read(dirname(globalCfg), 'gitconfig'), '[core]\n\thooksPath = ~/.githooks\n', 'the global config is untouched');
  // the user's choice: a local value wins over the global one and is then reported as installed
  git(s.root, 'config', '--local', 'core.hooksPath', 'tools/project-setup/hooks');
  const ok = runScript(s.script, s.root, ['--apply', '--targets', 'git'], env);
  assert.equal(ok.code, 0, ok.out);
  assert.match(ok.out, /= \[git\] core\.hooksPath: already tools\/project-setup\/hooks/);
});

test('hooksPathScope tells the scope of the effective value', () => {
  const s = setup();
  assert.deepEqual(hooksPathScope(s.root), { scope: null, value: null });
  git(s.root, 'config', '--local', 'core.hooksPath', '.husky');
  assert.deepEqual(hooksPathScope(s.root), { scope: 'local', value: '.husky' });
});

test('a git write that fails is reported as a manual step, not as installed', () => {
  // core.hooksPath: the config file is locked, so `git config --local` fails
  const s = setup();
  write(s.root, '.git/config.lock', '');
  const r = run(s, '--apply', '--targets', 'git');
  assert.equal(r.code, 1, r.out);
  assert.match(r.out, /! \[git\] core\.hooksPath: could not write core\.hooksPath to the git config of this repo \(it reads ""\): run git config --local core\.hooksPath tools\/project-setup\/hooks/);
  assert.doesNotMatch(r.out, /\+ \[git\] core\.hooksPath/);
  rmSync(join(s.root, '.git/config.lock'));
  assert.equal(run(s, '--apply', '--targets', 'git').code, 0);
  assert.equal(hooksPath(s.root), 'tools/project-setup/hooks');
  // executable bit: the scripts are tracked as 100644 and the index is locked
  const t = setup();
  commit(t.root, 'chore: scripts');
  git(t.root, 'update-index', '--chmod=-x', '--', 'tools/project-setup/hooks/commit-msg', 'tools/project-setup/bin/brain');
  write(t.root, '.git/index.lock', '');
  const locked = run(t, '--apply', '--targets', 'git');
  assert.equal(locked.code, 1, locked.out);
  assert.match(locked.out, /! \[git\] tools\/project-setup\/hooks\/commit-msg: could not mark it executable in the git index: run git update-index --chmod=\+x tools\/project-setup\/hooks\/commit-msg/);
  rmSync(join(t.root, '.git/index.lock'));
  const fixed = run(t, '--apply', '--targets', 'git');
  assert.equal(fixed.code, 0, fixed.out);
  assert.match(fixed.out, /\+ \[git\] tools\/project-setup\/hooks\/commit-msg: marked executable in the index/);
  assert.match(git(t.root, 'ls-files', '-s', '--', 'tools/project-setup/hooks/commit-msg'), /^100755 /);
});

test('the reminder after a compaction is off unless --recall asks for it, and stays once it is on', () => {
  const s = setup();
  const events = () => Object.keys(JSON.parse(read(s.root, '.claude/settings.json')).hooks);
  // a missing recall script is no problem while the reminder is off
  rmSync(join(s.root, 'tools/project-setup/hooks/recall.sh'));
  const off = run(s, '--apply');
  assert.equal(off.code, 0, off.out + off.err);
  assert.doesNotMatch(off.out, /recall|PreToolUse/);
  assert.deepEqual(events(), ['SessionStart']);
  installScripts(s.root);
  assert.equal(run(s, '--apply').code, 0);
  assert.deepEqual(events(), ['SessionStart']);
  assert.equal(run(s, '--apply', '--recall').code, 0);
  assert.deepEqual(events(), ['SessionStart', 'PreToolUse']);
  // a project that turned it on keeps it on a later run without the flag
  const later = run(s, '--apply');
  assert.match(later.out, /= \[claude\] \.claude\/settings\.json: PreToolUse hook present/);
  assert.deepEqual(events(), ['SessionStart', 'PreToolUse']);
  // a hook of the project that only looks like it does not turn it on, and is not duplicated
  for (const command of ['node scripts/my-recall.mjs', 'node tools/project-setup/recall.mjs']) {
    const own = [{ matcher: 'Edit', hooks: [{ type: 'command', command }] }];
    write(s.root, '.claude/settings.json', JSON.stringify({ hooks: { PreToolUse: own } }));
    assert.equal(run(s, '--apply').code, 0);
    assert.deepEqual(JSON.parse(read(s.root, '.claude/settings.json')).hooks.PreToolUse, own);
  }
  const bad = run(s, '--recall', '--targets', 'git');
  assert.equal(bad.code, 2);
  assert.match(bad.err, /--recall needs the claude target/);
});

test('--recall: SessionStart and PreToolUse; CRLF and missing hook scripts; uninstall is documented', () => {
  const s = setup();
  const dry = run(s, '--targets', 'claude', '--recall');
  assert.match(dry.out, /~ \[claude\] \.claude\/settings\.json: would: PreToolUse hook added \(new file\)/);
  const sh = 'tools/project-setup/hooks/recall.sh';
  write(s.root, sh, read(s.root, sh).replace(/\r?\n/g, '\r\n'));
  const r = run(s, '--apply', '--targets', 'claude', '--recall');
  assert.equal(r.code, 0, r.out + r.err);
  assert.equal(read(s.root, sh).includes('\r'), false);
  const again = JSON.parse(run(s, '--apply', '--targets', 'claude', '--recall', '--json').out);
  assert.deepEqual(again.actions.filter((a) => a.status !== 'ok'), []);
  assert.equal(JSON.parse(read(s.root, '.claude/settings.json')).hooks.PreToolUse.length, 1);

  // without the script the PreToolUse hook is not installed; SessionStart still is
  const t = setup();
  rmSync(join(t.root, 'tools/project-setup/recall.mjs'));
  const partial = run(t, '--apply', '--targets', 'claude', '--recall');
  assert.equal(partial.code, 1);
  assert.match(partial.out, /! \[claude\] tools\/project-setup\/recall\.mjs: hook script is missing/);
  const hooks = JSON.parse(read(t.root, '.claude/settings.json')).hooks;
  assert.deepEqual(Object.keys(hooks), ['SessionStart']);

  const uninstall = readFileSync(join(SKILL, 'modules', 'hooks.md'), 'utf8').split('\n').find((l) => l.startsWith('- **Uninstall**'));
  assert.match(uninstall, /PreToolUse entry that runs `recall\.mjs` from `\.claude\/settings\.json`/);
});
