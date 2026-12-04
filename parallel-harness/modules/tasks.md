# Writing tasks the dispatcher can run

- **One result, one module.** ≤ 5 files, ≤ ~1 h of execution. If it needs two modules, split it or make a contract task first.
- **Pode editar is the contract.** Exact backticked paths; new files listed too; folders end with `/`. The dispatcher refuses to merge if the diff leaves this set (ignoring `scope_ignore`). "Só a função X" notes are for the reviewer; the dispatcher checks files only.
- **Depends on** every task whose code this one reads or extends (`depende_de: [T-0005]`). Tasks with no dependency between them and disjoint files form a wave.
- **Acceptance commands are runnable.** Each criterion names a test file matching `test_pattern` or a shell command with expected output. At least one new test that fails before the change. Never "looks good".
- **Decisions live in the task.** Write the rules the executor must follow (numbers, names, priorities). The executor never decides design.
- **Blocking is a feature.** When a task contradicts code or another test, the executor stops and writes "Bloqueios". The planner answers below it in "**Resposta do planejador (date):**", widens "Pode editar" if needed, sets `status: pronta` and re-runs. Keep the history in the file.
- **Visual/audio results** end in a capture or file for the user; the executor does not judge beauty.

## Planner review
Batch review after a wave: `git log --stat <base>..`, read diffs of the merged tasks, re-run the cross-module tests. A bad merge is fixed by a new task, not by rewriting history.
