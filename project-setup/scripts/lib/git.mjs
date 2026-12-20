// project-setup v0.1.0
import { execFileSync } from 'node:child_process';
import { normPath } from './fsutil.mjs';

function git(root, args) {
  return execFileSync('git', ['-c', 'core.quotepath=false', ...args], {
    cwd: root,
    encoding: 'utf8',
    stdio: ['ignore', 'pipe', 'pipe'],
    maxBuffer: 64 * 1024 * 1024,
  });
}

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

/** Files changed since `ref` (committed or not) plus untracked files; `/` paths relative to root. */
export function changedFiles(root, ref) {
  const files = new Set();
  for (const p of git(root, ['diff', '--name-only', '-z', ref]).split('\0')) {
    if (p) files.add(normPath(p));
  }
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

/** Concatenated commit messages of `ref..HEAD`. */
export function commitMessages(root, ref) {
  return git(root, ['log', '--format=%B', `${ref}..HEAD`]);
}

/** Is `waiver` present in a commit message of `ref..HEAD`? */
export function waiverUsed(root, ref, waiver) {
  if (!waiver) return false;
  return commitMessages(root, ref).includes(waiver);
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
