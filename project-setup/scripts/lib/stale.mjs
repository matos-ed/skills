// project-setup v0.3.0
// `stale`: has the code a node maps changed since the node was last confirmed? The baseline is
// the optional frontmatter `verified: <sha>`; without it, the last commit that touched the node.
import { matchesEntry } from './fsutil.mjs';
import { changedSince, dirtyFiles, lastCommitOf, refExists } from './git.mjs';

/** Paths a node claims: code, tests and active rule anchors. */
export function nodeEntries(node) {
  const anchors = node.rules.filter((r) => !r.struck).flatMap((r) => r.anchors.map((a) => a.path));
  return [...new Set([...node.frontmatter.code, ...node.frontmatter.tests, ...anchors].filter(Boolean))];
}

/**
 * Per node: {node, file, baseline, baselineKind: 'verified'|'last-commit'|'none', stale, files,
 * reason}. An unreachable `verified` sha (squash, rebase) makes the node stale, with a reason.
 */
export function staleReport(root, nodes) {
  const dirty = dirtyFiles(root);
  return nodes.map((node) => {
    const entries = nodeEntries(node);
    const out = { node: node.frontmatter.id, file: node.file, baseline: null, baselineKind: 'none', stale: false, files: [], reason: null };
    const verified = node.frontmatter.verified;
    if (verified) {
      out.baseline = verified;
      out.baselineKind = 'verified';
      if (!refExists(root, verified)) {
        out.stale = true;
        out.reason = `verified sha ${verified} is not in this repo (squash, rebase or shallow clone): confirm the rules and set a reachable sha`;
        return out;
      }
    } else {
      const last = lastCommitOf(root, node.file);
      if (!last) {
        out.reason = 'node was never committed: nothing to compare against';
        return out;
      }
      out.baseline = last;
      out.baselineKind = 'last-commit';
    }
    const files = new Set(changedSince(root, out.baseline, entries));
    for (const f of dirty) if (entries.some((e) => matchesEntry(f, e))) files.add(f);
    out.files = [...files].sort();
    out.stale = out.files.length > 0;
    if (out.stale) out.reason = `mapped code changed since ${out.baselineKind === 'verified' ? 'verified' : 'the last node commit'} ${out.baseline.slice(0, 7)}`;
    return out;
  });
}
