// project-setup v0.1.0
export const EXIT = { OK: 0, FAIL: 1, USAGE: 2 };

export class UsageError extends Error {
  constructor(message) {
    super(message);
    this.name = 'UsageError';
  }
}

/**
 * Minimal arg parser. spec = {booleans:[], strings:[], repeatable:[]} (names without `--`).
 * Accepts `--name value` and `--name=value`. Unknown flags throw UsageError.
 * Returns {positionals, flags}; boolean flags are true, string flags strings, repeatable arrays.
 */
export function parseArgs(argv, spec = {}) {
  const booleans = new Set(spec.booleans ?? []);
  const strings = new Set([...(spec.strings ?? []), ...(spec.repeatable ?? [])]);
  const repeatable = new Set(spec.repeatable ?? []);
  const flags = {};
  const positionals = [];
  for (let i = 0; i < argv.length; i++) {
    const a = argv[i];
    if (!a.startsWith('--')) {
      positionals.push(a);
      continue;
    }
    const eq = a.indexOf('=');
    const name = eq === -1 ? a.slice(2) : a.slice(2, eq);
    if (booleans.has(name)) {
      if (eq !== -1) throw new UsageError(`--${name} does not take a value`);
      flags[name] = true;
    } else if (strings.has(name)) {
      let value;
      if (eq !== -1) value = a.slice(eq + 1);
      else {
        value = argv[i + 1];
        if (value === undefined || (value.startsWith('--') && value.length > 2)) value = undefined;
        else i++;
      }
      if (value === undefined) throw new UsageError(`--${name} needs a value`);
      if (repeatable.has(name)) (flags[name] ??= []).push(value);
      else flags[name] = value;
    } else throw new UsageError(`unknown option --${name}`);
  }
  return { positionals, flags };
}

/** Prints an {ok, errors, warnings, notices} result (human text or JSON) and returns the exit code. */
export function printReport(result, { json = false, label = 'check', extra = '' } = {}) {
  if (json) {
    const { ok, errors, warnings, notices } = result;
    process.stdout.write(`${JSON.stringify({ ok, errors, warnings, notices }, null, 2)}\n`);
    return ok ? EXIT.OK : EXIT.FAIL;
  }
  for (const n of result.notices) console.log(`i ${n}`);
  for (const w of result.warnings) console.warn(`! [${w.code}] ${w.node}: ${w.message}`);
  for (const e of result.errors) console.error(`x [${e.code}] ${e.node}: ${e.message}`);
  if (result.ok) {
    console.log(`${label} ok: ${result.warnings.length} warning(s)${extra}.`);
    return EXIT.OK;
  }
  console.error(`\n${label} failed: ${result.errors.length} error(s), ${result.warnings.length} warning(s)${extra}.`);
  return EXIT.FAIL;
}
