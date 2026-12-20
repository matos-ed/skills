// project-setup v0.1.0
import { isDeepStrictEqual } from 'node:util';
import { existsSync, readFileSync } from 'node:fs';
import { join } from 'node:path';
import { estimateTokens, isFile, matchesEntry, normalizeEol, pathExists, toPosix } from './fsutil.mjs';
import { changedFiles, isNullRef, refExists, waiverUsed } from './git.mjs';
import { buildGraphJson, buildIndexMd, findCycles } from './graph.mjs';
import { loadNodes, MAX_HISTORY_ENTRIES } from './node.mjs';

function escapeRe(s) {
  return s.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
}

/** Does `content` contain `symbol` (substring, or with word boundaries in "word" mode)? */
export function symbolFound(content, symbol, mode) {
  if (mode !== 'word') return content.includes(symbol);
  const first = /[\w$]/.test(symbol[0]) ? '(?<![\\w$])' : '';
  const last = /[\w$]/.test(symbol[symbol.length - 1]) ? '(?![\\w$])' : '';
  return new RegExp(`${first}${escapeRe(symbol)}${last}`).test(content);
}

/** Paths a node claims: code, tests and active rule anchors. */
export function nodeEntries(node) {
  const anchors = node.rules.filter((r) => !r.struck).flatMap((r) => r.anchors.map((a) => a.path));
  return [...node.frontmatter.code, ...node.frontmatter.tests, ...anchors].filter(Boolean);
}

/** Files under `domainPaths` that no node claims. */
export function domainOrphans(changed, nodes, config) {
  if (config.domainPaths.length === 0) return [];
  const claimed = nodes.flatMap(nodeEntries);
  const nodeFiles = new Set(nodes.map((n) => n.file));
  return [...changed]
    .filter((f) => config.domainPaths.some((d) => matchesEntry(f, d)))
    .filter((f) => !nodeFiles.has(f) && !claimed.some((e) => matchesEntry(f, e)))
    .sort();
}

/** Nodes (not themselves changed) whose claimed paths intersect `changed`: [{node, hits}]. */
export function staleNodes(changed, nodes) {
  const out = [];
  for (const node of nodes) {
    if (changed.has(node.file)) continue;
    const entries = nodeEntries(node);
    const hits = [...changed].filter((c) => entries.some((e) => matchesEntry(c, e))).sort();
    if (hits.length > 0) out.push({ node, hits });
  }
  return out;
}

/** Node ids whose claimed paths intersect `changed` (for `touched`; includes nodes also changed). */
export function touchedNodes(changed, nodes) {
  return nodes
    .filter((n) => {
      const entries = nodeEntries(n);
      return [...changed].some((c) => entries.some((e) => matchesEntry(c, e)));
    })
    .map((n) => n.frontmatter.id)
    .sort();
}

