---
name: pc-cleaner
description: Find and reclaim disk space on a developer machine — large unused files, badly managed caches, orphaned simulators, containers and stray files. Measures first, classifies each target by risk, deletes only what is approved, and can schedule the safe part to run monthly. Use when the disk is full, the user says "limpa o disco", "falta espaço", "limpeza de cache", or asks for a recurring cleanup.
allowed-tools: Read, Grep, Glob, Bash
argument-hint: "[optional: target size to free, or a path to focus on]"
---

# PC Cleaner

Disk space is easy to reclaim and impossible to un-delete. The job is to **measure, classify, then delete only what the user approved** — in that order, every time.

This skill is split by operating system. The rules that hold everywhere live in `modules/common-rules.md`; everything that depends on the OS lives in `modules/<os>.md`.

## When to Use
- The disk is nearly full or the user asks where the space went
- The user asks for a cache / simulator / container / old-files cleanup
- The user asks to schedule a recurring cleanup

## Do Not Use When
- The user wants a single known file or folder removed — just do that, with the usual confirmation
- The goal is app uninstall hygiene on a machine the user does not own

## Workflow

1. **Detect the OS** — `uname -s`. Read `modules/common-rules.md`, then the matching module. No module for this OS: say so, and draft a plan from the common rules only, without running OS-specific commands.

   | `uname -s` | Module |
   |---|---|
   | `Darwin` | `modules/macos.md` |
   | `Linux` | not implemented yet |
   | `MINGW*` / `MSYS*` | not implemented yet |

2. **Measure, read-only** — follow the module's measurement section. Report free space on the volume that actually holds user data before touching anything.
   *Done when* the sum of the top findings explains most of the used space. If the folder totals do not add up, the measurement is wrong or incomplete — find out why before proposing deletions (the module lists the usual causes).

3. **Classify and propose** — put every finding in one of the three tiers from the common rules and show a table: item, size, tier, what happens if it is removed. Do not delete in this step.

4. **Delete what was approved** — tier A items the user already approved, tier B items one by one. Never widen the scope of an approval: "caches" does not cover container volumes.

5. **Verify and report** — free space before and after, what was removed, what was left alone and why. A step that failed or was skipped is reported as such.

6. **Offer scheduling** — if the same cleanup was just done, offer the recurring version from the module's scheduling section. It runs only tier A.

User request: $ARGUMENTS
