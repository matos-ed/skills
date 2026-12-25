// project-setup v0.4.1
import { ConfigError } from './config.mjs';

/**
 * Exit codes of every CLI: 0 ok; 1 the check ran and found problems (the only code a hook may
 * block on); 2 usage or config error; 3 unexpected failure (a bug or a broken environment).
 */
export const EXIT = { OK: 0, FAIL: 1, USAGE: 2, CRASH: 3 };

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

/** Prints the error of a CLI run and returns its exit code: 2 for usage/config, 3 for the rest. */
export function failure(err, usage) {
  if (err instanceof UsageError || err instanceof ConfigError) {
    console.error(`error: ${err.message}`);
    if (err instanceof UsageError && usage) console.error(usage);
    return EXIT.USAGE;
  }
  console.error(`error: unexpected failure: ${err?.message ?? err}`);
  if (err?.stack) console.error(err.stack);
  console.error('This is a bug or a broken environment, not a finding about the project (exit 3).');
  return EXIT.CRASH;
}

/** Entry point of a CLI script: runs `main(argv)` (sync or async) and sets the exit code. */
export async function runCli(main, usage) {
  try {
    process.exitCode = await main(process.argv.slice(2));
  } catch (err) {
    process.exitCode = failure(err, usage);
  }
}

/**
 * Prints an {ok, errors, warnings, notices} result (human text or JSON) and returns the exit code.
 * `quiet` prints only warnings and errors (nothing on a clean pass): for hooks. A notice listed in
 * `result.loud` is printed even then, on stderr: it says the check did not see what it should.
 */
export function printReport(result, { json = false, quiet = false, label = 'check', extra = '' } = {}) {
  if (json) {
    const { ok, errors, warnings, notices, ruleCoverage } = result;
    const doc = { ok, errors, warnings, notices };
    if (ruleCoverage) doc.ruleCoverage = ruleCoverage;
    process.stdout.write(`${JSON.stringify(doc, null, 2)}\n`);
    return ok ? EXIT.OK : EXIT.FAIL;
  }
  if (!quiet) for (const n of result.notices) console.log(`i ${n}`);
  else for (const n of result.loud ?? []) console.error(`i ${n}`);
  for (const w of result.warnings) console.warn(`! [${w.code}] ${w.node}: ${w.message}`);
  for (const e of result.errors) console.error(`x [${e.code}] ${e.node}: ${e.message}`);
  if (result.ok) {
    if (!quiet) console.log(`${label} ok: ${result.warnings.length} warning(s)${extra}.`);
    return EXIT.OK;
  }
  console.error(`\n${label} failed: ${result.errors.length} error(s), ${result.warnings.length} warning(s)${extra}.`);
  return EXIT.FAIL;
}