function checkNode(root, config, node, ids, add) {
  const { file, frontmatter: fm } = node;
  const S = config.sections;
  const err = (code, message) => add(file, code, message);

  if (fm.id !== node.name) err('ID_MISMATCH', `id "${fm.id}" differs from file name "${node.name}.md"`);
  for (const req of [S.rules, S.integrations, S.history]) {
    if (!node.sections.includes(req)) err('SECTION_MISSING', `section "## ${req}" is missing`);
  }
  for (const m of node.malformed) {
    err('RULE_MALFORMED', `line ${m.line}: rule id is not <PREFIX>-NNN (3 digits): ${m.text.slice(0, 60)}`);
  }
  for (const rule of node.rules) {
    if (!rule.id.startsWith(`${fm.prefix}-`)) {
      err('RULE_PREFIX', `line ${rule.line}: rule ${rule.id} does not use the node prefix (${fm.prefix})`);
    }
    if (!rule.struck && rule.anchors.length === 0) {
      err('RULE_NO_ANCHOR', `line ${rule.line}: rule ${rule.id} has no anchor; end the line with → \`path#symbol\` (same line)`);
    }
    for (const a of rule.anchors) {
      if (a.symbol === '') {
        err('ANCHOR_EMPTY_SYMBOL', `line ${rule.line}: anchor of ${rule.id} ends in "#" without a symbol: ${a.path}#`);
        continue;
      }
      if (!pathExists(root, a.path)) {
        err('ANCHOR_MISSING_PATH', `line ${rule.line}: anchor of ${rule.id} points to a missing path: ${a.path}`);
      } else if (a.symbol) {
        if (!isFile(root, a.path)) {
          err('ANCHOR_SYMBOL_ON_DIR', `line ${rule.line}: anchor of ${rule.id} uses #${a.symbol} on a folder: ${a.path}`);
        } else if (!symbolFound(readFileSync(join(root, a.path), 'utf8'), a.symbol, config.anchorMode)) {
          err('ANCHOR_SYMBOL_NOT_FOUND', `line ${rule.line}: symbol "${a.symbol}" (rule ${rule.id}) not found in ${a.path}`);
        }
      }
    }
  }
  for (const kind of ['depends_on', 'emits']) {
    const declared = fm[kind];
    const symbol = kind === 'depends_on' ? '→' : '⇢';
    const lines = node.integrations.filter((i) => i.type === kind);
    for (const t of declared) {
      if (t === fm.id) err('EDGE_SELF', `${kind} points to the node itself`);
      else if (!ids.has(t)) err('EDGE_UNKNOWN', `${kind} points to an unknown node: ${t}`);
      if (!lines.some((l) => l.target === t)) {
        err('EDGE_NO_INTEGRATION', `${kind} has "${t}" but "- ${symbol} ${t}" is missing in ## ${S.integrations}`);
      }
    }
    for (const l of lines) {
      if (!declared.includes(l.target)) {
        err('INTEGRATION_NO_EDGE', `line ${l.line}: "- ${symbol} ${l.target}" in ## ${S.integrations} is not in ${kind} in the frontmatter`);
      }
    }
  }
  for (const [key, code] of [['code', 'CODE_MISSING'], ['tests', 'TESTS_MISSING']]) {
    for (const p of fm[key]) if (!pathExists(root, p)) err(code, `${key}: path does not exist: ${p}`);
  }
  if (node.historyEntries > MAX_HISTORY_ENTRIES) {
    err('HISTORY_TOO_LONG', `## ${S.history} has ${node.historyEntries} entries (max ${MAX_HISTORY_ENTRIES}; the rest lives in git and the ledger)`);
  }
  const tokens = estimateTokens(node.text, config.budgets.charsPerToken);
  if (tokens > config.budgets.node) {
    err('NODE_OVER_BUDGET', `node is ~${tokens} estimated tokens (budget ${config.budgets.node})`);
  }
}

function sameGenerated(rel, actual, expected) {
  if (normalizeEol(actual) === normalizeEol(expected)) return true;
  if (rel.endsWith('.json')) {
    try {
      return isDeepStrictEqual(JSON.parse(actual), JSON.parse(expected));
    } catch {
      return false;
    }
  }
  return false;
}

/**
 * Runs every brain check. `since` enables coupling and domain-orphan checks; `phase` turns
 * unwaived orphans into errors. Returns {ok, errors, warnings, notices, nodeCount}; each issue is
 * {node, code, message} where `node` is the node file (or generated file) path.
 */
