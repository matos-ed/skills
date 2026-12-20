// project-setup v0.1.0
import { existsSync, mkdirSync, readFileSync, statSync, writeFileSync } from 'node:fs';
import { dirname, join } from 'node:path';

export const VERSION = '0.1.0';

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

/** Estimated tokens: ceil(chars / charsPerToken). An estimate, not a tokenizer. */
export function estimateTokens(text, charsPerToken = 3.4) {
  if (!text || text.length === 0) return 0;
  return Math.ceil(text.length / charsPerToken);
}
