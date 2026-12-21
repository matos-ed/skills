// project-setup v0.2.0
import { isDeepStrictEqual } from 'node:util';
import { readFileSync } from 'node:fs';
import { join } from 'node:path';
import { escapeRe, estimateTokens, isFile, matchesEntry, normalizeEol, pathExists, toPosix } from './fsutil.mjs';
import { changedFiles, dirtyFiles, isNullRef, refExists, stagedFiles, unstagedFiles } from './git.mjs';
import { buildGraphJson, buildGraphMd, buildIndexMd, findCycles } from './graph.mjs';
import { checkCopy } from './manifest.mjs';
import { loadNodes, MAX_HISTORY_ENTRIES, reallyUpdated } from './node.mjs';
import { indexSource, revSource, worktreeSource } from './source.mjs';
import { nodeEntries } from './stale.mjs';
import { covers, fileWaived, hasWaiver, parseWaivers, waiversSince } from './waiver.mjs';
import { ruleCoverage } from './where.mjs';

export { nodeEntries };

const ID_CHAR = '[\\w$]';

function hasIdentifier(source, name) {
  return new RegExp(`(?<!${ID_CHAR})${escapeRe(name)}(?!${ID_CHAR})`).test(source);
}

/**
 * Is `symbol` declared or defined in `source` (anchorMode "declared")? Always as a whole
 * identifier: after a declaration keyword (function, class, interface, type, enum, namespace,
 * const, let, var, def, fn, func, struct, trait), as `X(`, `X:`, `X =`, `X?:`, `X<T>(` not
 * preceded by a dot, inside `export { ... }`, or as SQL `CONSTRAINT X`. Dotted `A.b` passes when
 * every part appears as a whole identifier.
 */
export function symbolDeclared(source, symbol) {
  const [head, ...rest] = symbol.split('.');
  if (!head || rest.some((p) => p === '')) return false;
  if (rest.length > 0) return [head, ...rest].every((p) => hasIdentifier(source, p));
  const e = escapeRe(head);
  const end = `(?!${ID_CHAR})`;
  const patterns = [
    `(?<!${ID_CHAR})(?:function\\s*\\*?|class|interface|type|enum|namespace|const|let|var|def|fn|func|struct|trait)\\s+${e}${end}`,
    `(?<![\\w$.])${e}\\s*\\??\\s*(?:<[^>\\n]*>)?\\s*(?:\\(|:|=(?![=>]))`,
  ];
  if (patterns.some((p) => new RegExp(p).test(source))) return true;
  if (new RegExp(`(?<!${ID_CHAR})constraint\\s+"?${e}"?${end}`, 'i').test(source)) return true;
  for (const m of source.matchAll(/export\s+(?:type\s+)?\{([^}]*)\}/g)) {
    if (m[1] && hasIdentifier(m[1], head)) return true;
  }
  return false;
}