export function runCheck(root, config, { since, phase = false } = {}) {
  const errors = [];
  const warnings = [];
  const notices = [];
  const mk = (node, code, message) => ({ node: toPosix(node), code, message });
  const addErr = (node, code, message) => errors.push(mk(node, code, message));

  const { nodes, errors: parseErrors } = loadNodes(root, config);
  for (const e of parseErrors) addErr(e.file, e.code, e.message);
  const ids = new Set(nodes.map((n) => n.frontmatter.id));

  const prefixOwner = new Map();
  const ruleOwner = new Map();
  for (const node of nodes) {
    const { prefix, id } = node.frontmatter;
    const owner = prefixOwner.get(prefix);
    if (owner) addErr(node.file, 'PREFIX_DUPLICATE', `prefix ${prefix} already used by node ${owner}`);
    else prefixOwner.set(prefix, id);
    for (const rule of node.rules) {
      const where = ruleOwner.get(rule.id);
      if (where) addErr(node.file, 'RULE_DUPLICATE', `line ${rule.line}: rule ${rule.id} duplicated (already in ${where})`);
      else ruleOwner.set(rule.id, node.file);
    }
  }
  for (const node of nodes) checkNode(root, config, node, ids, addErr);
  for (const cycle of findCycles(nodes)) {
    warnings.push(mk(config.paths.nodes, 'CYCLE', `cycle in depends_on: ${cycle.join(' → ')}`));
  }

  const expected = [
    [config.indexFile, buildIndexMd(nodes, config)],
    [config.graphFile, buildGraphJson(nodes, config)],
  ];
  for (const [rel, content] of expected) {
    const abs = join(root, rel);
    if (!existsSync(abs)) addErr(rel, 'GENERATED_MISSING', 'generated file is missing; run `brain.mjs build`');
    else if (!sameGenerated(rel, readFileSync(abs, 'utf8'), content)) {
      addErr(rel, 'GENERATED_STALE', 'out of date relative to the nodes; run `brain.mjs build`');
    }
  }
  const indexTokens = estimateTokens(expected[0][1], config.budgets.charsPerToken);
  if (indexTokens > config.budgets.index) {
    addErr(config.indexFile, 'INDEX_OVER_BUDGET', `~${indexTokens} estimated tokens (budget ${config.budgets.index})`);
  }

  if (since !== undefined) checkSince(root, config, since, nodes, phase, { errors, warnings, notices, mk });

  return { ok: errors.length === 0, errors, warnings, notices, nodeCount: nodes.length };
}

function checkSince(root, config, since, nodes, phase, { errors, warnings, notices, mk }) {
  if (isNullRef(since)) {
    notices.push(`--since "${since || '(empty)'}" is empty or the all-zeros SHA: code <-> brain coupling check skipped.`);
    return;
  }
  if (!refExists(root, since)) {
    errors.push(mk(config.paths.brain, 'REF_INVALID', `--since "${since}" does not exist in git (typo, shallow clone or force-push?): the coupling check could not run. Use a valid commit or run without --since.`));
    return;
  }
  const changed = changedFiles(root, since);
  const stale = staleNodes(changed, nodes);
  const orphans = domainOrphans(changed, nodes, config);
  const waived = (stale.length > 0 || orphans.length > 0) && waiverUsed(root, since, config.waiver);

  if (stale.length > 0) {
    if (waived) {
      notices.push(`${stale.length} node(s) with changed code but no update, waived by "${config.waiver}" in a commit.`);
    } else {
      for (const { node, hits } of stale) {
        errors.push(mk(node.file, 'COUPLING_STALE', `mapped code changed since ${since} and the node did not: ${hits.slice(0, 5).join(', ')}${hits.length > 5 ? ` (+${hits.length - 5})` : ''}. Update rules/History, or write "${config.waiver}" in a commit message if the change does not affect a business rule.`));
      }
    }
  }
  if (orphans.length > 0) {
    const list = `${orphans.slice(0, 8).join(', ')}${orphans.length > 8 ? ` (+${orphans.length - 8})` : ''}`;
    const msg = `${orphans.length} changed file(s) in domain paths belong to no node: ${list}. Map them in a node's code/anchors, or write "${config.waiver}" in a commit message.`;
    if (phase && !waived) errors.push(mk(config.paths.nodes, 'DOMAIN_ORPHAN', msg));
    else if (waived) notices.push(`${orphans.length} domain orphan file(s) waived by "${config.waiver}" in a commit.`);
    else warnings.push(mk(config.paths.nodes, 'DOMAIN_ORPHAN', msg));
  }
}
