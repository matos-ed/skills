# Heavy-command queue

Several sessions and their subagents share one computer, and none sees what the others opened. Past a point, one more heavy command slows down all of them: with 11 Godot processes and 0.3 GB of free memory, waits meant to take 3 minutes took more than 8, and subagents spent 82% of their working time waiting for commands (measured 2026-12-25). `scripts/fila.py` is one queue for the whole machine. The same tests and recordings run; only how many run together changes.

```bash
F="python <skill>/scripts/fila.py"
$F --timeout 180 -- godot --headless --path . --script res://tests/x.gd
$F --exclusivo -- python measure_fps.py      # waits for the queue to empty, then runs alone
$F lote --curtos --timeout 600 --itens f5_hud f2_etapas save_carga -- godot --headless --fixed-fps 60 --path . --script res://tests/{}.gd
$F estado                                    # who runs, who waits, the current limit and why
```

Output and exit code are the command's own; the queue writes to stderr, with the prefix `fila:`.

## Which commands

- **Queue:** game engine, video encoding, full test suites, builds, model import.
- **`--exclusivo`:** any measurement of fps, frame time or duration, and video captured in real time (screen recording). Other work on the machine changes the result. A video rendered with a fixed step (Godot `--write-movie` with `--fixed-fps`) takes longer with neighbours but comes out the same, so it goes in an ordinary slot; the exception is a scene that reads the real clock (`Time.get_ticks_msec`). It waits for the running commands and nobody overtakes it, so keep it short and do not use it for ordinary tests. Ask for it on the outermost `fila.py`: inside an ordinary slot, which has neighbours, `--exclusivo` refuses to run (exit 2).
- **Not in the queue:** `grep`, `git`, a single quick test, and anything that never ends (dev server, watcher), which would hold its slot forever.

## Rules

- **Start it in the background** (`run_in_background`) and let its end wake you. No `sleep` loops: each one holds a turn open, and under load a 3-minute `sleep` outlives the 5-minute cache of a subagent.
- **The time limit goes in `--timeout`**, which counts only the command (exit 124). `timeout 120 python fila.py ...` would also count the wait and kill a command that never started. For the same reason, do not put `fila.py` inside the harness's `test_command`: `test_timeout` would count the wait. Queue the whole call instead: `$F -- python <skill>/scripts/harness.py verificar T-0001`.
- **Several tests: `lote`, never a script with a loop.** A script that runs 14 tests holds its slot until the last one; on 2026-12-25, 10 of about 100 commands were such batches and used 48% of the slot time. `lote` runs one command per item (`{}` is the item), each with its own ticket, so whoever waits gets in between two items. Call it directly, not inside another `fila.py`. The batch itself may finish later, because it queues again for each item; `--juntos 2` uses two slots when the tests are independent (no shared save, report or output file). Steps that depend on each other (apply a patch, then import) stay in one queued command, before the batch.
- A `fila.py` inside a queued command runs at once, without a second slot.
- Pipes and shell syntax need a shell: `$F --tipo godot -- bash -c "... | ..."`.
- `--max-espera <min>` gives up with exit 75, without running the command.

## Which tests, and when

Measured on 2026-12-25 in one game project: tests over 3 minutes were 1 in 5 runs and about 77% of the test time, and half of the rounds included one, often after a small change. So:

The selection is the test of the change plus **every test, short or long,** that covers the files touched. Take it from the project's own selector when it has one (tests by diff), not from the list of the last round.

1. **While changing code:** the selection with `lote --curtos`, which runs its short part and lists the long ones.
2. **At delivery, once:** the same selection without `--curtos`. A delivery with a covering long test not run is not finished.
3. **At integration of a batch of tasks:** the long tests of every area touched, once for the batch.

A test whose covered files did not change since it last passed does not run again. A change in a long test's own subject (the save system, for `save_*`) runs it earlier: it is the test of the change.

`lote` runs the short ones first, from the fastest. If one fails, the long ones do not run (`--tudo` runs them anyway). Whatever did not run is listed as `NAO RODOU`; it is not a pass, and the delivery says so. With `--curtos` and only long tests, nothing runs and the exit code is 75. Long means a median over 180 s (`longo_s`) in the queue's records of that same command when it passed (quick failures do not make it short), or a name in `--longos`, needed until there is a record. `--falha <regex>` also counts text in the output as failure (Godot can exit 0 after `SCRIPT ERROR`). Fps and time measurements stay out of the batch: they need `--exclusivo`, one by one.

## How many run together

It starts at 3 and follows the median. Each finished command records how long it took and how many ran beside it. For the same command (same arguments, same exit code) seen with *n* and with *n+1* together, the queue takes the median of the slowdown: the extra slot stays only if it finishes at least 5% more work per minute (going from 3 to 4 pays while the median time grows less than ~27%). A run stopped by `--timeout` is not a time; a command that used to finish with *n* and mostly times out with *n+1* counts against the extra slot. It needs 4 different commands seen at both levels; until then the base holds. A slot above the limit is tried only when nothing is known about it, the processor is under 60% and memory is ample. Records expire after 14 days.

Why 3: in 364 Godot and recording commands of one project over 6 days, running two together did not slow the same command (x0.99, 24 commands in common), nor did three (x0.83, 8 in common). For four there were too few to say. Take it as a starting point: only foreground calls were counted, so the real number running together was sometimes higher; the queue's own records replace it.

Apart from the first command, nobody enters without free memory for the median peak of its kind plus 300 MB. If something outside the queue fills the memory, the queue goes down to one at a time instead of making it worse.

State lives in `~/.parallel-harness/fila/` (commands are stored as a hash, never as text). To change the numbers, write `config.json` there: `{"base": 3, "teto": 6, "folga_mb": 300, "memoria_mb": 400, "minimo": 1, "longo_s": 180}`. `minimo` is the choice of the person who owns the machine: the median never goes below it (memory still does). Do not set it on your own; `estado` keeps showing the medians, so say when they disagree with it.

## Limits

- It only sees what goes through it. A session that calls the engine directly still weighs on everyone; `--exclusivo` warns when the processor is over 30% busy at the start, but does not stop.
- If the queue process is killed, its command dies with it on Windows. On Linux and macOS a `kill -9` of the queue frees the slot but leaves the command running.
- Without a memory reading (macOS), only the number of slots applies, and no extra slot is tried.
