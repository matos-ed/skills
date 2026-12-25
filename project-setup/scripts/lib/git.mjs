// project-setup v0.4.1
import { execFileSync } from 'node:child_process';
import { mkdtempSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { delimiter, join, resolve } from 'node:path';
import { normPath } from './fsutil.mjs';

function run(root, args, input, env) {
  return execFileSync('git', ['--literal-pathspecs', '-c', 'core.quotepath=false', ...args], {
    cwd: root,
    input,
    env,
    stdio: [input === undefined ? 'ignore' : 'pipe', 'pipe', 'pipe'],
    maxBuffer: 256 * 1024 * 1024,
  });
}

function git(root, args) {
  return run(root, args).toString('utf8');
}

const nulList = (out) => out.split('\0').filter(Boolean).map(normPath);

/** Empty ref or the all-zeros SHA GitHub sends for a new branch. */
export function isNullRef(ref) {
  return !ref || /^0+$/.test(ref);
}

/** False for a missing ref or a null ref. */
export function refExists(root, ref) {
  if (isNullRef(ref)) return false;
  try {
    git(root, ['rev-parse', '--verify', '--quiet', `${ref}^{commit}`]);
    return true;
  } catch {
    return false;
  }
}

/** Uncommitted paths: staged or unstaged changes to tracked files, plus untracked files. */
export function dirtyFiles(root) {
  const files = new Set();
  const parts = git(root, ['status', '--porcelain', '-z', '-uall']).split('\0');
  for (let i = 0; i < parts.length; i++) {
    const e = parts[i];
    if (e.length < 4) continue;
    files.add(normPath(e.slice(3)));
    // renames/copies carry the original path as the next NUL-separated entry
    if (/[RC]/.test(e.slice(0, 2)) && parts[i + 1]) files.add(normPath(parts[++i]));
  }
  return files;
}

/**
 * Files changed since `ref` (committed or not) plus untracked files; `/` paths relative to root.
 * `--no-renames`: a moved file counts at both ends (the old path is what a node maps).
 */
export function changedFiles(root, ref) {
  const files = new Set(nulList(git(root, ['diff', '--name-only', '--no-renames', '-z', ref])));
  for (const f of dirtyFiles(root)) files.add(f);
  return files;
}

/** Files the commit about to be made records, compared with `base` (index vs base). */
export function stagedFiles(root, base) {
  return new Set(nulList(git(root, ['diff', '--cached', '--name-only', '--no-renames', '-z', base])));
}

/** Paths under `paths` whose worktree differs from the index, plus untracked ones. */
export function unstagedFiles(root, paths) {
  return new Set([
    ...nulList(git(root, ['diff', '--name-only', '-z', '--', ...paths])),
    ...nulList(git(root, ['ls-files', '--others', '--exclude-standard', '-z', '--', ...paths])),
  ]);
}

/** Index entries under `dir`. */
export function listIndex(root, dir) {
  return nulList(git(root, ['ls-files', '-z', '--', dir]));
}

/** Files under `dir` in the tree of `rev`. */
export function listTree(root, rev, dir) {
  return nulList(git(root, ['ls-tree', '-r', '-z', '--name-only', rev, '--', dir]));
}

/**
 * Blob contents for object specs (`:path` = index, `<rev>:path` = commit) in one
 * `git cat-file --batch`. Missing specs are left out of the returned Map.
 */
export function readBlobs(root, specs) {
  const out = new Map();
  if (specs.length === 0) return out;
  const buf = run(root, ['cat-file', '--batch'], `${specs.join('\n')}\n`);
  let pos = 0;
  for (const spec of specs) {
    const nl = buf.indexOf(0x0a, pos);
    if (nl === -1) break;
    const header = buf.subarray(pos, nl).toString('utf8');
    pos = nl + 1;
    const m = /^\S+ (\S+) (\d+)$/.exec(header);
    if (!m) continue; // "<spec> missing"
    const size = Number(m[2]);
    if (m[1] === 'blob') out.set(spec, buf.subarray(pos, pos + size).toString('utf8'));
    pos += size + 1;
  }
  return out;
}

/**
 * Re-merges the two parents of a merge commit in memory (`git merge-tree --write-tree`, git >= 2.38)
 * and returns the paths where the recorded merge is not that automatic result: the files whose blob
 * differs from the re-merge, plus the files that conflicted (a resolution is the merge's own work).
 * Returns null when it cannot tell: older git, unrelated histories, any other failure.
 * The objects of the re-merge go to a throwaway object directory (`scratch.dir`), with the repo's
 * own objects as an alternate, so the check writes nothing into the repository.
 */
function mergeOwnFiles(root, sha, parents, scratch) {
  try {
    if (!scratch.env) {
      const objects = resolve(root, git(root, ['rev-parse', '--git-path', 'objects']).trim());
      scratch.dir = mkdtempSync(join(tmpdir(), 'brain-remerge-'));
      const alternates = [objects, process.env.GIT_ALTERNATE_OBJECT_DIRECTORIES].filter(Boolean).join(delimiter);
      scratch.env = { ...process.env, GIT_OBJECT_DIRECTORY: scratch.dir, GIT_ALTERNATE_OBJECT_DIRECTORIES: alternates };
    }
    let out;
    try {
      out = run(root, ['merge-tree', '--write-tree', '--name-only', '--no-messages', '-z', ...parents], undefined, scratch.env).toString('utf8');
    } catch (err) {
      if (err.status !== 1 || !err.stdout) return null; // 1 = conflicts (the tree is still written); else unsupported or failed
      out = err.stdout.toString('utf8');
    }
    const [tree, ...conflicted] = out.split('\0').filter(Boolean);
    if (!/^[0-9a-f]{40,64}$/.test(tree)) return null;
    const differs = run(root, ['diff-tree', '-r', '--no-renames', '--name-only', '-z', tree, sha], undefined, scratch.env).toString('utf8');
    return new Set([...nulList(differs), ...conflicted.map(normPath)]);
  } catch {
    return null;
  }
}

/**
 * Commits of `ref..HEAD`, oldest first: [{sha, message, files:Set}]. What came from the side commits
 * of a merge is in the range on its own; the merge commit lists only the files it changed itself:
 *   1. the combined diff (`--cc`): files that differ from every parent. That still includes files
 *      git merged automatically from edits on both sides, which are nobody's new change, so
 *   2. for a two-parent merge, out of those only the files where the recorded result is not the
 *      automatic re-merge of the parents (edits made in the merge, conflict resolutions).
 * When step 2 is not available (git < 2.38, octopus merge, re-merge failed) step 1 stands: stricter,
 * never looser.
 */
export function commitsSince(root, ref) {
  const out = git(root, ['log', '--reverse', '--cc', '--no-renames', '--name-only', '-z', '--format=%x01%H%x02%P%x02%B%x03', `${ref}..HEAD`]);
  const commits = [];
  const scratch = {};
  try {
    for (const rec of out.split('\x01')) {
      const a = rec.indexOf('\x02');
      const p = rec.indexOf('\x02', a + 1);
      const b = rec.indexOf('\x03');
      if (a === -1 || p === -1 || b === -1) continue;
      const sha = rec.slice(0, a);
      const parents = rec.slice(a + 1, p).split(' ').filter(Boolean);
      let files = rec.slice(b + 1).split('\0').map((f) => f.replace(/^\n+/, '')).filter(Boolean).map(normPath);
      if (parents.length === 2 && files.length > 0) {
        const own = mergeOwnFiles(root, sha, parents, scratch);
        if (own) files = files.filter((f) => own.has(f));
      }
      commits.push({ sha, message: rec.slice(p + 1, b), files: new Set(files) });
    }
  } finally {
    if (scratch.dir) rmSync(scratch.dir, { recursive: true, force: true });
  }
  return commits;
}

/** Last commit that touched `file`, or null when it was never committed. */
export function lastCommitOf(root, file) {
  try {
    return git(root, ['log', '-1', '--format=%H', '--', file]).trim() || null;
  } catch {
    return null;
  }
}

/** Files under `paths` that differ between commit `sha` and the worktree. */
export function changedSince(root, sha, paths) {
  if (paths.length === 0) return [];
  return nulList(git(root, ['diff', '--name-only', '--no-renames', '-z', sha, '--', ...paths]));
}

export function shortHead(root) {
  try {
    return git(root, ['rev-parse', '--short', 'HEAD']).trim();
  } catch {
    return 'unknown';
  }
}

export function headSha(root) {
  try {
    return git(root, ['rev-parse', 'HEAD']).trim();
  } catch {
    return 'unknown';
  }
}
