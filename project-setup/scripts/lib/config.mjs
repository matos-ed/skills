// project-setup v0.1.0
import { existsSync, readFileSync, statSync } from 'node:fs';
import { dirname, join, resolve } from 'node:path';
import { normPath, toPosix } from './fsutil.mjs';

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

function strList(v, name) {
  if (v === undefined) return [];
  if (!Array.isArray(v) || v.some((x) => typeof x !== 'string')) throw new ConfigError(`config: "${name}" must be a list of strings`);
  return v.map(normPath);
}

function num(v, name, def) {
  if (v === undefined) return def;
  if (typeof v !== 'number' || !(v > 0)) throw new ConfigError(`config: "${name}" must be a positive number`);
  return v;
}

/**
 * Loads and normalizes the config of `root`. `configPath` (optional) overrides the default
 * location docs/brain/brain.config.json (relative paths resolve against the current directory).
 */
export function loadConfig(root, configPath) {
  const file = configPath ? resolve(configPath) : join(root, CONFIG_REL);
  if (!existsSync(file)) throw new ConfigError(`config not found: ${toPosix(file)}`);
  let raw;
  try {
    raw = JSON.parse(readFileSync(file, 'utf8').replace(/^\uFEFF/, ''));
  } catch (err) {
    throw new ConfigError(`config is not valid JSON (${toPosix(file)}): ${err.message}`);
  }
  if (!isObj(raw)) throw new ConfigError('config must be a JSON object');
  if (raw.version !== undefined && raw.version !== 1) throw new ConfigError(`config: unsupported version ${raw.version} (expected 1)`);

  const language = raw.language === undefined ? 'en' : raw.language;
  if (typeof language !== 'string') throw new ConfigError('config: "language" must be a string');

  const paths = { brain: 'docs/brain', nodes: 'docs/brain/nodes', ledger: 'docs/ledger' };
  if (raw.paths !== undefined) {
    if (!isObj(raw.paths)) throw new ConfigError('config: "paths" must be an object');
    for (const k of Object.keys(raw.paths)) {
      if (typeof raw.paths[k] !== 'string' || raw.paths[k] === '') throw new ConfigError(`config: paths.${k} must be a non-empty string`);
      paths[k] = normPath(raw.paths[k]);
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
  const anchorMode = raw.anchorMode ?? 'substring';
  if (anchorMode !== 'substring' && anchorMode !== 'word') throw new ConfigError('config: anchorMode must be "substring" or "word"');

  const b = isObj(raw.budgets) ? raw.budgets : {};
  const budgets = {
    charsPerToken: num(b.charsPerToken, 'budgets.charsPerToken', 3.4),
    node: num(b.node, 'budgets.node', 1300),
    index: num(b.index, 'budgets.index', 2000),
    files: isObj(b.files) ? { ...b.files } : {},
  };

  return {
    version: 1,
    language,
    paths,
    modules,
    moduleKeys: Object.keys(modules),
    prefixPattern,
    prefixRe,
    sections,
    waiver: raw.waiver ?? 'Brain: n/a',
    anchorMode,
    budgets,
    domainPaths: strList(raw.domainPaths, 'domainPaths'),
    format: raw.format ?? null,
    tokens: isObj(raw.tokens) ? { typical: raw.tokens.typical ?? [], naive: raw.tokens.naive ?? [] } : { typical: [], naive: [] },
    services: Array.isArray(raw.services) ? raw.services : [],
    gate: isObj(raw.gate) ? raw.gate : {},
    configFile: toPosix(file),
    indexFile: `${paths.brain}/INDEX.md`,
    graphFile: `${paths.brain}/graph.json`,
    tokensFile: `${paths.brain}/tokens.json`,
  };
}
