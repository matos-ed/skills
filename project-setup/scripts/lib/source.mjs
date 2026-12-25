// project-setup v0.4.1
// Where the brain files are read from: the worktree (default), the git index (`check --staged`:
// what the commit about to be made records) or a commit (the base of a comparison).
import { existsSync, readdirSync, readFileSync, statSync } from 'node:fs';
import { join } from 'node:path';
import { listIndex, listTree, readBlobs } from './git.mjs';

/** A source is {kind, list(dir) -> file names directly inside dir, read(rel) -> text | null}. */
export function worktreeSource(root) {
  return {
    kind: 'worktree',
    list: (dir) => {
      const abs = join(root, dir);
      if (!existsSync(abs)) return [];
      return readdirSync(abs).filter((f) => {
        try {
          return statSync(join(abs, f)).isFile();
        } catch {
          return false;
        }
      });
    },
    read: (rel) => {
      const abs = join(root, rel);
      try {
        return statSync(abs).isFile() ? readFileSync(abs, 'utf8') : null;
      } catch {
        return null;
      }
    },
  };
}

function gitSource(root, kind, paths, spec) {
  const blobs = readBlobs(root, paths.map(spec));
  const text = new Map(paths.map((p) => [p, blobs.get(spec(p)) ?? null]));
  return {
    kind,
    list: (dir) => {
      const pre = `${dir}/`;
      return paths.filter((p) => p.startsWith(pre) && !p.slice(pre.length).includes('/')).map((p) => p.slice(pre.length));
    },
    read: (rel) => {
      if (text.has(rel)) return text.get(rel);
      const one = readBlobs(root, [spec(rel)]).get(spec(rel)) ?? null;
      text.set(rel, one);
      return one;
    },
  };
}

/** Files under `dir` as staged in the index (honours GIT_INDEX_FILE, so it works inside hooks). */
export function indexSource(root, dir) {
  return gitSource(root, 'index', listIndex(root, dir), (p) => `:${p}`);
}

/** Files under `dir` as recorded in commit `rev`. */
export function revSource(root, rev, dir) {
  return gitSource(root, 'rev', listTree(root, rev, dir), (p) => `${rev}:${p}`);
}
