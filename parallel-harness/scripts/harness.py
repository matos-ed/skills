#!/usr/bin/env python3
"""Parallel harness dispatcher (stdlib only).

Usage (from the project root, or pass --root):
  python harness.py status            list tasks, parsed files, dependencies
  python harness.py plan              ready tasks, conflicts and parallel waves
  python harness.py hotspots          files listed by the most open tasks
  python harness.py run [--max N] [--only T-0007,T-0008] [--dry-run]
                                      run ready, non-overlapping tasks in worktrees,
                                      verify, commit and fast-forward into the base branch

Config: .harness/config.json (see modules/setup.md of the parallel-harness skill).
"""
from __future__ import annotations

import argparse
import fnmatch
import json
import os
import re
import shlex
import subprocess
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path

DONE = {"aceita"}
READY = {"pronta"}


# ------------------------------------------------------------------ tasks

@dataclass
class Task:
    id: str
    path: Path
    titulo: str = ""
    status: str = ""
    esforco: str = "medium"
    deps: list[str] = field(default_factory=list)
    files: list[str] = field(default_factory=list)
    tests: list[str] = field(default_factory=list)


def _front(text: str) -> dict[str, str]:
    m = re.match(r"^---\n(.*?)\n---", text, re.S)
    out: dict[str, str] = {}
    if not m:
        return out
    for line in m.group(1).splitlines():
        if ":" in line and not line.startswith(" "):
            k, v = line.split(":", 1)
            out[k.strip()] = v.split("#", 1)[0].strip()
    return out


def parse_task(p: Path, cfg: dict) -> Task:
    text = p.read_text(encoding="utf-8")
    fm = _front(text)
    t = Task(id=fm.get("id", p.stem.split("-")[0] + "-" + p.stem.split("-")[1]), path=p)
    t.titulo = fm.get("titulo", "")
    t.status = fm.get("status", "")
    t.esforco = fm.get("esforco", "medium")
    t.deps = re.findall(r"[A-Z]+-\d+", fm.get("depende_de", ""))
    m = re.search(r"\*\*Pode editar:\*\*(.*)", text)
    if m:
        t.files = [f.strip() for f in re.findall(r"`([^`]+)`", m.group(1)) if "/" in f or "." in f]
    crit = re.search(r"## Critérios de aceite(.*?)(\n## |\Z)", text, re.S)
    if crit:
        t.tests = sorted(set(re.findall(cfg.get("test_pattern", r"tests/([A-Za-z0-9_]+)\.\w+"), crit.group(1))))
    return t


def load_tasks(root: Path, cfg: dict) -> dict[str, Task]:
    d = root / cfg.get("tasks_dir", "docs/tarefas")
    tasks = {}
    for p in sorted(d.glob(cfg.get("task_glob", "T-*.md"))):
        t = parse_task(p, cfg)
        tasks[t.id] = t
    return tasks


def overlap(a: str, b: str) -> bool:
    a, b = a.rstrip("/"), b.rstrip("/")
    if a == b or a.startswith(b + "/") or b.startswith(a + "/"):
        return True
    return fnmatch.fnmatch(a, b) or fnmatch.fnmatch(b, a)


def conflicts(t: Task, others: list[Task]) -> list[str]:
    return [o.id for o in others if any(overlap(x, y) for x in t.files for y in o.files)]


def ready(tasks: dict[str, Task]) -> list[Task]:
    return [t for t in tasks.values() if t.status in READY and all(tasks.get(d) and tasks[d].status in DONE for d in t.deps)]


def waves(tasks: dict[str, Task]) -> list[list[Task]]:
    """Simulate: each wave = greedy set of non-overlapping tasks whose deps are done or in earlier waves."""
    done = {i for i, t in tasks.items() if t.status in DONE}
    pending = [t for t in tasks.values() if t.status in READY]
    out = []
    while pending:
        avail = [t for t in pending if all(d in done for d in t.deps)]
        if not avail:
            break
        wave: list[Task] = []
        for t in avail:
            if not conflicts(t, wave):
                wave.append(t)
        out.append(wave)
        for t in wave:
            done.add(t.id)
            pending.remove(t)
    return out


# ------------------------------------------------------------------ shell

def sh(cmd: str | list, cwd: Path, check=False, timeout=None) -> subprocess.CompletedProcess:
    r = subprocess.run(cmd, cwd=cwd, shell=isinstance(cmd, str), capture_output=True, text=True,
                       encoding="utf-8", errors="replace", timeout=timeout)
    if check and r.returncode != 0:
        raise RuntimeError(f"{cmd}\n{r.stdout}\n{r.stderr}")
    return r


