# Architecture for parallel work

Parallelism is bounded by the most-edited file. Fix the shape before adding executors.

## Find hotspots
`python harness.py hotspots` counts how many open tasks list each file in "Pode editar". Any file in ≥ 3 open tasks, or over ~300 lines and still growing, is a split candidate.

## Split a monolith (one refactor task)
- **Coordinator + components.** The old file keeps only wiring: creates components, connects signals, routes input/events with the same priority, runs the loop. Target ≤ 300 lines.
- **One component per element** that tasks change independently (e.g. subtitle, dialogue, objectives, menus, overlays, bars, crosshair). Each in its own file under a folder named after the old file.
- **Facade.** Every member other code or tests use keeps its name on the coordinator and delegates (functions forward; fields become properties with get/set). Result: no caller and **no test** changes.
- **No sideways calls.** Components never reach into each other; they get a reference/Callable from the coordinator or emit a signal it forwards.
- **Acceptance:** baseline every test that touches the area, then the same failure counts after; `git diff --stat -- tests/` empty; coordinator line count under target; each UI node defined in exactly one component.

## Shared files
Input maps, project settings, registries, licence lists: either owned by one module (tasks that need a change ask it as a dependency) or edited only by appending in a marked section. The dispatcher treats them as conflicts like any file.

## Contracts
A change to a public interface (signal, data schema, function signature used by another module) is its own task, planned by the planner, merged before the tasks that use it. Data schemas shared with content authors follow the same rule.

## Keep it true
After each wave, re-run `hotspots`; update the module map when a component is born. A module whose interface changes every week is too shallow — merge or redesign (see `codebase-design`).
