// project-setup v0.4.1
// Installs the brain hooks of this clone. Dry run by default; --apply writes.
//   git     core.hooksPath -> <this folder>/hooks (commit-msg), LF line endings (sh scripts and
//           generated brain files), executable bit
//   claude  .claude/settings.json: SessionStart prints the brain session text. Only with --recall:
//           PreToolUse on file edits runs recall.mjs (the rules again, after a compaction)
//   codex   .codex/hooks.json: the same, generated per clone (absolute path), kept out of git
// Merges are idempotent and keep every hook that is already there. A core.hooksPath that is
// already set (husky, another tool) is never overwritten: the output explains how to chain.
import { execFileSync } from 'node:child_process';
import { chmodSync, existsSync, readdirSync, readFileSync } from 'node:fs';
import { dirname, join, relative, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';
import { EXIT, parseArgs, runCli, UsageError } from './lib/cli.mjs';
import { findRoot, loadConfig } from './lib/config.mjs';
import { toPosix, VERSION, writeText } from './lib/fsutil.mjs';
import { isMain } from './gate-lib.mjs';

const USAGE = `usage: install-hooks.mjs [--apply] [--targets git,claude,codex] [--recall] [--json] [--root <dir>] [--config <file>]
       install-hooks.mjs version
--recall also adds the Claude Code reminder after a context compaction (off by default)`;

const TARGETS = ['git', 'claude', 'codex'];

/** Session text; the template copy is templates/hooks/brain-session.txt (kept equal by a test). */
export const SESSION_TEMPLATE = `Business-rules brain ({project}): before a task, read {index} (before the spec) and open only the nodes the task touches. Before editing a file, run \`{where} <file>\` to see which nodes and rules cover it.
A node is a hint, not the truth: confirm the rule at its anchor (\`path#symbol\`). If code and node disagree, the code wins and the gap goes under "{divergences}".
Changed a business rule? In the same commit: update the node (new rule id, never reused; a removed rule stays struck through; a "{history}" line) and run \`{build}\` then \`{check}\`.
Mapped code changed but no rule did: add the trailer \`{waiver} (<node-id>)\` on its own line of the commit message. The git commit-msg hook blocks commits that leave the brain behind. Step by step: skill \`brain\`.
`;

export function renderSession(config) {
  const vars = {
    project: config.project,
    index: config.indexFile,
    where: config.commands.where,
    build: config.commands.build,
    check: config.commands.check,
    waiver: config.waiver,
    divergences: config.sections.divergences,
    history: config.sections.history,
  };
  return SESSION_TEMPLATE.replace(/\{(\w+)\}/g, (m, k) => (k in vars ? vars[k] : m));
}

/** SessionStart group for .claude/settings.json (templates/hooks/claude-settings.fragment.json). */
export function claudeEntry(config) {
  return { hooks: [{ type: 'command', command: `cat "\${CLAUDE_PROJECT_DIR:-.}/${config.sessionFile}"`, timeout: 10 }] };
}

/** PreToolUse group for .claude/settings.json, opt-in (templates/hooks/claude-recall.fragment.json). */
export function preEditEntry(scriptsRel) {
  // It runs at every edit: node on PATH is called directly (one process less), hooks/recall.sh
  // finds it otherwise. Guarded and ending in `exit 0`: exit code 2 would block the edit.
  const command = [
    `d="\${CLAUDE_PROJECT_DIR:-.}/${scriptsRel}"`,
    '[ -f "$d/recall.mjs" ] && command -v node >/dev/null 2>&1 && { node "$d/recall.mjs" 2>/dev/null; exit 0; }',
    '[ -f "$d/hooks/recall.sh" ] && sh "$d/hooks/recall.sh"',
    'exit 0',
  ].join('; ');
  return { matcher: 'Edit|Write|MultiEdit|NotebookEdit', hooks: [{ type: 'command', command, timeout: 10 }] };
}

/** SessionStart group for .codex/hooks.json (templates/hooks/codex-hooks.fragment.json). */
export function codexEntry(config, root) {
  const win = `${resolve(root)}\\${config.sessionFile.replace(/\//g, '\\')}`.replace(/\//g, '\\');
  return {
    hooks: [
      {
        type: 'command',
        command: `cat "$(git rev-parse --show-toplevel)/${config.sessionFile}"`,
        commandWindows: `cmd.exe /d /c type "${win}"`,
        timeout: 10,
      },
    ],
  };
}

/**
 * .gitattributes lines (templates/gitattributes-snippet): the sh scripts of a scripts folder and,
 * with a config, the generated brain files. `build` writes those in LF; without the rule a clone
 * with core.autocrlf=true shows them as modified after every build, with an empty diff.
 */
export function gitattributesLines(dir, config = null) {
  const lines = [`${dir}/hooks/commit-msg text eol=lf`, `${dir}/hooks/*.sh text eol=lf`, `${dir}/bin/brain text eol=lf`, `${dir}/**/*.cmd text eol=crlf`];
  if (config) for (const f of [config.indexFile, config.graphMdFile, config.graphFile, config.tokensFile]) lines.push(`${f} text eol=lf`);
  return lines;
}

/**
 * Adds `entry` to hooks[event] of a settings document unless a hook with the same `command` is
 * already there (then only differing fields of that hook are updated). Returns
 * {doc, changed, how}; never removes or reorders anything else.
 */
export function mergeHook(doc, event, entry) {
  const out = doc && typeof doc === 'object' && !Array.isArray(doc) ? structuredCloneSafe(doc) : {};
  if (!out.hooks || typeof out.hooks !== 'object' || Array.isArray(out.hooks)) out.hooks = {};
  if (!Array.isArray(out.hooks[event])) out.hooks[event] = [];
  const wanted = entry.hooks[0];
  for (const group of out.hooks[event]) {
    for (const h of Array.isArray(group?.hooks) ? group.hooks : []) {
      if (h?.command !== wanted.command) continue;
      const diff = Object.keys(wanted).filter((k) => JSON.stringify(h[k]) !== JSON.stringify(wanted[k]));
      if (diff.length === 0) return { doc: out, changed: false, how: 'present' };
      for (const k of diff) h[k] = wanted[k];
      return { doc: out, changed: true, how: `updated ${diff.join(', ')}` };
    }
  }
  out.hooks[event].push(entry);
  return { doc: out, changed: true, how: 'added' };
}

const structuredCloneSafe = (v) => JSON.parse(JSON.stringify(v));

function gitTry(root, args) {
  try {
    return execFileSync('git', args, { cwd: root, encoding: 'utf8', stdio: ['ignore', 'pipe', 'pipe'] }).trim();
  } catch {
    return null;
  }
}

function readJsonFile(abs) {
  if (!existsSync(abs)) return { doc: {}, exists: false };
  try {
    return { doc: JSON.parse(readFileSync(abs, 'utf8').replace(/^\uFEFF/, '')), exists: true };
  } catch (err) {
    return { error: err.message, exists: true };
  }
}

/** Is the reminder this installer writes already there? Exact command: a hook of the project with a similar name must not turn it on. */
function hasRecall(doc, scriptsRel) {
  const { command } = preEditEntry(scriptsRel).hooks[0];
  const groups = doc?.hooks?.PreToolUse;
  return Array.isArray(groups) && groups.some((g) => Array.isArray(g?.hooks) && g.hooks.some((h) => h?.command === command));
}

const jsonText = (doc) => `${JSON.stringify(doc, null, 2)}\n`;

/** Plans (and with `apply` performs) the installation. Returns {ok, apply, actions}. */
export function installHooks(root, config, { apply = false, targets = null, recall = false, scriptsDir = dirname(fileURLToPath(import.meta.url)) } = {}) {
  const actions = [];
  const add = (target, item, status, detail) => actions.push({ target, item, status, detail });
  const done = (did, would) => (apply ? did : would);
  const picked = targets ?? TARGETS.filter((t) => t !== 'codex' || existsSync(join(root, '.codex')));

  const rel = toPosix(relative(root, scriptsDir));
  if (rel === '' || rel.startsWith('..')) {
    throw new UsageError(`run the copy that lives inside the project (e.g. tools/project-setup/install-hooks.mjs); ${toPosix(scriptsDir)} is outside ${toPosix(root)}`);
  }
  const hooksRel = `${rel}/hooks`;

  // The session text is a project doc: created once, never overwritten.
  const sessionAbs = join(root, config.sessionFile);
  if (existsSync(sessionAbs)) add('session', config.sessionFile, 'ok', 'present (not overwritten)');
  else {
    if (apply) writeText(sessionAbs, renderSession(config));
    add('session', config.sessionFile, done('changed', 'change'), done('created from the config', 'would create from the config'));
  }

  if (picked.includes('git')) installGit(root, config, { rel, hooksRel, apply, add, done });
  if (picked.includes('claude')) {
    const events = [['SessionStart', claudeEntry(config)]];
    // Off unless asked for; a project that already turned it on keeps it.
    const wanted = recall || hasRecall(readJsonFile(join(root, '.claude/settings.json')).doc, rel);
    const missing = [`${rel}/recall.mjs`, `${hooksRel}/recall.sh`, `${hooksRel}/find-node.sh`].filter((f) => !existsSync(join(root, f)));
    if (wanted && missing.length) add('claude', missing[0], 'manual', 'hook script is missing: recopy the skill scripts (hooks/ and lib/ included)');
    else if (wanted) {
      // A CRLF sh script does not run.
      toLf(root, [`${hooksRel}/recall.sh`, `${hooksRel}/find-node.sh`], { target: 'claude', apply, add, done });
      events.push(['PreToolUse', preEditEntry(rel)]);
    }
    installJson(root, '.claude/settings.json', events, { target: 'claude', apply, add, done });
  }
  if (picked.includes('codex')) {
    const file = '.codex/hooks.json';
    installJson(root, file, [['SessionStart', codexEntry(config, root)]], { target: 'codex', apply, add, done });
    // It carries this clone's absolute path: keep it out of git.
    if (gitTry(root, ['ls-files', '--error-unmatch', '--', file]) !== null) {
      add('codex', '.gitignore', 'manual', `${file} is tracked and now holds an absolute path of this clone: untrack it (git rm --cached ${file}) and add it to .gitignore`);
    } else if (gitTry(root, ['check-ignore', '-q', '--', file]) !== null) add('codex', '.gitignore', 'ok', `${file} is ignored`);
    else {
      if (apply) {
        const abs = join(root, '.gitignore');
        const prev = existsSync(abs) ? readFileSync(abs, 'utf8') : '';
        writeText(abs, `${prev}${prev === '' || prev.endsWith('\n') ? '' : '\n'}# project-setup: generated per clone (absolute path)\n${file}\n`);
      }
      add('codex', '.gitignore', done('changed', 'change'), done(`added ${file}`, `would add ${file}`));
    }
  }
  return { ok: actions.every((a) => a.status !== 'manual'), apply, actions };
}

/**
 * Line that chains the brain hook from an existing commit-msg hook. Guarded: the existing hook
 * keeps working on a branch or checkout where the scripts are not there. An `if` (not `&&`), so a
 * missing file does not turn into a failing last command.
 */
export function chainLine(hook) {
  return `if [ -f ${hook} ]; then sh ${hook} "$1" || exit 1; fi`;
}

/** Effective core.hooksPath and the scope it comes from (local, worktree, global, system...). */
export function hooksPathScope(root) {
  const scoped = gitTry(root, ['config', '--show-scope', '--get', 'core.hooksPath']);
  if (scoped) {
    const tab = scoped.indexOf('\t');
    if (tab > 0) return { scope: scoped.slice(0, tab), value: scoped.slice(tab + 1) };
  }
  // git < 2.26 has no --show-scope: tell local from the rest by asking twice.
  const local = gitTry(root, ['config', '--local', '--get', 'core.hooksPath']);
  if (local) return { scope: 'local', value: local };
  const value = gitTry(root, ['config', '--get', 'core.hooksPath']);
  return value ? { scope: 'global', value } : { scope: null, value: null };
}

function toLf(root, files, { target, apply, add, done }) {
  for (const f of files) {
    const abs = join(root, f);
    if (!existsSync(abs)) continue;
    const text = readFileSync(abs, 'utf8');
    if (text.includes('\r')) {
      if (apply) writeText(abs, text.replace(/\r\n?/g, '\n'));
      add(target, f, done('changed', 'change'), done('converted CRLF to LF', 'has CRLF line endings: would convert to LF'));
    }
  }
}

function installGit(root, config, { rel, hooksRel, apply, add, done }) {
  if (gitTry(root, ['rev-parse', '--git-dir']) === null) {
    add('git', 'core.hooksPath', 'manual', 'not a git repository: run git init, then this installer again');
    return;
  }
  const hook = `${hooksRel}/commit-msg`;
  if (!existsSync(join(root, hook))) {
    add('git', hook, 'manual', 'hook script is missing: recopy the skill scripts (hooks/ and bin/ included)');
    return;
  }

  // 1. LF line endings: a CRLF sh script does not run, and the generated brain files are written
  //    in LF (a CRLF checkout of them shows up as modified after every build).
  const attrsAbs = join(root, '.gitattributes');
  const attrs = existsSync(attrsAbs) ? readFileSync(attrsAbs, 'utf8') : '';
  const have = new Set(attrs.split(/\r?\n/).map((l) => l.trim()));
  const missing = gitattributesLines(rel, config).filter((l) => !have.has(l));
  if (missing.length === 0) add('git', '.gitattributes', 'ok', 'line-ending rules present');
  else {
    if (apply) writeText(attrsAbs, `${attrs}${attrs === '' || attrs.endsWith('\n') ? '' : '\n'}${missing.join('\n')}\n`);
    add('git', '.gitattributes', done('changed', 'change'), done(`added ${missing.length} line-ending rule(s)`, `would add ${missing.length} line-ending rule(s) (LF for the sh scripts and the generated brain files)`));
  }
  toLf(root, [hook, `${hooksRel}/find-node.sh`, `${rel}/bin/brain`], { target: 'git', apply, add, done });
  // The generated files of a checkout made before the rule may still be CRLF, and even when they
  // are LF already (a build ran before the rule, or the rule came in a pull) the index keeps the
  // size of the CRLF checkout: git then shows them as modified with an empty diff after every
  // build. Convert them to LF and, when the content is what the index holds, re-insert the same
  // blob with `update-index --cacheinfo` (zeroed stat, so git compares content again). The index
  // only ever gets back the blob it already had: a real edit of the user is never staged.
  for (const f of [config.indexFile, config.graphMdFile, config.graphFile, config.tokensFile]) {
    const abs = join(root, f);
    if (!existsSync(abs)) continue;
    const text = readFileSync(abs, 'utf8');
    const crlf = text.includes('\r');
    if (crlf && apply) writeText(abs, text.replace(/\r\n?/g, '\n'));
    const entry = gitTry(root, ['ls-files', '-s', '--', f]);
    const m = entry && /^(\d{6}) ([0-9a-f]{40,64}) 0\t/.exec(entry);
    // stat-dirty (diff-files sees a change) but same content (diff does not): only the stat is stale
    const staleStat = m && gitTry(root, ['diff-files', '--quiet', '--', f]) === null && gitTry(root, ['diff', '--quiet', '--', f]) !== null;
    if (!crlf && !staleStat) continue;
    let refreshed = false;
    if (apply && staleStat) refreshed = gitTry(root, ['update-index', '--cacheinfo', `${m[1]},${m[2]},${f}`]) !== null;
    const did = [crlf && 'converted CRLF to LF', staleStat && (refreshed ? 'refreshed its index entry (same blob)' : 'could not refresh its index entry (index.lock?): run git add on it')].filter(Boolean).join('; ');
    const would = [crlf && 'has CRLF line endings: would convert to LF', staleStat && 'index keeps a stale size: would refresh the entry (same blob)'].filter(Boolean).join('; ');
    add('git', f, apply && staleStat && !refreshed ? 'manual' : done('changed', 'change'), done(did, would));
  }

  // 2. Executable bit (git ignores a hook that is not executable on Linux/macOS).
  for (const f of [hook, `${rel}/bin/brain`]) {
    if (!existsSync(join(root, f))) continue;
    if (apply) {
      try {
        chmodSync(join(root, f), 0o755);
      } catch {
        /* Windows: no executable bit on disk */
      }
    }
    const staged = gitTry(root, ['ls-files', '-s', '--', f]);
    if (!staged) add('git', f, 'ok', `not tracked yet: add it with git add --chmod=+x ${f}`);
    else if (staged.startsWith('100755')) add('git', f, 'ok', 'executable in git');
    else if (!apply) add('git', f, 'change', 'would mark executable in the index (git update-index --chmod=+x)');
    else {
      gitTry(root, ['update-index', '--chmod=+x', '--', f]);
      // Trust what git recorded, not the exit code of the command.
      if ((gitTry(root, ['ls-files', '-s', '--', f]) ?? '').startsWith('100755')) add('git', f, 'changed', 'marked executable in the index (commit it)');
      else add('git', f, 'manual', `could not mark it executable in the git index: run git update-index --chmod=+x ${f}`);
    }
  }

  // 3. core.hooksPath. Only a value set in this repo (local or worktree scope) is ours to chain
  //    into; a global or system value applies to every repo and is left alone.
  const chain = chainLine(hook);
  const { value: current, scope } = hooksPathScope(root);
  if (current && scope !== 'local' && scope !== 'worktree') {
    add('git', 'core.hooksPath', 'manual', `set to "${current}" in the ${scope} git config, which applies to every repo of this machine (not changed, and the brain hook is not chained there). To use the brain hook in this repo, set a value for this repo only: git config --local core.hooksPath ${hooksRel} (this repo then stops running the ${scope} hooks; if you need them here too, call them from a wrapper in a hooks folder of this repo)`);
    return;
  }
  const chained = (dir) => {
    const f = join(resolve(root, dir), 'commit-msg');
    return existsSync(f) && readFileSync(f, 'utf8').includes(hook);
  };
  if (current && toPosix(current).replace(/\/+$/, '') === hooksRel) {
    add('git', 'core.hooksPath', 'ok', `already ${hooksRel}`);
    return;
  }
  if (current) {
    // husky >= 9 points core.hooksPath at .husky/_ (its wrappers); the user's hooks are in .husky/.
    const userDir = /(^|\/)_$/.test(toPosix(current).replace(/\/+$/, '')) ? toPosix(current).replace(/\/?_\/*$/, '') || '.' : toPosix(current);
    if (chained(userDir)) add('git', 'core.hooksPath', 'ok', `"${current}" kept; its commit-msg already chains to ${hook}`);
    else add('git', 'core.hooksPath', 'manual', `already set to "${current}" (not changed). Chain the brain hook: add this line to ${userDir}/commit-msg (create it, executable, starting with #!/bin/sh, if it does not exist): ${chain}`);
    return;
  }
  const defDir = gitTry(root, ['rev-parse', '--git-path', 'hooks']) ?? '.git/hooks';
  const defAbs = resolve(root, defDir);
  const active = existsSync(defAbs) ? readdirSync(defAbs).filter((f) => !f.endsWith('.sample')) : [];
  if (active.length > 0) {
    if (chained(defDir)) add('git', 'core.hooksPath', 'ok', `${toPosix(defDir)}/commit-msg already chains to ${hook}`);
    else add('git', 'core.hooksPath', 'manual', `${toPosix(defDir)} has active hooks (${active.join(', ')}) that core.hooksPath would disable (not changed). Chain the brain hook: add this line to ${toPosix(defDir)}/commit-msg (create it, executable, starting with #!/bin/sh, if it does not exist): ${chain}`);
    return;
  }
  if (!apply) {
    add('git', 'core.hooksPath', 'change', `would set to ${hooksRel}`);
    return;
  }
  gitTry(root, ['config', '--local', 'core.hooksPath', hooksRel]);
  // Read it back: a failed write (read-only config, lock file) must not be reported as installed.
  const written = gitTry(root, ['config', '--local', '--get', 'core.hooksPath']);
  if (written === hooksRel) add('git', 'core.hooksPath', 'changed', `set to ${hooksRel}`);
  else add('git', 'core.hooksPath', 'manual', `could not write core.hooksPath to the git config of this repo (it reads "${written ?? ''}"): run git config --local core.hooksPath ${hooksRel}`);
}

function installJson(root, file, events, { target, apply, add, done }) {
  const abs = join(root, file);
  const read = readJsonFile(abs);
  if (read.error) {
    add(target, file, 'manual', `not valid JSON (${read.error}); not touched. Fix it, then run the installer again`);
    return;
  }
  let doc = read.doc;
  const merged = events.map(([event, entry]) => {
    const r = mergeHook(doc, event, entry);
    doc = r.doc;
    return { event, ...r };
  });
  if (apply && merged.some((r) => r.changed)) writeText(abs, jsonText(doc));
  for (const { event, changed, how } of merged) {
    if (!changed) add(target, file, 'ok', `${event} hook present`);
    else add(target, file, done('changed', 'change'), `${done('', 'would: ')}${event} hook ${how}${read.exists ? ' (existing hooks kept)' : ' (new file)'}`);
  }
}

function main(argv) {
  if (argv[0] === 'version') {
    console.log(`project-setup ${VERSION}`);
    return EXIT.OK;
  }
  const { flags, positionals } = parseArgs(argv, { booleans: ['apply', 'json', 'help', 'recall'], strings: ['targets', 'root', 'config'] });
  if (flags.help) {
    console.log(USAGE);
    return EXIT.OK;
  }
  if (positionals.length) throw new UsageError(`unexpected argument: ${positionals[0]}`);
  let targets = null;
  if (flags.targets !== undefined) {
    targets = flags.targets.split(',').map((t) => t.trim()).filter(Boolean);
    const bad = targets.find((t) => !TARGETS.includes(t));
    if (bad) throw new UsageError(`unknown target "${bad}" (known: ${TARGETS.join(', ')})`);
  }
  if (flags.recall && targets && !targets.includes('claude')) throw new UsageError('--recall needs the claude target');
  const root = flags.root ? findRoot(process.cwd(), flags.root) : flags.config ? resolve(process.cwd()) : findRoot(process.cwd());
  const config = loadConfig(root, flags.config);
  const result = installHooks(root, config, { apply: !!flags.apply, targets, recall: !!flags.recall });
  if (flags.json) process.stdout.write(jsonText(result));
  else {
    const mark = { ok: '=', change: '~', changed: '+', manual: '!' };
    for (const a of result.actions) console.log(`${mark[a.status]} [${a.target}] ${a.item}: ${a.detail}`);
    const pending = result.actions.filter((a) => a.status === 'change').length;
    const manual = result.actions.filter((a) => a.status === 'manual').length;
    if (!flags.apply) console.log(pending ? `dry run: ${pending} change(s) pending, nothing written. Rerun with --apply.` : 'dry run: nothing to change.');
    if (manual) console.log(`${manual} item(s) need a manual step (marked "!").`);
  }
  return result.ok ? EXIT.OK : EXIT.FAIL;
}

if (isMain(import.meta.url)) await runCli(main, USAGE);
