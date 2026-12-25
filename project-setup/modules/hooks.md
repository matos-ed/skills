# Hooks

Two kinds of hook installed by `node tools/project-setup/install-hooks.mjs` (dry run; `--apply` writes), and an optional one that is off by default:

| Hook | Where | Does |
|---|---|---|
| git `commit-msg` | `core.hooksPath` = `tools/project-setup/hooks` | Blocks a commit that changes mapped code without updating the node or carrying the waiver trailer |
| SessionStart (Claude Code) | `.claude/settings.json` | Prints `docs/brain/session.txt`: read the INDEX, run `where`, the node is a hint |
| SessionStart (Codex) | `.codex/hooks.json`, per clone, gitignored | Same text; needs an absolute path on Windows, so it is generated in each clone |
| PreToolUse `Edit\|Write\|MultiEdit\|NotebookEdit` (Claude Code), **off by default**, only with `--recall` | `.claude/settings.json` | After a context compaction, the first edit of a mapped file brings the rules that cover it back |

## Rules again after a compaction (optional, off by default)

**Do not turn it on by default or suggest it unasked.** Turn it on (`install-hooks.mjs --recall --apply`) only in a project where rules were seen to be lost after a compaction, and when the user asks. In a small test (2026-12-25, Sonnet 5.6, 13 runs, small sample project), every run followed the 12 rules checked after a compaction, with and without the reminder: the compaction summary carried them or the agent read the nodes again. The reminder was installed in three of those runs and spoke in only one. Few runs and one model: it shows no gain, it does not prove there is none. A project that already has the hook keeps it when the installer runs without the flag.