/** Does `content` hold `symbol` under `mode` ("substring", "word" or "declared")? */
export function symbolFound(content, symbol, mode) {
  if (mode === 'declared') return symbolDeclared(content, symbol);
  if (mode !== 'word') return content.includes(symbol);
  const first = /[\w$]/.test(symbol[0]) ? '(?<![\\w$])' : '';
  const last = /[\w$]/.test(symbol[symbol.length - 1]) ? '(?![\\w$])' : '';
  return new RegExp(`${first}${escapeRe(symbol)}${last}`).test(content);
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

/**
 * Nodes whose claimed paths intersect `changed` and that were not really updated:
 * [{node, hits, touched}] (`touched`: the node file changed, but neither Rules nor History did).
 * `updated(node)` decides; by default any change to the node file counts.
 */
export function staleNodes(changed, nodes, updated = (n) => changed.has(n.file)) {
  const out = [];
  for (const node of nodes) {
    if (updated(node)) continue;
    const entries = nodeEntries(node);
    const hits = [...changed].filter((c) => entries.some((e) => matchesEntry(c, e))).sort();
    if (hits.length > 0) out.push({ node, hits, touched: changed.has(node.file) });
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
          const how = config.anchorMode === 'declared' ? 'not declared (function, const, class, method, key...)' : 'not found';
          err('ANCHOR_SYMBOL_NOT_FOUND', `line ${rule.line}: symbol "${a.symbol}" (rule ${rule.id}) ${how} in ${a.path}`);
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

/** Generated files of the current config: [[repo-relative path, expected content]]. */
export function expectedGenerated(nodes, config) {
  const out = [
    [config.indexFile, buildIndexMd(nodes, config)],
    [config.graphFile, buildGraphJson(nodes, config)],
  ];
  if (config.index.mermaid === 'overview') out.push([config.graphMdFile, buildGraphMd(nodes, config)]);
  return out;
}

const more = (list, max) => `${list.slice(0, max).join(', ')}${list.length > max ? ` (+${list.length - max})` : ''}`;

/**
 * Runs every brain check. Returns {ok, errors, warnings, notices, nodeCount, ruleCoverage?}; each
 * issue is {node, code, message} where `node` is the node file (or generated file) path.
 *  - `since`: coupling and domain orphans over a commit range (`phase` turns unwaived orphans
 *    into errors);
 *  - `staged: {message, amend}`: validates what the commit about to be made records (the index),
 *    with coupling against HEAD (HEAD~1 when amending) and the waiver read from the message;
 *  - `coverage: false` skips the rule <-> test scan.
 */
export function runCheck(root, config, { since, phase = false, staged, coverage = true } = {}) {
  const errors = [];
  const warnings = [];
  const notices = [];
  const mk = (node, code, message) => ({ node: toPosix(node), code, message });
  const addErr = (node, code, message) => errors.push(mk(node, code, message));
  const ctx = { errors, warnings, notices, mk };

  const source = staged ? indexSource(root, config.paths.brain) : worktreeSource(root);
  const { nodes, errors: parseErrors } = loadNodes(root, config, source);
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
  for (const node of nodes) {
    if (node.divergences.length > config.budgets.divergences) {
      warnings.push(mk(node.file, 'DIVERGENCES_OVER_BUDGET', `## ${config.sections.divergences} has ${node.divergences.length} items (budget ${config.budgets.divergences}): move roadmap and pending work to the ledger, and resolve or prune the rest`));
    }
  }

  // Generated files must match a build made now, from the same source the nodes came from.
  const unstaged = staged ? [...unstagedFiles(root, [config.paths.brain])].sort() : [];
  const stageHint = unstaged.length > 0 ? ` (the worktree differs from what the commit records in ${more(unstaged, 3)}: stage the brain files: git add ${config.paths.brain})` : '';
  const expected = expectedGenerated(nodes, config);
  for (const [rel, content] of expected) {
    const current = source.read(rel);
    if (current === null) addErr(rel, 'GENERATED_MISSING', `generated file is missing; run \`${config.commands.build}\`${stageHint}`);
    else if (!sameGenerated(rel, current, content)) {
      addErr(rel, 'GENERATED_STALE', `out of date relative to the nodes; run \`${config.commands.build}\`${stageHint}`);
    }
  }
  if (unstaged.length > 0) notices.push(`--staged validated the brain the commit records; left out of it: ${more(unstaged, 8)}.`);
  const indexTokens = estimateTokens(expected[0][1], config.budgets.charsPerToken);
  if (indexTokens > config.budgets.index) {
    addErr(config.indexFile, 'INDEX_OVER_BUDGET', `~${indexTokens} estimated tokens (budget ${config.budgets.index})`);
  }

  if (staged) checkStaged(root, config, staged, nodes, ctx);
  else if (since !== undefined) checkSince(root, config, since, nodes, phase, ctx);

  const result = { ok: true, errors, warnings, notices, nodeCount: nodes.length };
  if (!staged) {
    for (const dir of config.skillCopies) {
      for (const p of checkCopy(root, dir)) warnings.push(mk(dir, p.code, p.message));
    }
    const cov = coverage ? ruleCoverage(root, config, nodes) : null;
    if (cov) {
      result.ruleCoverage = cov;
      notices.push(`${cov.tested.length} of ${cov.total} active rules are cited in tests (name the test with the id, e.g. "[${nodes[0]?.frontmatter.prefix ?? 'ABC'}-001] ..."; list: check --json).`);
    }
  }
  result.ok = errors.length === 0;
  return result;
}

function staleMessage(config, { node, hits, touched }, when, how) {
  const id = node.frontmatter.id;
  const S = config.sections;
  return `mapped code changed ${when} and the node's ${S.rules}/${S.history} did not${touched ? ' (the node file changed, but not those sections)' : ''}: ${more(hits, 5)}. Update the rule or add a ${S.history} line, or ${how} the trailer "${config.waiver} (${id})" on its own line if no business rule changed.`;
}

function unknownWaiverIds(waiver, nodes) {
  const ids = new Set(nodes.map((n) => n.frontmatter.id));
  return [...waiver.nodes].filter((id) => !ids.has(id)).sort();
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
  const base = revSource(root, since, config.paths.nodes);
  const stale = staleNodes(changed, nodes, (n) => changed.has(n.file) && reallyUpdated(n, base.read(n.file), config));
  const orphans = domainOrphans(changed, nodes, config);
  if (stale.length === 0 && orphans.length === 0) return;

  const commits = waiversSince(root, since, config.waiver);
  const dirty = dirtyFiles(root);
  for (const c of commits) {
    for (const id of unknownWaiverIds(c.waiver, nodes)) {
      warnings.push(mk(config.paths.brain, 'WAIVER_UNKNOWN_NODE', `commit ${c.sha.slice(0, 7)} waives an unknown node: "${id}" (the trailer covers nothing)`));
    }
  }
  const waivedNodes = [];
  for (const s of stale) {
    const id = s.node.frontmatter.id;
    const left = s.hits.filter((f) => !fileWaived(f, id, commits, dirty));
    if (left.length === 0) {
      waivedNodes.push(id);
      continue;
    }
    const uncommitted = left.filter((f) => dirty.has(f));
    const note = uncommitted.length > 0 ? ` Uncommitted changes are never waived (${more(uncommitted, 3)}).` : '';
    errors.push(mk(s.node.file, 'COUPLING_STALE', `${staleMessage(config, { ...s, hits: left }, `since ${since}`, 'give the commit that changes these files')}${note}`));
  }
  if (waivedNodes.length > 0) {
    notices.push(`${waivedNodes.length} node(s) with changed code and no update, waived by "${config.waiver}" in the commits that changed the files: ${waivedNodes.join(', ')}.`);
  }
  if (orphans.length > 0) {
    const left = orphans.filter((f) => !fileWaived(f, null, commits, dirty));
    if (left.length < orphans.length) notices.push(`${orphans.length - left.length} domain orphan file(s) waived by "${config.waiver}" in their commits.`);
    if (left.length > 0) {
      const msg = `${left.length} changed file(s) in domain paths belong to no node: ${more(left, 8)}. Map them in a node's code/anchors, or give the commit that adds them the trailer "${config.waiver}" on its own line.`;
      (phase ? errors : warnings).push(mk(config.paths.nodes, 'DOMAIN_ORPHAN', msg));
    }
  }
}

function checkStaged(root, config, staged, nodes, { errors, warnings, notices, mk }) {
  const base = staged.amend ? 'HEAD~1' : 'HEAD';
  if (!refExists(root, base)) {
    notices.push(`${base} does not exist (first commit): coupling check of this commit skipped.`);
    return;
  }
  const waiver = parseWaivers(staged.message ?? '', config.waiver);
  for (const id of unknownWaiverIds(waiver, nodes)) {
    errors.push(mk(config.paths.brain, 'WAIVER_UNKNOWN_NODE', `the trailer "${config.waiver} (...)" names an unknown node: "${id}"`));
  }
  const changed = stagedFiles(root, base);
  const baseSrc = revSource(root, base, config.paths.nodes);
  const stale = staleNodes(changed, nodes, (n) => changed.has(n.file) && reallyUpdated(n, baseSrc.read(n.file), config));
  const waived = [];
  for (const s of stale) {
    if (covers(waiver, s.node.frontmatter.id)) waived.push(s.node.frontmatter.id);
    else errors.push(mk(s.node.file, 'COUPLING_STALE', staleMessage(config, s, 'in this commit', 'add to the commit message')));
  }
  if (waived.length > 0) notices.push(`${waived.length} node(s) with changed code and no update, waived by the commit message: ${waived.join(', ')}.`);
  const orphans = domainOrphans(changed, nodes, config);
  if (orphans.length > 0 && !waiver.global) {
    warnings.push(mk(config.paths.nodes, 'DOMAIN_ORPHAN', `${orphans.length} file(s) of this commit in domain paths belong to no node: ${more(orphans, 8)}. Map them in a node's code/anchors.`));
  }
  if (hasWaiver(waiver) && stale.length === 0 && orphans.length === 0) {
    notices.push(`the commit message carries "${config.waiver}" but nothing in this commit needed it.`);
  }
}
