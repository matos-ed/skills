// project-setup v0.4.1
// MANIFEST.json of the brain skill copied into a project: version stamp plus sha256 per file, so
// `check` can tell when a copy was edited in place or is older than the scripts.
import { existsSync, readFileSync } from 'node:fs';
import { join } from 'node:path';
import { sha256, VERSION } from './fsutil.mjs';

export const MANIFEST_FILE = 'MANIFEST.json';

/** files = {relative path: text} -> manifest object. */
export function buildManifest(files, version = VERSION) {
  return {
    skill: 'brain',
    generator: 'project-setup',
    version,
    files: Object.fromEntries(Object.keys(files).sort().map((f) => [f, sha256(files[f])])),
  };
}

/** Problems of one installed copy: [{code, message}] (empty when untouched and current). */
export function checkCopy(root, dir) {
  const manifestPath = join(root, dir, MANIFEST_FILE);
  if (!existsSync(manifestPath)) return [];
  let manifest;
  try {
    manifest = JSON.parse(readFileSync(manifestPath, 'utf8').replace(/^\uFEFF/, ''));
  } catch (err) {
    return [{ code: 'SKILL_COPY_EDITED', message: `${MANIFEST_FILE} is not valid JSON (${err.message}); reinstall the brain skill (install-skill.mjs --apply --force)` }];
  }
  const isObj = (v) => v !== null && typeof v === 'object' && !Array.isArray(v);
  if (!isObj(manifest) || typeof manifest.version !== 'string' || !isObj(manifest.files) || Object.values(manifest.files).some((h) => typeof h !== 'string')) {
    return [{ code: 'SKILL_COPY_EDITED', message: `${MANIFEST_FILE} does not have the expected shape ({version, files: {path: sha256}}); reinstall the brain skill (install-skill.mjs --apply --force)` }];
  }
  const problems = [];
  const edited = [];
  for (const [rel, hash] of Object.entries(manifest.files)) {
    const abs = join(root, dir, rel);
    if (!existsSync(abs)) edited.push(`${rel} (missing)`);
    else if (sha256(readFileSync(abs, 'utf8')) !== hash) edited.push(rel);
  }
  if (edited.length > 0) {
    problems.push({
      code: 'SKILL_COPY_EDITED',
      message: `edited in place: ${edited.join(', ')}. Change the template in the project-setup skill and reinstall (install-skill.mjs --apply), or the next reinstall overwrites the edit`,
    });
  }
  if (manifest.version !== VERSION) {
    problems.push({
      code: 'SKILL_COPY_VERSION',
      message: `copy is v${manifest.version}, scripts are v${VERSION}; reinstall the brain skill (install-skill.mjs --apply)`,
    });
  }
  return problems;
}
