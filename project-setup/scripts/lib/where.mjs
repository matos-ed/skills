// project-setup v0.2.0
// File -> nodes (`where`) and rule <-> test coverage (`[PFX-NNN]` cited in test files).
import { readdirSync, readFileSync } from 'node:fs';
import { join } from 'node:path';
import { globToRegExp, matchesEntry, normPath } from './fsutil.mjs';

const SKIP_DIRS = new Set(['.git', '.gate', 'node_modules', 'dist', '.next', '.turbo', 'coverage', '.venv', 'venv', '__pycache__', '.tox']);
const CITE_RE = /\[([A-Z][A-Z0-9]*-\d{3})\]/g;

/** Repo files matching `tests.patterns` (globs), skipping dependency/build folders and `tests.ignore`. */
export function listTestFiles(root, config) {
  const patterns = config.tests.patterns.map(globToRegExp);
  if (patterns.length === 0) return [];
  const ignore = config.tests.ignore;
  const out = [];
  const walk = (dir) => {
    let entries;
    try {
      entries = readdirSync(join(root, dir), { withFileTypes: true });
    } catch {
      return;
    }
    for (const e of entries) {
      const rel = dir ? `${dir}/${e.name}` : e.name;
      if (ignore.some((i) => matchesEntry(rel, i))) continue;
      if (e.isDirectory()) {
        if (!SKIP_DIRS.has(e.name)) walk(rel);
      } else if (patterns.some((p) => p.test(rel))) out.push(rel);
    }
  };
  walk('');
  return out.sort();
}

/** Map rule id -> sorted test files citing it as `[PFX-NNN]`. */
export function ruleCitations(root, config) {
  const cited = new Map();
  for (const file of listTestFiles(root, config)) {
    let text;
    try {
      text = readFileSync(join(root, file), 'utf8');
    } catch {
      continue;
    }
    for (const m of text.matchAll(CITE_RE)) {
      if (!cited.has(m[1])) cited.set(m[1], new Set());
      cited.get(m[1]).add(file);
    }
  }
  return new Map([...cited].map(([id, files]) => [id, [...files].sort()]));
}

/** Active rules cited (or not) in tests: {total, tested[], untested[]}; null when no patterns. */
export function ruleCoverage(root, config, nodes, citations = ruleCitations(root, config)) {
  if (config.tests.patterns.length === 0) return null;
  const active = nodes.flatMap((n) => n.rules.filter((r) => !r.struck).map((r) => r.id));
  return {
    total: active.length,
    tested: active.filter((id) => citations.has(id)).sort(),
    untested: active.filter((id) => !citations.has(id)).sort(),
  };
}

/**
 * Nodes that cover `path` (a file, or a folder entry containing it), most specific first:
 * [{node, file, title, via:{code, tests, rules:[{id, tests:[files]}]}}].
 */
export function nodesForPath(nodes, path, citations = new Map()) {
  const target = normPath(path);
  const hits = [];
  for (const node of nodes) {
    const code = node.frontmatter.code.some((e) => matchesEntry(target, e));
    const tests = node.frontmatter.tests.some((e) => matchesEntry(target, e));
    const rules = node.rules
      .filter((r) => !r.struck && r.anchors.some((a) => matchesEntry(target, a.path)))
      .map((r) => ({ id: r.id, tests: citations.get(r.id) ?? [] }));
    if (code || tests || rules.length > 0) {
      hits.push({ node: node.frontmatter.id, file: node.file, title: node.frontmatter.title, via: { code, tests, rules } });
    }
  }
  return hits.sort((a, b) => b.via.rules.length - a.via.rules.length || a.node.localeCompare(b.node));
}
