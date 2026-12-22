// project-setup v0.3.0
import { parseYaml, YamlError } from './yaml.mjs';
import { normPath } from './fsutil.mjs';
import { worktreeSource } from './source.mjs';

export const MAX_HISTORY_ENTRIES = 5;
const FM_KEYS = ['id', 'title', 'module', 'prefix', 'depends_on', 'emits', 'code', 'tests', 'spec', 'verified'];
const LIST_KEYS = ['depends_on', 'emits', 'code', 'tests', 'spec'];

// `**ID**`, `~~ID~~`, and the mixed forms `**~~ID~~**` / `~~**ID**~~` (any `~~` = removed rule).
const RULE_RE = /^-\s+((?:\*\*|~~)+)([A-Z][A-Z0-9]*-\d{3})((?:\*\*|~~)+)/;
const INTEGRATION_RE = /^-\s+(→|⇢)\s*([a-z][a-z0-9-]*)/;
const ANCHOR_ITEM_RE = /`([^`]+)`/g;
const SHA_RE = /^[0-9a-f]{7,40}$/i;

const markers = (s) => (s.match(/\*\*|~~/g) ?? []).sort().join('');

/** Trailing `→ \`path\`` / `→ \`path#symbol\`` items (comma separated) after the last arrow. */
export function parseAnchors(line) {
  const idx = line.lastIndexOf('→');
  if (idx === -1) return [];
  const tail = line.slice(idx + 1).trim();
  if (!/^(`[^`]+`[\s,;·.]*)+$/.test(tail)) return []; // otherwise the arrow is prose
  const anchors = [];
  for (const m of tail.matchAll(ANCHOR_ITEM_RE)) {
    const raw = m[1].trim();
    const hash = raw.indexOf('#');
    anchors.push(hash === -1 ? { path: normPath(raw), symbol: null } : { path: normPath(raw.slice(0, hash)), symbol: raw.slice(hash + 1) });
  }
  return anchors;
}

function splitFrontmatter(text) {
  const lines = text.split('\n');
  if (lines[0]?.trim() !== '---') return null;
  const end = lines.findIndex((l, i) => i > 0 && l.trim() === '---');
  if (end === -1) return null;
  return { yaml: lines.slice(1, end).join('\n'), body: lines.slice(end + 1).join('\n'), bodyLine: end + 2 };
}

/** Validates parsed frontmatter against the config. Returns a list of problems (empty = valid). */
export function validateFrontmatter(data, config) {
  const problems = [];
  for (const k of Object.keys(data)) if (!FM_KEYS.includes(k)) problems.push(`${k}: unknown key`);
  for (const k of ['id', 'title', 'module', 'prefix']) {
    if (data[k] === undefined) problems.push(`${k}: required`);
    else if (Array.isArray(data[k])) problems.push(`${k}: expected a single value, got a list`);
  }
  for (const k of LIST_KEYS) {
    if (data[k] !== undefined && !Array.isArray(data[k])) problems.push(`${k}: expected a list (use [] for empty)`);
    else if (Array.isArray(data[k]) && data[k].some((x) => x.trim() === '')) problems.push(`${k}: empty item`);
  }
  if (typeof data.id === 'string' && !/^[a-z][a-z0-9-]*$/.test(data.id)) problems.push('id: use kebab-case (a-z, 0-9, -)');
  if (typeof data.title === 'string' && data.title.trim() === '') problems.push('title: must not be empty');
  if (typeof data.module === 'string' && !config.moduleKeys.includes(data.module)) {
    problems.push(`module: "${data.module}" is not one of ${config.moduleKeys.join(', ') || '(none configured)'}`);
  }
  if (typeof data.prefix === 'string' && !config.prefixRe.test(data.prefix)) {
    problems.push(`prefix: "${data.prefix}" does not match ${config.prefixPattern}`);
  }
  if (data.verified !== undefined && (typeof data.verified !== 'string' || !SHA_RE.test(data.verified.trim()))) {
    problems.push('verified: expected a commit sha (7-40 hex digits)');
  }
  return problems;
}

/** Parses one node file. Returns {ok:true,node} or {ok:false,error:{file,code,message}}. */
export function parseNode(file, name, rawText, config) {
  const text = rawText.replace(/\r\n/g, '\n');
  const fail = (code, message) => ({ ok: false, error: { file, code, message } });
  const parts = splitFrontmatter(text);
  if (!parts) return fail('PARSE', 'frontmatter missing (file must start with --- ... ---)');

  let data;
  try {
    data = parseYaml(parts.yaml, 2);
  } catch (err) {
    if (err instanceof YamlError) return fail('PARSE', `frontmatter is not valid YAML: ${err.message}`);
    throw err;
  }
  const problems = validateFrontmatter(data, config);
  if (problems.length > 0) return fail('SCHEMA', `invalid frontmatter: ${problems.join('; ')}`);

  const fm = { id: data.id, title: data.title.trim(), module: data.module, prefix: data.prefix };
  for (const k of LIST_KEYS) fm[k] = (data[k] ?? []).map((x) => x.trim());
  for (const k of ['code', 'tests']) fm[k] = fm[k].map(normPath);
  fm.verified = data.verified === undefined ? null : data.verified.trim().toLowerCase();

  const S = config.sections;
  const rules = [];
  const malformed = [];
  const integrations = [];
  const sections = [];
  const divergences = [];
  // Non-blank lines of the two sections whose change counts as a real update of the node.
  const blocks = { rules: [], history: [] };
  let historyEntries = 0;
  let current = null;
  let openItem = false; // inside a Divergences item
  let sawBlank = false;
  parts.body.split('\n').forEach((line, i) => {
    const lineNo = parts.bodyLine + i;
    const heading = /^##\s+(.+?)\s*$/.exec(line);
    if (heading) {
      current = heading[1];
      openItem = false;
      sections.push(current);
      return;
    }
    if (current === S.rules) {
      if (line.trim() !== '') blocks.rules.push(line.trim());
      const m = RULE_RE.exec(line);
      if (!m && /^-\s+(\*\*|~~)/.test(line)) malformed.push({ line: lineNo, text: line.trim() });
      if (m && markers(m[1]) !== markers(m[3])) malformed.push({ line: lineNo, text: line.trim() });
      else if (m) {
        rules.push({
          id: m[2],
          struck: m[1].includes('~~'),
          anchors: parseAnchors(line),
          line: lineNo,
          text: line.trim(),
        });
      }
    } else if (current === S.integrations) {
      const m = INTEGRATION_RE.exec(line);
      if (m) integrations.push({ type: m[1] === '→' ? 'depends_on' : 'emits', target: m[2], line: lineNo });
    } else if (current === S.history) {
      if (line.trim() !== '') blocks.history.push(line.trim());
      if (/^-\s+\S/.test(line)) historyEntries += 1;
    } else if (current === S.divergences) {
      // An item is a top-level `- ` line plus its continuation: indented lines (wrapped text,
      // nested bullets, further paragraphs) and unindented lines that follow with no blank line.
      if (/^-\s+\S/.test(line)) {
        divergences.push({ line: lineNo, text: line.trim(), more: [] });
        openItem = true;
        sawBlank = false;
      } else if (line.trim() === '') sawBlank = true;
      else if (openItem && (/^\s/.test(line) || !sawBlank)) {
        divergences[divergences.length - 1].more.push(line.replace(/\s+$/, ''));
        sawBlank = false;
      } else openItem = false;
    }
  });

  return {
    ok: true,
    node: { file, name, frontmatter: fm, rules, malformed, integrations, divergences, blocks, historyEntries, sections, text },
  };
}

/**
 * Did Rules or History really change between `baseText` (the node at the base commit, or null
 * when it did not exist) and `node`? Frontmatter, typos elsewhere and whitespace do not count.
 */
export function reallyUpdated(node, baseText, config) {
  if (baseText === null || baseText === undefined) return true;
  const base = parseNode(node.file, node.name, baseText, config);
  if (!base.ok) return true;
  const same = (a, b) => a.length === b.length && a.every((x, i) => x === b[i]);
  return !same(node.blocks.rules, base.node.blocks.rules) || !same(node.blocks.history, base.node.blocks.history);
}

/** Parses every `*.md` directly inside the nodes dir of `source` (default: worktree), by name. */
export function loadNodes(root, config, source = worktreeSource(root)) {
  const nodes = [];
  const errors = [];
  for (const f of source.list(config.paths.nodes).filter((x) => x.endsWith('.md')).sort()) {
    const rel = `${config.paths.nodes}/${f}`;
    const text = source.read(rel);
    if (text === null) continue;
    const r = parseNode(rel, f.slice(0, -3), text, config);
    if (r.ok) nodes.push(r.node);
    else errors.push(r.error);
  }
  return { nodes, errors };
}
