---
name: skills-setup
description: Set up or refresh this machine/session to use the personal skills collection (the source repo, wherever it is cloned on this machine) — detects the host tool (Claude Code, Kimi Code, or other) and merges the skills the way that tool consumes them. Run at the start of a setup, on a new machine, after adding/editing skills in the source repo, or when a tool is not seeing the skills.
argument-hint: "[optional: tool name, e.g. 'kimi' or 'claude' — default: auto-detect]"
---

# Skills Setup

The source repo, called `$SKILLS_REPO` below, is the **single source of truth**
for the user's personal skills (flat layout: `$SKILLS_REPO/<name>/SKILL.md` +
optional `modules/`). Its path differs per machine, so find it, never assume it:

1. the `SKILLS_REPO` environment variable, if set;
2. else the real directory behind a link or junction in `~/.claude/skills/`
   (resolve one entry and take its parent);
3. else the git repo this `SKILL.md` is being read from, when it is not a copy
   under `~/.claude/skills/`;
4. else ask the user.

Accept a candidate only if it is a git repo that contains
`skills-setup/SKILL.md`. Use its absolute path wherever a config file needs a
path: config files do not expand `$SKILLS_REPO`.

This skill merges that collection into whatever AI coding tool is running
right now. It is idempotent — safe to re-run.

`~/dev/matt-skills` is a read-only upstream clone (mattpocock/skills) used
only for reference — never merge from it, never edit it.

## 0. Detect the host tool

Identify which tool is running this session (you know what you are; when in
doubt, check which of these exist and are configured: `~/.claude/`,
`~/.kimi-code/`). `$ARGUMENTS` may name the target tool explicitly — honor
it over auto-detection. Then follow the matching section. If the tool has
no section, use "Generic tool".

## 1. Claude Code — mirror copies

Claude only scans `~/.claude/skills/` (global) and `.claude/skills/`
(project); it has no extra-dirs config. So sync **real copies**:

First read **Stack routing** below — some skills must NOT go to the global
dir. Then:

1. For each `$SKILLS_REPO/<name>/` that is **not routed to a stack**: copy to
   `~/.claude/skills/<name>/` (`cp -r`). Overwrite files that changed; add new
   ones.
2. Entries in `~/.claude/skills/` that no longer exist in `$SKILLS_REPO/`:
   list them and **ask the user** before deleting — they may be
   machine-local on purpose.
3. Never write into `$SKILLS_REPO` during the merge — sync is one-way.

### Stack routing (per-workspace)

A workspace may split its repos into stack buckets and want a skill scoped to
one bucket instead of installed globally. It declares that in
`<workspace>/.claude/stack-skills.json`:

```json
{
  "root": "~/work",
  "source": "<absolute path of $SKILLS_REPO>",
  "buckets": { "frontend": ["a11y-components"], "backend": ["backend-dev"] }
}
```

Known workspaces are listed in `skills-setup/local/workspaces` (git-ignored, one path per line); if it doesn't exist, ask the user. For each workspace whose `.claude/stack-skills.json` exists:

1. Copy each listed skill to `<root>/<bucket>/.claude/skills/<name>/` — and to
   **every** bucket that lists it (one skill can serve two stacks).
2. **Delete it from `~/.claude/skills/`** if present. Claude resolves personal
   before project, so a leftover global copy shadows the bucket one and the
   split silently stops working. This deletion is expected — do not ask.
3. Skills in no bucket keep the global behavior of step 1 above.
4. Buckets with an empty array still get their `.claude/skills/` created, so
   they are ready for a future skill.

## 2. Kimi Code — live link via config

Kimi supports `extra_skill_dirs` in `~/.kimi-code/config.toml`, so no
copies — point it at the source:

1. Ensure this top-level key exists (merge entries, don't duplicate):

   ```toml
   extra_skill_dirs = ["<absolute path of $SKILLS_REPO>", ".claude/skills"]
   ```

   The relative `.claude/skills` entry covers every project's local Claude
   skills automatically.
2. Remove legacy artifacts from pre-skill-only setups, if present:
   - `~/.kimi-code/agents/<name>.md` wrappers whose `<name>` matches a dir
     in `$SKILLS_REPO` (agents were converted to skills).
   - `~/.kimi-code/skills/<name>/` shadow dirs whose `<name>` matches a dir
     in `$SKILLS_REPO`.
   - Leave anything else untouched (e.g. user-created `rtk`).
3. Skills take effect on new sessions — tell the user to start one.

## 3. Generic tool

No section above fits. Discover how this tool consumes skills:

1. Find where it reads skills/instructions from (official docs first —
   config file, conventional dirs like `~/.agents/skills/`, or
   project-level dirs).
2. Prefer a **live link** (config pointing at `$SKILLS_REPO`, or symlinks)
   over copies. If neither exists, mirror copies as in section 1.
3. Follow the tool's format requirements (frontmatter fields, naming);
   `$SKILLS_REPO` uses the common `SKILL.md` + `name`/`description`
   frontmatter, which most tools accept.
4. Never edit `$SKILLS_REPO` during the merge.
5. If the tool is likely to be used again, propose adding a dedicated
   section to this skill (edit `$SKILLS_REPO/skills-setup/SKILL.md` and
   tell the user what you added).

## 4. Verify and report

- List what was synced/linked, what was removed, what was left alone.
- Sanity-check: every `$SKILLS_REPO/<name>/SKILL.md` has `name` +
  `description` in frontmatter; no lingering references to
  `.claude/agents/` in the collection (agents were converted to skills).
- Remind the user: start a new session in the target tool to pick changes
  up; skills of project scope (`.claude/skills/`) are out of scope here and
  keep working natively.
