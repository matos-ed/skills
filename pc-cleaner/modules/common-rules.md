# Common rules

Apply on every OS. OS modules add targets and commands; they never relax these.

## Tiers

Every deletion target belongs to exactly one tier.

| Tier | What it is | Rule |
|---|---|---|
| **A — Rebuildable** | Package-manager caches, build output, temp files, unavailable simulators, container images and build cache that nothing uses. Tooling recreates them on demand; the cost is time or bandwidth. | Delete after one approval. Eligible for scheduled runs. |
| **B — Recoverable with effort** | Old SDK versions, emulator images, simulator runtimes, `node_modules` of projects not touched lately, app data of apps the user says are gone. | Show size and last-use evidence, delete only what the user names. Never scheduled. |
| **C — Holds data** | Container volumes and databases, downloads, documents, app profiles, VM disks, anything the user created or whose contents are unknown. | Never deleted on a blanket approval. List the items, let the user pick, delete only those. Never scheduled. |

When unsure which tier, use the stricter one.

## Rules

1. **Measure before proposing, propose before deleting.** Free space before and after goes in the report.
2. **Look at the target before removing it.** `ls` or measure the exact path first. Delete by explicit path, never by pattern built from user input or a glob that can match more than intended.
3. **Approval is scoped.** A yes covers the items that were shown. If the scope grows (a new folder, a flag like `--volumes`, `-a`), ask again.
4. **Age filters mean what the tool says they mean.** Many tools filter by *creation* time, not last use. Say which one it is; do not present creation age as "unused for N days".
5. **Stop on the first surprise.** A path that is not what it looked like, a size that does not match, a command that hangs: stop and report, do not retry harder.
6. **Never delete what is running.** Quit the app or stop the service first, and say you did.
7. **Do not touch system-managed or sealed locations.** Free space there through the OS's own tool, not `rm`.
8. **Folder totals must add up.** If the sum of the parts is far from the whole, an output filter, a permission wall or a hidden location is in the way. Resolve it before concluding.
9. **Raw output.** If a wrapper rewrites or compresses command output, use its raw mode for measurements; filtered `du`/`ls` output hides data.

## Known traps

- A daemon that hangs (container engine) makes every command against it hang. Check it responds, with a time limit, before running anything that needs it. Restart the app once; if it still does not answer, stop and report.
- Space freed inside a virtual disk file does not shrink the host file by itself. The host's free space may not move until the disk image is compacted.
- A deletion that returns no output may still have worked; list again before retrying.
- A scheduler tied to an interactive session is not a monthly schedule. Use the OS's own scheduler.

## Report format

```
Free before: <N> | Free after: <N>
Removed:   <item> — <size> — <tier>
Left alone: <item> — <reason>
Failed/skipped: <item> — <why>
```
