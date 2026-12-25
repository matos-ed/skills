// project-setup v0.4.1
// Claude Code PreToolUse hook (Edit|Write|MultiEdit|NotebookEdit); hooks/recall.sh finds node for it.
// A compaction drops from the context the rules read earlier, so the first edit of a mapped file
// after it brings the rules that cover the file back, as additionalContext. It never blocks and
// never decides a permission: any problem means no output and exit 0.
// Once per file and once per rule, for each compaction of each context (main or subagent).
import { createHash } from 'node:crypto';
import { closeSync, existsSync, fstatSync, lstatSync, mkdirSync, openSync, readdirSync, readFileSync, readSync, realpathSync, renameSync, statSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { basename, dirname, isAbsolute, join, relative, resolve, sep } from 'node:path';
import { findRoot, loadConfig } from './lib/config.mjs';
import { toPosix } from './lib/fsutil.mjs';

const MAX_CHARS = 3000;
const MAX_LINE = 700;
const CHUNK = 4 * 1024 * 1024;
const BOUNDARY = Buffer.from('"subtype":"compact_boundary"');

// Windows paths do not tell case apart.
const fold = process.platform === 'win32' ? (s) => s.toLowerCase() : (s) => s;

/** Path with the case and long names the disk has; the part that does not exist yet is kept. */
function canonical(path) {
  let head = resolve(path);
  const tail = [];
  for (;;) {
    try {
      return join(realpathSync.native(head), ...tail);
    } catch {
      const up = dirname(head);
      if (up === head) return resolve(path);
      tail.unshift(basename(head));
      head = up;
    }
  }
}

function within(parent, child) {
  const rel = relative(fold(parent), fold(child));
  return rel !== '..' && !rel.startsWith(`..${sep}`) && !isAbsolute(rel);
}

/** The git directory shared by a repo and its worktrees; null outside git. */
function gitCommonDir(from) {
  for (let dir = from; ; dir = dirname(dir)) {
    const dot = join(dir, '.git');
    if (existsSync(dot)) {
      if (statSync(dot).isDirectory()) return fold(canonical(dot));
      const gitDir = resolve(dir, readFileSync(dot, 'utf8').replace(/^gitdir:\s*/, '').trim());
      const common = join(gitDir, 'commondir');
      return fold(canonical(existsSync(common) ? resolve(gitDir, readFileSync(common, 'utf8').trim()) : gitDir));
    }
    if (dirname(dir) === dir) return null;
  }
}

/** Transcript of the context that is editing: the session's, or the subagent's own file. */
function contextTranscript({ transcript_path: main, session_id: session, agent_id: agent }) {
  if (!agent) return main;
  if (!/^[\w@.-]+$/.test(agent)) return null;
  const file = `agent-${agent}.jsonl`;
  if (basename(main) === file) return main;
  const bases = [...new Set([main.replace(/\.jsonl$/i, ''), join(dirname(main), String(session))])].map((d) => join(d, 'subagents'));
  const folders = (dir) => {
    try {
      return readdirSync(dir, { withFileTypes: true }).filter((e) => e.isDirectory()).map((e) => join(dir, e.name));
    } catch {
      return [];
    }
  };
  // subagents/<file>, or deeper for the agents of a workflow (subagents/workflows/<run>/<file>).
  for (const base of bases) {
    for (const dir of [base, ...folders(base), ...folders(base).flatMap(folders)]) {
      if (existsSync(join(dir, file))) return join(dir, file);
    }
  }
  return null;
}

function readAt(fd, start, length) {
  const buf = Buffer.allocUnsafe(Math.max(0, length));
  let got = 0;
  while (got < buf.length) {
    const n = readSync(fd, buf, got, buf.length - got, start + got);
    if (n === 0) break;
    got += n;
  }
  return buf.subarray(0, got);
}

/** Offset just after the last newline before `pos` (0 when there is none). */
function lineStart(fd, pos) {
  for (let end = pos; end > 0; ) {
    const start = Math.max(0, end - 65536);
    const nl = readAt(fd, start, end - start).lastIndexOf(10);
    if (nl >= 0) return start + nl + 1;
    end = start;
  }
  return 0;
}

/** Offset of the first newline at or after `pos` (`size` when there is none). */
function lineEnd(fd, pos, size) {
  for (let start = pos; start < size; start += 65536) {
    const nl = readAt(fd, start, Math.min(65536, size - start)).indexOf(10);
    if (nl >= 0) return start + nl;
  }
  return size;
}

function parseJson(text) {
  try {
    return JSON.parse(text);
  } catch {
    return null;
  }
}

/**
 * Last compaction line starting at or after `from`, searched from the end of the file: {start,end}.
 * The substring is only a candidate: the line has to be a top-level system/compact_boundary.
 */
function lastBoundary(fd, from, size) {
  for (let end = size; end > from; ) {
    const start = Math.max(from, end - CHUNK);
    const part = readAt(fd, start, Math.min(size, end + BOUNDARY.length - 1) - start);
    for (let i = part.lastIndexOf(BOUNDARY); i >= 0; i = i > 0 ? part.lastIndexOf(BOUNDARY, i - 1) : -1) {
      const a = lineStart(fd, start + i);
      const b = lineEnd(fd, start + i, size);
      const line = parseJson(readAt(fd, a, b - a).toString('utf8'));
      if (line?.type === 'system' && line.subtype === 'compact_boundary') return { start: a, end: b };
    }
    end = start;
  }
  return null;
}

function eachLine(fd, from, to, fn) {
  let rest = [];
  for (let pos = from; pos < to; ) {
    const part = readAt(fd, pos, Math.min(CHUNK, to - pos));
    if (part.length === 0) break;
    pos += part.length;
    let start = 0;
    for (let nl = part.indexOf(10); nl >= 0; nl = part.indexOf(10, start)) {
      const piece = part.subarray(start, nl);
      fn(rest.length ? Buffer.concat([...rest, piece]) : piece);
      rest = [];
      start = nl + 1;
    }
    if (start < part.length) rest.push(part.subarray(start));
  }
}

const READERS = /^\s*(cat|head|tail|sed|less|more|type|nl|bat|Get-Content|gc)\b/i;
const WHERE = /(brain\.mjs["']?\s+where|brain:where|bin[\\/]brain(\.cmd)?["']?\s+where)(?=\s|$)/;

const words = (text) => [...text.matchAll(/"([^"]*)"|'([^']*)'|(\S+)/g)].map((m) => m[1] ?? m[2] ?? m[3]);
// `sed -i`, `cat > node` and `cat >> node` write; `2>file` still prints the node.
function writes(segment) {
  const bare = segment.replace(/"[^"]*"|'[^']*'/g, '""');
  return /(^|[^0-9])>/.test(bare) || (/^\s*sed\b/.test(bare) && /\s(-[a-zA-Z]*i\S*|--in-place\S*)(\s|$)/.test(bare));
}

/** What a shell command showed of the brain: paths given to `where`, node files it printed. */
function shellCall(command, whereCommand) {
  const where = [];
  const read = [];
  const moved = /(^|[;&|\n(]\s*)(cd|pushd|Set-Location)\s/.test(command);
  for (const segment of String(command).split(/[;&|\n]+/)) {
    const known = WHERE.exec(segment);
    const at = known ? known.index + known[0].length : segment.includes(whereCommand) ? segment.indexOf(whereCommand) + whereCommand.length : -1;
    if (at >= 0) {
      for (const path of words(segment.slice(at))) if (!path.startsWith('-')) where.push({ path, moved });
    } else if (READERS.test(segment) && !writes(segment)) read.push(...words(segment).filter((w) => w.endsWith('.md')));
  }
  return { where, read };
}

/** Collects into state.calls the reads of the brain made by the lines from..to of a transcript. */
function collectCalls(fd, from, to, state, { main, whereCommand }) {
  // Cheap filter before parsing: the last word of the project's `where` command, or a node file.
  const word = whereCommand.trim().split(/\s+/).pop();
  eachLine(fd, from, to, (raw) => {
    const isUse = raw.includes('"tool_use"') && (raw.includes('where') || raw.includes(word) || raw.includes('.md'));
    const isError = state.calls.length > 0 && raw.includes('"is_error":true');
    if (!isUse && !isError) return;
    const line = parseJson(raw.toString('utf8'));
    if (!line || (main && line.isSidechain) || !Array.isArray(line.message?.content)) return;
    for (const c of line.message.content) {
      if (c?.type === 'tool_result' && c.is_error) state.calls = state.calls.filter((x) => x.id !== c.tool_use_id);
      if (c?.type !== 'tool_use') continue;
      let call = null;
      // A Read of a slice may have missed the rule: it does not count.
      if (c.name === 'Read' && typeof c.input?.file_path === 'string' && !c.input.limit && !c.input.offset) call = { where: [], read: [c.input.file_path] };
      else if (c.name === 'Bash' || c.name === 'PowerShell') call = shellCall(c.input?.command ?? '', whereCommand);
      if (call && (call.where.length || call.read.length)) state.calls.push({ id: c.id, ...call });
    }
  });
}

/**
 * Does a path from a tool call name this file? An absolute one must be the file itself. A relative
 * one matches the end of the path; a bare name only counts after a `cd`, or for a file at the root.
 */
function names(arg, root, absolute, moved = false) {
  let a = fold(toPosix(arg)).replace(/^(\.\/)+/, '');
  if (process.platform === 'win32') a = a.replace(/^\/([a-z])\//, '$1:/');
  const file = fold(toPosix(absolute));
  if (a === '') return false;
  if (isAbsolute(a)) return file === a || file === fold(toPosix(canonical(a)));
  return file === `${fold(toPosix(root))}/${a}` || ((moved || a.includes('/')) && file.endsWith(`/${a}`));
}

function stateFile(transcript) {
  const key = createHash('sha1').update(fold(resolve(transcript))).digest('hex').slice(0, 24);
  return join(tmpdir(), `project-setup-recall${process.getuid ? `-${process.getuid()}` : ''}`, `${key}.json`);
}

function saveState(file, state) {
  const dir = dirname(file);
  mkdirSync(dir, { recursive: true, mode: 0o700 });
  // A shared /tmp: never write through a folder somebody else made.
  const info = lstatSync(dir);
  if (info.isSymbolicLink() || (process.getuid && info.uid !== process.getuid())) throw new Error('state folder is not ours');
  const text = JSON.stringify(state);
  try {
    writeFileSync(`${file}.${process.pid}`, text);
    renameSync(`${file}.${process.pid}`, file);
  } catch {
    writeFileSync(file, text); // Windows: rename over a file another hook holds open
  }
}

const clip = (text) => (text.length > MAX_LINE ? `${text.slice(0, MAX_LINE)}...` : text);

/** Message with the pending rules, at most MAX_CHARS. Returns {text, shown: rule keys}. */
function render(rel, blocks, whereCommand) {
  const head = `Brain reminder (this context was compacted, so rules read earlier may be gone). Rules that cover ${rel}:`;
  const hint = `Tests of each rule: \`${whereCommand} "${rel}"\`. A node is a hint: if code and node disagree, the code wins.`;
  const rest = (n) => `${n} line(s) left out: run \`${whereCommand} "${rel}"\` and open the node files.`;
  const room = MAX_CHARS - hint.length - rest(9999).length - 3;
  const lines = [head];
  const shown = [];
  let size = head.length;
  let left = 0;
  const push = (line) => {
    if (size + 1 + line.length > room) {
      left += 1;
      return false;
    }
    lines.push(line);
    size += 1 + line.length;
    return true;
  };
  for (const b of blocks) {
    if (!push(`${b.node} (${b.file})`)) left += b.rules.length;
    else if (b.rules.length === 0) shown.push(b.key);
    else {
      for (const r of b.rules) if (push(clip(r.text))) shown.push(r.key);
    }
  }
  if (left > 0) lines.push(rest(left));
  lines.push(hint);
  return { text: lines.join('\n').slice(0, MAX_CHARS), shown };
}

/** The additionalContext for this tool call, or null. */
async function recall(input) {
  const target = input.tool_input?.file_path ?? input.tool_input?.notebook_path;
  if (typeof target !== 'string' || typeof input.transcript_path !== 'string') return null;
  const cwd = input.cwd || process.cwd();
  const file = canonical(resolve(cwd, target));
  const root = findRoot(dirname(file)); // throws outside a project with a brain
  let project = process.env.CLAUDE_PROJECT_DIR;
  if (!project) {
    try {
      project = findRoot(cwd);
    } catch {
      project = cwd;
    }
  }
  project = canonical(project);
  // Another repo's brain is not this session's; a worktree of the same repo is.
  if (!within(project, root)) {
    const common = gitCommonDir(project);
    if (!common || common !== gitCommonDir(root)) return null;
  }
  const config = loadConfig(root);
  const rel = toPosix(relative(root, file));
  if (within(join(root, config.paths.brain), file)) return null;

  const transcript = contextTranscript(input);
  if (!transcript) return null;
  const fd = openSync(transcript, 'r');
  try {
    const size = fstatSync(fd).size;
    const store = stateFile(transcript);
    let state = existsSync(store) ? parseJson(readFileSync(store, 'utf8')) : null;
    if (!state || !(state.scanned <= size)) state = { scanned: 0, boundary: null, readTo: 0, calls: [], seen: [] };

    // Only the bytes appended since the last run are searched.
    const found = lastBoundary(fd, state.scanned, size);
    if (found && found.start !== state.boundary) Object.assign(state, { boundary: found.start, readTo: found.end, calls: [], seen: [] });
    const complete = lineStart(fd, size);
    state.scanned = complete;
    if (state.boundary === null) {
      saveState(store, state);
      return null;
    }

    const fileKey = `${fold(root)}|file:${fold(rel)}`;
    const seen = new Set(state.seen);
    if (seen.has(fileKey)) return null;

    const [{ loadNodes }, { nodesForPath }] = await Promise.all([import('./lib/node.mjs'), import('./lib/where.mjs')]);
    const nodes = loadNodes(root, config).nodes.map((n) => ({
      ...n,
      frontmatter: { ...n.frontmatter, code: n.frontmatter.code.map(fold), tests: n.frontmatter.tests.map(fold) },
      rules: n.rules.map((r) => ({ ...r, anchors: r.anchors.map((a) => ({ ...a, path: fold(a.path) })) })),
    }));
    const hits = nodesForPath(nodes, fold(rel));
    if (hits.length === 0) {
      saveState(store, state);
      return null;
    }

    if (complete > state.readTo) {
      collectCalls(fd, state.readTo, complete, state, { main: !input.agent_id, whereCommand: config.commands.where });
      state.readTo = complete;
    }
    const asked = state.calls.some((c) => c.where.some((a) => names(a.path, root, file, a.moved)));
    const blocks = [];
    for (const hit of asked ? [] : hits) {
      const node = nodes.find((n) => n.file === hit.file);
      if (state.calls.some((c) => c.read.some((r) => names(r, root, join(root, node.file))))) continue;
      // The rules anchored at this file; a node that covers it only by folder brings all of its own.
      const anchored = new Set(hit.via.rules.map((r) => r.id));
      const active = node.rules.filter((r) => !r.struck && (anchored.size === 0 || anchored.has(r.id)));
      const key = `${fold(root)}|node:${hit.node}`;
      const rules = active.map((r) => ({ id: r.id, text: r.text, key: `${fold(root)}|${r.id}` })).filter((r) => !seen.has(r.key));
      if (rules.length > 0 || (active.length === 0 && !seen.has(key))) blocks.push({ node: hit.node, file: hit.file, key, rules });
    }
    if (blocks.length === 0) {
      saveState(store, state);
      return null;
    }
    // No search for the tests that cite each rule: it reads every test file, too slow for a hook.
    const { text, shown } = render(rel, blocks, config.commands.where);
    state.seen.push(fileKey, ...shown);
    saveState(store, state); // a mark that cannot be kept means silence, not a warning at every edit
    return text;
  } finally {
    closeSync(fd);
  }
}

async function main() {
  if (Number(process.versions.node.split('.')[0]) < 18) return;
  try {
    const chunks = [];
    for await (const c of process.stdin) chunks.push(c);
    const text = await recall(JSON.parse(Buffer.concat(chunks).toString('utf8').replace(/^\uFEFF/, '')));
    if (text) process.stdout.write(`${JSON.stringify({ hookSpecificOutput: { hookEventName: 'PreToolUse', additionalContext: text } })}\n`);
  } catch {
    /* silence: this hook must never get in the way of an edit */
  }
}

process.stdout.on('error', () => {});
await main();
process.exitCode = 0;
