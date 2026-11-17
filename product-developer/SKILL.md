---
name: product-developer
description: Slice work into small tasks that each ship alone — at most 2 story points, one PR of at most 500 added and 500 removed lines, one deploy. Use when estimating or breaking down a demand, creating or pointing Jira tasks or subtasks, ordering the work of a plan, planning the PRs of a feature, or when a task or PR outgrows these limits. Other skills that estimate, split, or open work items or PRs defer to these limits.
---

# Product Developer

Work ships as **slices**. A slice is one task, one PR and one deploy, small enough that a reviewer reads it in one sitting and a rollback undoes exactly one thing.

## Limits

| Unit | Limit |
| --- | --- |
| Task / subtask | **1 story point** by default, **2 at most**. The ruler is small: work a Fibonacci scale would call 2 is 1 here. A 2 needs a stated reason it cannot split. |
| PR | At most **500 added and 500 removed lines**, lockfiles and generated code excluded. One task, one PR. |
| Deploy | One slice per deploy. A slice that cannot be visible yet ships dark: behind a flag, or on a path nothing calls. |
| Story | One part of the plan (a phase), however many subtasks it takes. No points of its own — only subtasks are pointed, so the burndown does not count twice. |

These limits override any wider scale — Fibonacci up to 13, "split above 5" — found in estimation, breakdown or Jira skills.

## Slicing

1. **Size** each task. Above 2 points, split it. At 2, try to split it.
2. **Cut along a seam** that leaves every piece shippable and reviewable alone:
   - contract before implementation: schema, proto, OpenAPI, index;
   - expand, migrate, contract for data and API changes;
   - behind a flag: wire it, switch it, then remove the old path;
   - one behaviour per PR: happy path, then validation, then protections;
   - the refactor that enables a change ships before the change;
   - a spike is time-boxed, and its output is a decision with estimates, not code.
3. **Order** the slices: work with no dependency comes first, so it starts while blocked work waits.
4. **Give each slice a done-when** a reviewer can observe: a test passing, an endpoint answering, a number measured.

Done when every task has at most 2 points, every planned PR fits the line limit, and every slice deploys alone without breaking the main branch.

## Before opening a PR

Measure with `git diff --shortstat <base>...HEAD`, excluding lockfiles and generated code. Over the limit, split into chained PRs, each based on the previous one, before opening any of them.
