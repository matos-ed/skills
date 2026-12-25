// project-setup v0.4.1
import { existsSync, readFileSync, statSync } from 'node:fs';
import { basename, dirname, join, resolve } from 'node:path';
import { CHARS_PER_TOKEN, normPath, toPosix } from './fsutil.mjs';

export const CONFIG_REL = 'docs/brain/brain.config.json';

export class ConfigError extends Error {
  constructor(message) {
    super(message);
    this.name = 'ConfigError';
  }
}

const SECTIONS_EN = {
  rules: 'Rules',
  integrations: 'Integrations',
  divergences: 'Divergences and open questions',
  history: 'History',
};
const SECTIONS_PT = {
  rules: 'Regras',
  integrations: 'Integrações',
  divergences: 'Divergências e questões em aberto',
  history: 'Histórico',
};

/** Commands printed in the INDEX, in error hints, in the session text and in the brain skill. */
export const DEFAULT_COMMANDS = {
  build: 'node tools/project-setup/brain.mjs build',
  check: 'node tools/project-setup/brain.mjs check',
  where: 'node tools/project-setup/brain.mjs where',
  stale: 'node tools/project-setup/brain.mjs stale',
  impact: 'node tools/project-setup/brain.mjs impact',
  gate: 'node tools/project-setup/gate.mjs',
  tokens: 'node tools/project-setup/tokens.mjs',
  installHooks: 'node tools/project-setup/install-hooks.mjs',
};

export const MERMAID_MODES = ['inline', 'overview', 'none'];
export const ANCHOR_MODES = ['substring', 'word', 'declared'];
export const DEFAULT_SKILL_COPIES = ['.claude/skills/brain', '.agents/skills/brain'];

export function defaultSections(language) {
  return { ...(String(language).toLowerCase().startsWith('pt') ? SECTIONS_PT : SECTIONS_EN) };
}

/**
 * Repo root: `override` when given, else the nearest ancestor of `start` containing
 * docs/brain/brain.config.json. Throws ConfigError when none is found.
 */
export function findRoot(start = process.cwd(), override) {
  if (override) {
    const dir = resolve(override);
    if (!existsSync(dir) || !statSync(dir).isDirectory()) throw new ConfigError(`--root is not a directory: ${override}`);
    return dir;
  }
  let dir = resolve(start);
  for (;;) {
    if (existsSync(join(dir, CONFIG_REL))) return dir;
    const parent = dirname(dir);
    if (parent === dir) {
      throw new ConfigError(`${CONFIG_REL} not found from ${start}; run inside the repo or pass --root <dir>`);
    }
    dir = parent;
  }
}

function isObj(v) {
  return v !== null && typeof v === 'object' && !Array.isArray(v);
}

function obj(v, name) {
  if (v === undefined) return {};
  if (!isObj(v)) throw new ConfigError(`config: "${name}" must be an object`);
  return v;
}

function strList(v, name, norm = normPath) {
  if (v === undefined) return [];
  if (!Array.isArray(v) || v.some((x) => typeof x !== 'string')) throw new ConfigError(`config: "${name}" must be a list of strings`);
  return v.map(norm);
}

function num(v, name, def) {
  if (v === undefined || v === null) return def;
  if (typeof v !== 'number' || !(v > 0)) throw new ConfigError(`config: "${name}" must be a positive number`);
  return v;
}

function oneOf(v, name, allowed, def) {
  if (v === undefined) return def;
  if (!allowed.includes(v)) throw new ConfigError(`config: ${name} must be one of ${allowed.map((a) => `"${a}"`).join(', ')}`);
  return v;
}

/** A repo-relative path: not absolute and without `..` (git and the scripts only look inside the repo). */
function insideRepo(p, name) {
  if (/^([A-Za-z]:|\/|\\)/.test(p) || p.split('/').includes('..')) {
    throw new ConfigError(`config: ${name} must be a path inside the repo, relative to its root (got "${p}")`);
  }
  return p;
}

/**
 * Loads and normalizes the config of `root`. `configPath` (optional) overrides the default
 * location docs/brain/brain.config.json (relative paths resolve against the current directory).
 * `text` (optional) is the config content to use instead of reading the file: `check --staged`
 * passes the version in the git index, so the commit is checked with the config it records.
 */
