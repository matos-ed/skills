// project-setup v0.2.0
import assert from 'node:assert/strict';
import { spawnSync } from 'node:child_process';
import { existsSync, readFileSync, rmSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { after, test } from 'node:test';
import { loadConfig } from '../lib/config.mjs';
import { chainLine, claudeEntry, codexEntry, gitattributesLines, hooksPathScope, mergeHook, renderSession, SESSION_TEMPLATE } from '../install-hooks.mjs';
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
  assert.deepEqual(JSON.parse(template('hooks/claude-settings.fragment.json').replace('{sessionFile}', cfg.sessionFile)), { hooks: { SessionStart: [claudeEntry(cfg)] } });
  const codex = codexEntry(cfg, root);
  const win = codex.hooks[0].commandWindows.match(/"(.+)"$/)[1];
  assert.match(win, /^[A-Za-z]:\\.+\\docs\\brain\\session\.txt$|^\\.+session\.txt$/);
  const fragment = template('hooks/codex-hooks.fragment.json').replace('{sessionFile}', cfg.sessionFile).replace('{sessionFileWindowsAbsolute}', win.replace(/\\/g, '\\\\'));
  assert.deepEqual(JSON.parse(fragment), { hooks: { SessionStart: [codex] } });
  assert.deepEqual(template('gitattributes-snippet').trim().split('\n'), gitattributesLines('tools/project-setup'));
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
  assert.equal(settings.hooks.PreToolUse[0].hooks[0].command, 'echo mine');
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