A compaction summarizes the context and the rules read before are gone; in one measured case only 5 of 19 subagents read them again before editing code, and an instruction in text is summarized away too, so this is a hook (`recall.mjs`; `hooks/recall.sh` finds node when it is not on PATH). It reads the transcript of the context that edits (the session's, or `<session>/subagents/agent-<id>.jsonl`), and only when that transcript has a `compact_boundary` adds, as `additionalContext`, the node files and rule ids that `where` reports for the file, with the text of each rule: those anchored at it, or all of the node's when the node covers it only by folder. It does not list the tests that cite each rule, because that reads every test file; the message points to `where` for them. At most 3000 characters, once per file and once per rule for each compaction and context (marks in the system temp folder); nothing for a node already read, or a file already given to `where`, since the last compaction. It never blocks and decides no permission: any problem is silence and exit 0.

**Verified live** in Claude Code 2.1.358: in the main session it ran and stayed silent, because the nodes had been read again; in a subagent the reminder entered its transcript, once for each of four files. Not known: the oldest version that supports it.

Limits: by the Claude Code docs, `additionalContext` arrives **next to the result of that edit, not before it**, so the first edit after a compaction is written without the rules and has to be reviewed against them. Codex is not covered. Edits made through a shell command (`sed`, a script) are not seen. A project outside the session's folder is skipped, except a worktree of the same repo. Edits made in parallel may each bring the same reminder. The hook has 10 seconds; past that Claude Code ends it and the edit goes on without the reminder.

## Threat model

The hook exists for **whoever forgot to update the brain**: an agent or a person that changed a business rule and committed without thinking of the node. It is not a security control and does not try to stop someone who wants to bypass it. **CI is the final net**: `brain.mjs check --since <base>` in `templates/ci-github.yml` runs on every pull request and on every push to `main` (add the project's other long-lived branches to `branches`; a push to any other branch is checked when its PR opens). In a PR the workflow checks out the PR head (`pull_request.head.sha`), not GitHub's synthetic merge commit, and the base is the merge-base with the PR base; on a push it is the commit before the push. When that commit is not in the clone (force-push) the workflow asks the server for it; only when there is no usable base (new branch, or the server no longer has the old tip) it falls back to `HEAD~1` with a visible warning, and then only the last commit is checked.

That split is deliberate. The reference project first used a PreToolUse hook that parsed the agent's shell command before `git commit`; the parser passed 1700 lines and still missed cases. A `commit-msg` hook needs no parser: git hands it the final index and the final message.

## Coverage

| Case | Hook | Why |
|---|---|---|
| `git commit`, `-m`, `-F`, editor, aliases, `add && commit`, GUI clients | checked | git runs the hook for all of them |
| `git commit -a`, `git commit <paths>`, `--only`, `--include` | checked on what the commit records | git gives the hook the temporary index of that commit (`GIT_INDEX_FILE`) |
| waiver trailer | read from the final message | comment lines and the `commit -v` diff are ignored |
| `--amend` | checked for what the amend **adds** (index vs HEAD) | the hook cannot tell an amend from a new commit. A message-only amend passes, even if it removes a trailer. By hand: `check --staged --amend` compares the whole commit with HEAD~1 |
| merge commit (`MERGE_HEAD`) | skipped | the merged commits were checked on their branch; CI checks the result |
| cherry-pick, revert, rebase, `git am`, `pull --rebase` | skipped, or not run by git at all | left to CI |
| `--no-verify`, `core.hooksPath` unset in a clone | not run | left to CI |
| Node not found; the check cannot run: usage or config error (exit 2), unexpected failure (exit 3), a script that does not load | commit goes through, with a warning on stderr: not checked, CI still checks it | a broken tool must not stop work. The hook blocks only when the check exits 1 **and** printed its `brain:check failed` summary (it ran and found problems) |

Do not extend the hook to chase the rows left to CI. If a case matters, make CI stricter.

What the hook checks is `brain.mjs check --staged --quiet --message-file <msg>`: nodes and generated files as staged, coupling of the staged files, the waiver in the message. So a commit also fails when the node is staged but `INDEX.md`/`graph.json` are not rebuilt and staged (`git add docs/brain`).

## Install

1. Look for hooks already there: `git config core.hooksPath`, `.husky/`, `lefthook.yml`, files without `.sample` in `.git/hooks/`.
2. Commit `tools/project-setup/` first (the installer marks `hooks/commit-msg` and `bin/brain` executable in the git index; on Linux and macOS git ignores a hook that is not executable). Dry run, show the output to the user, then `--apply`, then commit what it changed. Targets: `--targets git,claude,codex` (default: `git`, `claude`, and `codex` when `.codex/` exists).
3. **Existing hooks are never replaced.** When `core.hooksPath` is already set, or `.git/hooks` has active hooks, the installer changes nothing in git, exits 1 and prints the line to chain. Add it to the existing `commit-msg` hook (create that file if the manager has none):

   ```sh
   if [ -f tools/project-setup/hooks/commit-msg ]; then sh tools/project-setup/hooks/commit-msg "$1" || exit 1; fi
   ```

   The `[ -f ... ]` guard keeps the existing hook working on a branch or checkout where the scripts are not there.

   Run the installer again: it reports the chain as present.
   A `core.hooksPath` that comes from the **global or system** git config is different: it runs in every repo of the machine, so the installer neither changes it nor tells you to chain there. It prints the command to set a value for this repo only (`git config --local core.hooksPath tools/project-setup/hooks`), which makes this repo stop running the global hooks; decide with the user.
4. `core.hooksPath` and `.codex/hooks.json` live in the clone, not in the repo: **every clone runs the installer once**. Put it in the project's setup instructions (or a `prepare` script). `.claude/settings.json`, `docs/brain/session.txt` and `.gitattributes` are committed.
5. Test it: change a mapped file, `git commit` without the node (blocked), then with `Brain: n/a (<id>)` on its own line (passes).

## Details that bite

- **Line endings**: the sh scripts must be LF. The installer adds the lines of `templates/gitattributes-snippet` to `.gitattributes` and converts a CRLF checkout. Without them, a Windows clone with `core.autocrlf=true` breaks the hook. The same lines pin the generated files (`<brain>/INDEX.md`, `GRAPH.md`, `graph.json`, `tokens.json`, paths taken from the config) to LF: `build` writes them in LF, and without the rule that clone shows them as modified after every build, with an empty diff. A clone checked out before the rule may still have them in CRLF, or in LF with the CRLF size still in the index (a build ran before the rule): the installer converts them and re-inserts the same blob in the index (`update-index --cacheinfo`), so a real edit is never staged. A clone that gets the rule from a pull runs the installer again (or `git add <brain>`) once.
- **Node off PATH** (Git Bash with nvm-windows, GUI clients): `hooks/find-node.sh` looks in PATH, `NVM_SYMLINK`, the newest version under `NVM_HOME` or `%LOCALAPPDATA%\nvm`, `~/.nvm`, Homebrew and `/usr/local`. Same finder in `bin/brain` and `bin/brain.cmd`.
- **Session text**: `docs/brain/session.txt` is created once from the template with the project's commands, then belongs to the project (the installer never overwrites it). Keep it short: it is paid in every session.
- **`--staged` reads the nodes, the generated files and `brain.config.json` from the index.** A config that is not in the index (not yet added, or untracked) is the one exception: the worktree copy is used and the check says so, even with `--quiet`, so the hook shows it. Anchors are resolved in the worktree, not in the index: a symbol that exists only in unstaged code passes the hook. CI catches it.
- **Merges in `--since`**: a merge commit answers only for what it changed itself (an edit made in the merge, a conflict resolution), found by re-merging its parents (git >= 2.38); files merged automatically from both sides stay with the side commits and their waivers. When a merge is flagged (`COUPLING_STALE` on a file whose commits were all waived): put the trailer on the merge commit itself, or rebase instead of merging. With git < 2.38 every file that differs from both parents counts, so an automatic merge of a file edited on both sides needs the trailer too.
- **The installer verifies its git writes**: after setting `core.hooksPath` or the executable bit it reads the value back; a write that failed (locked config or index, read-only repo) is reported as a manual step with the command to run, and the exit code is 1.
- **Uninstall**: `git config --unset core.hooksPath`, remove the SessionStart entry and the PreToolUse entry that runs `recall.mjs` from `.claude/settings.json`, delete `.codex/hooks.json`. Removing only the PreToolUse entry turns off the reminder after a compaction.