def git(args: str, cwd: Path, check=True) -> str:
    return sh(["git"] + shlex.split(args), cwd, check=check).stdout.strip()


def test_ok(output: str, cfg: dict) -> bool:
    if re.search(cfg.get("test_fail_regex", r"FAIL\b"), output):
        return False
    return bool(re.search(cfg.get("test_pass_regex", r"(?i)\b0 fail"), output))


def scope_ok(changed: list[str], t: Task, cfg: dict, task_rel: str) -> list[str]:
    ign = cfg.get("scope_ignore", [])
    allowed = t.files + [task_rel]
    bad = []
    for f in changed:
        if any(fnmatch.fnmatch(f, g) for g in ign):
            continue
        if not any(overlap(f, a) for a in allowed):
            bad.append(f)
    return bad


# ------------------------------------------------------------------ run

def run(root: Path, cfg: dict, max_n: int, only: set[str], dry: bool) -> int:
    base = cfg.get("base_branch", "main")
    wt_dir = root / cfg.get("worktrees_dir", ".harness/worktrees")
    run_dir = root / ".harness" / "runs" / time.strftime("%Y%m%d-%H%M%S")
    run_dir.mkdir(parents=True, exist_ok=True)
    log = (run_dir / "harness.log").open("a", encoding="utf-8")

    def say(msg: str) -> None:
        line = f"[{time.strftime('%H:%M:%S')}] {msg}"
        print(line, flush=True)
        log.write(line + "\n")
        log.flush()

    if git("rev-parse --abbrev-ref HEAD", root) != base:
        say(f"PARE: o checkout principal não está em {base}")
        return 2
    stopped = 0
    dispatched: set[str] = set()  # a task runs at most once per `run`
    while True:
        tasks = load_tasks(root, cfg)
        cand = [t for t in ready(tasks) if (not only or t.id in only) and t.id not in dispatched]
        batch: list[Task] = []
        for t in cand:
            if len(batch) < max_n and not conflicts(t, batch):
                batch.append(t)
        if not batch:
            say("nada pronto para rodar" if stopped == 0 else f"fim com {stopped} tarefa(s) parada(s)")
            return 0 if stopped == 0 else 3
        say("onda: " + ", ".join(t.id for t in batch))
        if dry:
            return 0
        dispatched.update(t.id for t in batch)
        procs = {}
        for t in batch:
            wt = wt_dir / t.id
            br = f"harness/{t.id}"
            if wt.exists():
                sh(["git", "worktree", "remove", "--force", str(wt)], root)
            sh(["git", "branch", "-D", br], root)
            git(f'worktree add "{wt}" -b {br} {base}', root)
            for c in cfg.get("prepare", []):
                sh(c, wt, timeout=1800)
            rel = t.path.relative_to(root).as_posix()
            cmd = cfg["executor"].format(id=t.id, task_path=rel, effort=cfg.get("effort_map", {}).get(t.esforco, t.esforco),
                                         run_dir=str(run_dir))
            out = (run_dir / f"{t.id}.log").open("w", encoding="utf-8")
            say(f"{t.id}: executor iniciado em {wt}")
            procs[t.id] = (subprocess.Popen(cmd, cwd=wt, shell=True, stdout=out, stderr=subprocess.STDOUT), wt, br, out)
        for tid, (p, wt, br, out) in procs.items():
            p.wait()
            out.close()
            t = parse_task(wt / tasks[tid].path.relative_to(root), cfg)
            t.path = wt / tasks[tid].path.relative_to(root)
            if t.status != "entregue":
                # bring the block back to the main checkout, so the planner answers it there
                # and `ready` no longer picks the task until it is set to `pronta` again
                tasks[tid].path.write_text(t.path.read_text(encoding="utf-8"), encoding="utf-8")
                say(f"{tid}: PAROU (status '{t.status}'); Bloqueios copiados para {tasks[tid].path}")
                stopped += 1
                continue
            for c in cfg.get("prepare", []):
                sh(c, wt, timeout=1800)
            changed = [l[3:].strip().strip('"') for l in sh(["git", "status", "--porcelain", "-uall"], wt).stdout.splitlines()]
            changed = [c.split(" -> ")[-1] for c in changed]
            fora = scope_ok(changed, t, cfg, tasks[tid].path.relative_to(root).as_posix())
            if fora:
                say(f"{tid}: FORA DO ESCOPO {fora}; worktree mantido")
                stopped += 1
                continue
            falhas = []
            for name in t.tests:
                r = sh(cfg["test_command"].format(test=name), wt, timeout=900)
                if not test_ok(r.stdout + r.stderr, cfg):
                    falhas.append(name)
                    (run_dir / f"{tid}.{name}.out").write_text(r.stdout + r.stderr, encoding="utf-8")
            if falhas:
                say(f"{tid}: testes falharam {falhas}; saídas em {run_dir}; worktree mantido")
                stopped += 1
                continue
            txt = t.path.read_text(encoding="utf-8").replace("status: entregue", "status: aceita", 1)
            txt = txt.replace("- Resultado: aceita | devolvida",
                              f"- Resultado: aceita pelo harness ({time.strftime('%Y-%m-%d')}); revisão do planejador em bloco pendente\n- Testes: {', '.join(t.tests)}", 1)
            t.path.write_text(txt, encoding="utf-8")
            # stage only what belongs to the task: in-scope files, plus ignored side files
            # (e.g. .uid/.import) whose source file is in scope; engine noise elsewhere is left out
            task_rel = tasks[tid].path.relative_to(root).as_posix()
            allowed = t.files + [task_rel]
            keep = []
            for f in changed:
                src = re.sub(r"\.(uid|import)$", "", f)
                if any(overlap(f, a) or overlap(src, a) for a in allowed):
                    keep.append(f)
            sh(["git", "add", "--", *keep], wt)
            msg = cfg.get("commit_template", "feat: {titulo} ({id})\n").format(id=tid, titulo=t.titulo, executor_name=cfg.get("executor_name", "executor"))
            if cfg.get("commit_trailer"):
                msg += "\n" + cfg["commit_trailer"]
            sh(["git", "commit", "-q", "-m", msg], wt, check=True)
            # engine-generated side files left untracked (e.g. .import) would block the rebase
            # when the base branch has since committed the same paths; the worktree is disposable
            ign = cfg.get("scope_ignore", [])
            for f in sh(["git", "ls-files", "--others", "--exclude-standard"], wt).stdout.splitlines():
                if any(fnmatch.fnmatch(f, g) for g in ign):
                    (wt / f).unlink(missing_ok=True)
            r = sh(["git", "rebase", base], wt)
            if r.returncode != 0:
                sh(["git", "rebase", "--abort"], wt)
                say(f"{tid}: conflito ao rebasear em {base}; branch {br} mantido")
                stopped += 1
                continue
            r = sh(["git", "merge", "--ff-only", br], root)
            if r.returncode != 0:
                say(f"{tid}: merge ff falhou: {r.stderr.strip()}; branch {br} mantido")
                stopped += 1
                continue
            say(f"{tid}: ACEITA e integrada em {base} ({git('rev-parse --short HEAD', root)})")
            sh(["git", "worktree", "remove", "--force", str(wt)], root)
            sh(["git", "branch", "-d", br], root)
            if cfg.get("auto_push"):
                sh(["git", "push", "-q"], root)