export function loadConfig(root, configPath, { text, label } = {}) {
  const file = configPath ? resolve(configPath) : join(root, CONFIG_REL);
  const shown = label ?? toPosix(file);
  if (text === undefined && !existsSync(file)) throw new ConfigError(`config not found: ${shown}`);
  let raw;
  try {
    raw = JSON.parse((text ?? readFileSync(file, 'utf8')).replace(/^\uFEFF/, ''));
  } catch (err) {
    throw new ConfigError(`config is not valid JSON (${shown}): ${err.message}`);
  }
  if (!isObj(raw)) throw new ConfigError('config must be a JSON object');
  if (raw.version !== undefined && raw.version !== 1) throw new ConfigError(`config: unsupported version ${raw.version} (expected 1)`);

  const language = raw.language === undefined ? 'en' : raw.language;
  if (typeof language !== 'string') throw new ConfigError('config: "language" must be a string');

  const project = raw.project === undefined ? basename(resolve(root)) : raw.project;
  if (typeof project !== 'string' || project.trim() === '') throw new ConfigError('config: "project" must be a non-empty string');

  const paths = { brain: 'docs/brain', nodes: 'docs/brain/nodes', ledger: 'docs/ledger' };
  if (raw.paths !== undefined) {
    if (!isObj(raw.paths)) throw new ConfigError('config: "paths" must be an object');
    for (const k of Object.keys(raw.paths)) {
      if (typeof raw.paths[k] !== 'string' || raw.paths[k] === '') throw new ConfigError(`config: paths.${k} must be a non-empty string`);
      paths[k] = insideRepo(normPath(raw.paths[k]), `paths.${k}`);
    }
    if (raw.paths.brain && !raw.paths.nodes) paths.nodes = `${paths.brain}/nodes`;
  }

  const modules = raw.modules ?? {};
  if (!isObj(modules) || Object.values(modules).some((l) => typeof l !== 'string')) {
    throw new ConfigError('config: "modules" must map module key -> label');
  }

  const prefixPattern = raw.prefixPattern ?? '^[A-Z]{3}$';
  let prefixRe;
  try {
    prefixRe = new RegExp(prefixPattern);
  } catch (err) {
    throw new ConfigError(`config: invalid prefixPattern: ${err.message}`);
  }

  const sections = { ...defaultSections(language), ...(isObj(raw.sections) ? raw.sections : {}) };
  const anchorMode = oneOf(raw.anchorMode, 'anchorMode', ANCHOR_MODES, 'substring');

  const rawCommands = obj(raw.commands, 'commands');
  for (const [k, v] of Object.entries(rawCommands)) {
    if (!(k in DEFAULT_COMMANDS)) throw new ConfigError(`config: unknown key commands.${k} (known: ${Object.keys(DEFAULT_COMMANDS).join(', ')})`);
    if (typeof v !== 'string' || v.trim() === '') throw new ConfigError(`config: commands.${k} must be a non-empty string`);
  }
  const commands = { ...DEFAULT_COMMANDS, ...rawCommands };

  const rawIndex = obj(raw.index, 'index');
  const index = {
    mermaid: oneOf(rawIndex.mermaid, 'index.mermaid', MERMAID_MODES, 'overview'),
    subgraphPrefix: rawIndex.subgraphPrefix ?? 'mod_',
  };
  if (typeof index.subgraphPrefix !== 'string' || !/^[A-Za-z_]*$/.test(index.subgraphPrefix)) {
    throw new ConfigError('config: index.subgraphPrefix must be letters/underscore (or empty)');
  }

  const rawTests = obj(raw.tests, 'tests');
  const tests = {
    patterns: strList(rawTests.patterns, 'tests.patterns'),
    ignore: strList(rawTests.ignore, 'tests.ignore'),
  };

  const rawImpact = obj(raw.impact, 'impact');
  const impact = { hubs: strList(rawImpact.hubs, 'impact.hubs', (x) => x.trim()) };

  const b = isObj(raw.budgets) ? raw.budgets : {};
  const charsPerToken = num(b.charsPerToken, 'budgets.charsPerToken', CHARS_PER_TOKEN);
  const budgets = {
    charsPerToken,
    // The defaults are sizes (4420 and 6800 characters) told in tokens of the ratio in use.
    node: num(b.node, 'budgets.node', Math.round(4420 / charsPerToken)),
    index: num(b.index, 'budgets.index', Math.round(6800 / charsPerToken)),
    typical: num(b.typical, 'budgets.typical', null),
    divergences: num(b.divergences, 'budgets.divergences', 5),
    files: isObj(b.files) ? { ...b.files } : {},
  };

  const waiver = raw.waiver ?? 'Brain: n/a';
  if (typeof waiver !== 'string' || waiver.trim() === '') throw new ConfigError('config: "waiver" must be a non-empty string');

  return {
    version: 1,
    language,
    project,
    paths,
    modules,
    moduleKeys: Object.keys(modules),
    prefixPattern,
    prefixRe,
    sections,
    waiver: waiver.trim(),
    anchorMode,
    commands,
    index,
    tests,
    impact,
    budgets,
    skillCopies: raw.skillCopies === undefined ? [...DEFAULT_SKILL_COPIES] : strList(raw.skillCopies, 'skillCopies').map((p) => insideRepo(p, 'skillCopies')),
    domainPaths: strList(raw.domainPaths, 'domainPaths'),
    format: raw.format ?? null,
    tokens: isObj(raw.tokens) ? { typical: raw.tokens.typical ?? [], naive: raw.tokens.naive ?? [] } : { typical: [], naive: [] },
    services: Array.isArray(raw.services) ? raw.services : [],
    gate: isObj(raw.gate) ? raw.gate : {},
    configFile: toPosix(file),
    indexFile: `${paths.brain}/INDEX.md`,
    graphFile: `${paths.brain}/graph.json`,
    graphMdFile: `${paths.brain}/GRAPH.md`,
    sessionFile: `${paths.brain}/session.txt`,
    tokensFile: `${paths.brain}/tokens.json`,
  };
}
