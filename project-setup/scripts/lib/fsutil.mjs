// project-setup v0.4.0
import { createHash } from 'node:crypto';
import { existsSync, mkdirSync, readFileSync, statSync, writeFileSync } from 'node:fs';
import { dirname, join } from 'node:path';

export const VERSION = '0.4.0';

/** Path with forward slashes (form used in nodes, git and reports). */
export function toPosix(p) {
  return String(p).replace(/\\/g, '/');
}

export function normalizeEol(text) {
  return text.replace(/\r\n/g, '\n');
}

/** Normalizes a repo-relative path: `/` separators, no leading `./`, no trailing `/`. */
export function normPath(p) {
  const orig = toPosix(p).trim();
  let s = orig;
  while (s.startsWith('./')) s = s.slice(2);
  const out = s.replace(/\/+$/, '');
  return out === '' && orig !== '' ? '.' : out; // '.' = repo root
}

/** Does `changed` equal `entry` or live inside it (folder entry)? */
export function matchesEntry(changed, entry) {
  const e = normPath(entry);
  const c = normPath(changed);
  if (e === '') return false;
  if (e === '.') return c !== '';
  return c === e || c.startsWith(`${e}/`);
}

export function pathExists(root, rel) {
  return existsSync(join(root, rel));
}

export function isFile(root, rel) {
  try {
    return statSync(join(root, rel)).isFile();
  } catch {
    return false;
  }
}

export function readText(path) {
  return readFileSync(path, 'utf8');
}

/** Writes `text`, creating parent directories. */
export function writeText(path, text) {
  mkdirSync(dirname(path), { recursive: true });
  writeFileSync(path, text);
}

export function sortKeys(value) {
  if (Array.isArray(value)) return value.map(sortKeys);
  if (value !== null && typeof value === 'object') {
    return Object.fromEntries(
      Object.keys(value)
        .sort()
        .map((k) => [k, sortKeys(value[k])]),
    );
  }
  return value;
}

/** Deterministic JSON text: keys sorted recursively, 2 spaces, trailing newline. */
export function stringifyJsonSorted(obj) {
  return `${JSON.stringify(sortKeys(obj), null, 2)}\n`;
}

/** Writes JSON with sorted keys (2 spaces, trailing newline), creating parent directories. */
export function writeJsonSorted(path, obj) {
  writeText(path, stringifyJsonSorted(obj));
}

/**
 * Characters per token of a brain, measured on real sessions (Portuguese nodes and INDEX, Claude 5
 * models, 2026-12: median 2.1). The earlier 3.4 showed files about 1.6 times smaller than they are.
 */
export const CHARS_PER_TOKEN = 2.1;

/** Estimated tokens: ceil(chars / charsPerToken). An estimate, not a tokenizer. */
export function estimateTokens(text, charsPerToken = CHARS_PER_TOKEN) {
  if (!text || text.length === 0) return 0;
  return Math.ceil(text.length / charsPerToken);
}

export function escapeRe(s) {
  return String(s).replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
}

/** sha256 of `text` with line endings normalized to LF (a CRLF checkout hashes the same). */
export function sha256(text) {
  return createHash('sha256').update(normalizeEol(String(text)), 'utf8').digest('hex');
}

// Glob -> RegExp over `/` paths. Supports `**` (any depth), `*` (inside one segment), `?` and
// `{a,b}`. A leading or inner `**/` also matches zero folders: `**/*.test.ts` matches `a.test.ts`.
export function globToRegExp(glob) {
  const g = normPath(glob);
  let re = '';
  for (let i = 0; i < g.length; i++) {
    const c = g[i];
    if (c === '*') {
      if (g[i + 1] === '*') {
        if (g[i + 2] === '/') {
          re += '(?:.*/)?';
          i += 2;
        } else {
          re += '.*';
          i += 1;
        }
      } else re += '[^/]*';
    } else if (c === '?') re += '[^/]';
    else if (c === '{' && g.indexOf('}', i) !== -1) {
      const end = g.indexOf('}', i);
      re += `(?:${g.slice(i + 1, end).split(',').map(escapeRe).join('|')})`;
      i = end;
    } else re += escapeRe(c);
  }
  return new RegExp(`^${re}$`);
}