# ------------------------------------------------------------------ main

def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["status", "plan", "hotspots", "run"])
    ap.add_argument("--root", default=".")
    ap.add_argument("--max", type=int, default=0)
    ap.add_argument("--only", default="")
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()
    root = Path(a.root).resolve()
    cfg_p = root / ".harness" / "config.json"
    if not cfg_p.exists():
        print("sem .harness/config.json (ver modules/setup.md)")
        return 1
    cfg = json.loads(cfg_p.read_text(encoding="utf-8"))
    tasks = load_tasks(root, cfg)
    if a.cmd == "status":
        for t in tasks.values():
            print(f"{t.id} [{t.status}] deps={t.deps} files={t.files} tests={t.tests}")
    elif a.cmd == "plan":
        r = ready(tasks)
        print("prontas agora:", ", ".join(t.id for t in r) or "nenhuma")
        for t in r:
            c = conflicts(t, [o for o in r if o is not t])
            if c:
                print(f"  {t.id} conflita com {c}")
        for i, w in enumerate(waves(tasks), 1):
            print(f"onda {i}: " + ", ".join(t.id for t in w))
    elif a.cmd == "hotspots":
        cnt: dict[str, list[str]] = {}
        for t in tasks.values():
            if t.status not in DONE:
                for f in t.files:
                    cnt.setdefault(f, []).append(t.id)
        for f, ids in sorted(cnt.items(), key=lambda x: -len(x[1]))[:15]:
            p = root / f
            n = sum(1 for _ in p.open(encoding="utf-8", errors="replace")) if p.is_file() else 0
            print(f"{len(ids):2d} tarefas  {n:5d} linhas  {f}  {ids}")
    else:
        return run(root, cfg, a.max or cfg.get("max_parallel", 2), {x for x in a.only.split(",") if x}, a.dry_run)
    return 0


if __name__ == "__main__":
    sys.exit(main())
