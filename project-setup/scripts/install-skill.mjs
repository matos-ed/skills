// project-setup v0.3.0
// Installs the day-to-day `brain` skill into the project (a stamped copy per project, rendered
// from templates/brain-skill with the project's config) plus a MANIFEST.json with the version and
// a sha256 per file, so `check` can tell an edited or outdated copy. Dry run by default.
// Run it from the project-setup skill (it needs the templates):
//   node <skill>/scripts/install-skill.mjs --root <project> [--apply]
import { existsSync, readdirSync, readFileSync, statSync } from 'node:fs';
import { dirname, join, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';
import { EXIT, parseArgs, runCli, UsageError } from './lib/cli.mjs';
import { findRoot, loadConfig } from './lib/config.mjs';
import { normalizeEol, stringifyJsonSorted, toPosix, VERSION, writeText } from './lib/fsutil.mjs';
import { buildManifest, checkCopy, MANIFEST_FILE } from './lib/manifest.mjs';
import { isMain } from './gate-lib.mjs';

const USAGE = `usage: install-skill.mjs [--apply] [--force] [--templates <dir>] [--json] [--root <dir>] [--config <file>]
       install-skill.mjs version`;

function listFiles(dir, prefix = '') {
  const out = [];
  for (const name of readdirSync(dir).sort()) {
    const rel = prefix ? `${prefix}/${name}` : name;
    if (statSync(join(dir, name)).isDirectory()) out.push(...listFiles(join(dir, name), rel));
    else if (name !== MANIFEST_FILE) out.push(rel);
  }
  return out;
}

/** Values for the `{{name}}` placeholders of the brain skill templates. */
export function templateVars(config) {
  const vars = {
    project: config.project,
    version: VERSION,
    brain: config.paths.brain,
    nodes: config.paths.nodes,
    ledger: config.paths.ledger,
    index: config.indexFile,
    waiver: config.waiver,
    domainPaths: config.domainPaths.length ? config.domainPaths.map((p) => `\`${p}\``).join(', ') : 'the code the nodes map',
  };
  for (const [k, v] of Object.entries(config.commands)) vars[`cmd.${k}`] = v;
  for (const [k, v] of Object.entries(config.sections)) vars[`sec.${k}`] = v;
  return vars;
}

export function render(text, vars) {
  return normalizeEol(text).replace(/\{\{([\w.]+)\}\}/g, (m, k) => {
    if (!(k in vars)) throw new UsageError(`unknown placeholder {{${k}}} in the brain skill template`);
    return vars[k];
  });
}

/** Renders the templates and (with `apply`) writes them to every `skillCopies` folder. */
export function installSkill(root, config, { apply = false, force = false, templates } = {}) {
  if (!existsSync(templates)) {
    throw new UsageError(`brain skill templates not found at ${toPosix(templates)}: run this script from the project-setup skill (node <skill>/scripts/install-skill.mjs --root <project>) or pass --templates <dir>`);
  }
  const vars = templateVars(config);
  const files = Object.fromEntries(listFiles(templates).map((rel) => [rel, render(readFileSync(join(templates, rel), 'utf8'), vars)]));
  files[MANIFEST_FILE] = stringifyJsonSorted(buildManifest(files));
  const actions = [];
  for (const dir of config.skillCopies) {
    const edited = checkCopy(root, dir).filter((p) => p.code === 'SKILL_COPY_EDITED');
    if (edited.length > 0 && !force) {
      actions.push({ target: dir, item: MANIFEST_FILE, status: 'manual', detail: `${edited[0].message}. Not overwritten: rerun with --force to replace it` });
      continue;
    }
    for (const [rel, content] of Object.entries(files)) {
      const abs = join(root, dir, rel);
      const prev = existsSync(abs) ? normalizeEol(readFileSync(abs, 'utf8')) : null;
      if (prev === content) {
        actions.push({ target: dir, item: rel, status: 'ok', detail: 'up to date' });
        continue;
      }
      if (apply) writeText(abs, content);
      actions.push({ target: dir, item: rel, status: apply ? 'changed' : 'change', detail: `${apply ? '' : 'would '}${prev === null ? 'create' : 'update'}` });
    }
  }
  return { ok: actions.every((a) => a.status !== 'manual'), apply, version: VERSION, actions };
}

function main(argv) {
  if (argv[0] === 'version') {
    console.log(`project-setup ${VERSION}`);
    return EXIT.OK;
  }
  const { flags, positionals } = parseArgs(argv, { booleans: ['apply', 'force', 'json', 'help'], strings: ['templates', 'root', 'config'] });
  if (flags.help) {
    console.log(USAGE);
    return EXIT.OK;
  }
  if (positionals.length) throw new UsageError(`unexpected argument: ${positionals[0]}`);
  const root = flags.root ? findRoot(process.cwd(), flags.root) : flags.config ? resolve(process.cwd()) : findRoot(process.cwd());
  const config = loadConfig(root, flags.config);
  const templates = flags.templates ? resolve(flags.templates) : join(dirname(fileURLToPath(import.meta.url)), '..', 'templates', 'brain-skill');
  const result = installSkill(root, config, { apply: !!flags.apply, force: !!flags.force, templates });
  if (flags.json) process.stdout.write(`${JSON.stringify(result, null, 2)}\n`);
  else {
    const mark = { ok: '=', change: '~', changed: '+', manual: '!' };
    for (const a of result.actions) console.log(`${mark[a.status]} ${a.target}/${a.item}: ${a.detail}`);
    const pending = result.actions.filter((a) => a.status === 'change').length;
    if (!flags.apply) console.log(pending ? `dry run: ${pending} file(s) pending, nothing written. Rerun with --apply.` : 'dry run: nothing to change.');
    console.log(`brain skill v${VERSION}`);
  }
  return result.ok ? EXIT.OK : EXIT.FAIL;
}

if (isMain(import.meta.url)) await runCli(main, USAGE);
