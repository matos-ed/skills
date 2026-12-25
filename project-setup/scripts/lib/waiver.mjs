// project-setup v0.4.1
// The waiver is a trailer: `Brain: n/a` (every node) or `Brain: n/a (id, id)` (those nodes), alone
// on its own line, starting at column 0. A mention inside prose, a quote or a comment is not a
// waiver. A waiver covers only the files of the commit whose message carries it.
import { escapeRe } from './fsutil.mjs';
import { commitsSince } from './git.mjs';

export function waiverRegExp(waiver = 'Brain: n/a') {
  const text = escapeRe(waiver.trim()).replace(/\s+/g, '[ \\t]*');
  return new RegExp(`^${text}(?:[ \\t]*\\(([^)\\n]*)\\))?[ \\t]*$`, 'gm');
}

/** Message as git will record it, for our purposes: LF endings, nothing after the scissors line. */
export function cleanMessage(text) {
  const lines = String(text ?? '').replace(/\r\n?/g, '\n').split('\n');
  const cut = lines.findIndex((l) => /^. -{8,} >8 -{8,}$/.test(l));
  return (cut === -1 ? lines : lines.slice(0, cut)).join('\n');
}

/** Waivers written in a commit message: {global, nodes:Set<id>}. */
export function parseWaivers(message, waiver = 'Brain: n/a') {
  const out = { global: false, nodes: new Set() };
  for (const m of cleanMessage(message).matchAll(waiverRegExp(waiver))) {
    if (m[1] === undefined) out.global = true;
    else for (const id of m[1].split(/[\s,]+/)) if (id) out.nodes.add(id);
  }
  return out;
}

export const hasWaiver = (w) => w.global || w.nodes.size > 0;

/** Does the waiver cover node `id`? `id === null` (a file no node claims) needs the global form. */
export function covers(w, id) {
  return w.global || (id !== null && w.nodes.has(id));
}

/** Commits of `ref..HEAD` with their parsed waivers: [{sha, files, waiver}]. */
export function waiversSince(root, ref, waiver) {
  return commitsSince(root, ref).map((c) => ({ sha: c.sha, files: c.files, waiver: parseWaivers(c.message, waiver) }));
}

/**
 * Is `file` waived for node `id` in a commit range? Only when it has no uncommitted change and
 * every commit of the range that touches it carries a waiver covering the node.
 */
export function fileWaived(file, id, commits, dirty) {
  if (dirty.has(file)) return false;
  const touching = commits.filter((c) => c.files.has(file));
  return touching.length > 0 && touching.every((c) => covers(c.waiver, id));
}
