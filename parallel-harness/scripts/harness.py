#!/usr/bin/env python3
"""Parallel harness dispatcher (stdlib only).

Usage (from the project root, or pass --root):
  python harness.py status            list tasks, parsed files, dependencies
  python harness.py plan              ready tasks, conflicts and parallel waves
  python harness.py hotspots          files listed by the most open tasks
  python harness.py run [--max N] [--only T-0007,T-0008] [--dry-run]
                                      run ready, non-overlapping tasks in worktrees,
                                      verify, commit and fast-forward into the base branch

Ledger and sessions (the live ledger is .harness/ledger-vivo.jsonl in the main checkout,
shared by every worktree; the versioned one is cfg["ledger"]):
  python harness.py log T-0007 <evento> "<nota>" [--sessao nome]
                                      evento: pegar progresso portao bloqueio entregue
                                      aceita devolvida nota
  python harness.py brief T-0007 [--sessao nome]   start message for a session
  python harness.py verificar T-0007 [--aceitar] [--sem-prepare]
                                      rerun the criteria tests and the scope check
  python harness.py fechar T-0007 [--custo "turnos=N contexto=K creditos=C"]
                                      copy the task's live events into the versioned ledger
  python harness.py quadro [--html]   open tasks by state, owner, last event, orphan files
  python harness.py decisoes [--json] everything waiting for the user
  python harness.py proxima           what to do next with each open task
  python harness.py retro             cost and outcome by task type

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
    tipo: str = ""
    executor: str = ""
    portao: str = ""
    esforco: str = "medium"
    deps: list[str] = field(default_factory=list)
    files: list[str] = field(default_factory=list)
    tests: list[str] = field(default_factory=list)
    # `cmd` → espera: `texto`: (comando, teste ou "", texto esperado)
    checks: list[tuple[str, str, str]] = field(default_factory=list)
    manual: list[str] = field(default_factory=list)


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
    t.tipo = fm.get("tipo", "")
    t.executor = fm.get("executor", "")
    t.portao = fm.get("portao", "").strip("—- ")
    t.esforco = fm.get("esforco", "medium")
    t.deps = re.findall(r"[A-Z]+-\d+", fm.get("depende_de", ""))
    m = re.search(r"\*\*Pode editar:\*\*(.*)", text)
    if m:
        t.files = [f.strip() for f in re.findall(r"`([^`]+)`", m.group(1)) if "/" in f or "." in f]
    crit = re.search(r"## Critérios de aceite(.*?)(\n## |\Z)", text, re.S)
    if crit:
        pat = cfg.get("test_pattern", r"tests/([A-Za-z0-9_]+)\.\w+")
        todos = set(re.findall(pat, crit.group(1)))
        com_espera: set[str] = set()
        for linha in _linhas_criterio(crit.group(1)):
            m = ESPERA_RE.match(linha)
            if m:
                cmd, esp = m.group(1).strip(), m.group(2)
                tm = re.search(pat, cmd)
                teste = tm.group(1) if tm else ""
                t.checks.append((cmd, teste, esp))
                if teste:
                    com_espera.add(teste)
            elif not re.search(pat, linha):
                t.manual.append(linha)
        # a test with an explicit `espera:` is judged by that text, not by "0 falhas"
        t.tests = sorted(todos - com_espera)
    return t


# `` `comando` → espera: `texto` `` right after the checkbox; prose before the arrow makes it manual
ESPERA_RE = re.compile(r"^`+([^`]+?)`+\s*(?:→|->)\s*espera:\s*`+([^`]+?)`+")


def _linhas_criterio(bloco: str) -> list[str]:
    out = []
    for l in bloco.splitlines():
        m = re.match(r"\s*- \[[ xX]\]\s*(.*)", l)
        if m:
            out.append(m.group(1).strip())
    return out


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


def ready(tasks: dict[str, Task], cfg: dict | None = None) -> list[Task]:
    """Ready to dispatch: status pronta, deps accepted and, when cfg names a dispatch executor, owned by it."""
    ex = (cfg or {}).get("dispatch_executor", "")
    return [t for t in tasks.values() if t.status in READY and all(tasks.get(d) and tasks[d].status in DONE for d in t.deps)
            and (not ex or not t.executor or t.executor.lower().startswith(ex))]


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
    p = subprocess.Popen(cmd, cwd=cwd, shell=isinstance(cmd, str), stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                         text=True, encoding="utf-8", errors="replace")
    try:
        out, err = p.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        # the shell dies with p.kill(), its children (Godot) do not: kill the tree
        if os.name == "nt":
            subprocess.run(["taskkill", "/T", "/F", "/PID", str(p.pid)], capture_output=True)
        else:
            p.kill()
        p.communicate()
        raise
    r = subprocess.CompletedProcess(cmd, p.returncode, out, err)
    if check and r.returncode != 0:
        raise RuntimeError(f"{cmd}\n{r.stdout}\n{r.stderr}")
    return r


def git(args: str, cwd: Path, check=True) -> str:
    return sh(["git"] + shlex.split(args), cwd, check=check).stdout.strip()


def test_ok(output: str, cfg: dict) -> bool:
    if re.search(cfg.get("test_fail_regex", r"FAIL\b"), output):
        return False
    return bool(re.search(cfg.get("test_pass_regex", r"(?i)\b0 fail"), output))


def _expande(cmd: str, cfg: dict | None = None) -> str:
    cmd = re.sub(r"(^|\s)~(?=/)", lambda m: m.group(1) + Path.home().as_posix(), cmd)
    # `$G` in a task file is the Godot executable: cfg["godot"], else the first word of test_command
    g = (cfg or {}).get("godot") or (cfg or {}).get("test_command", "").split(" ")[0]
    return re.sub(r"\$G\b", lambda m: g, cmd) if g else cmd


def rodar_criterios(t: Task, cwd: Path, cfg: dict, out_dir: Path | None, say=print) -> list[str]:
    """Run the task's tests ("0 falhas") and its `→ espera:` checks; return the names that failed."""
    falhas = []

    def um(nome: str, cmd: str, esp: str | None) -> None:
        say(f"  {nome} ...")
        try:
            r = sh(cmd, cwd, timeout=cfg.get("test_timeout", 900))
            saida = r.stdout + r.stderr
        except subprocess.TimeoutExpired:
            saida = "TIMEOUT"
        ok = (esp in saida and "TIMEOUT" != saida) if esp is not None else test_ok(saida, cfg)
        say(f"  {nome}: {'ok' if ok else 'FALHOU'}" + (f" (espera: {esp})" if esp is not None else ""))
        if not ok:
            falhas.append(nome)
            if out_dir:
                out_dir.mkdir(parents=True, exist_ok=True)
                (out_dir / f"{t.id}.{re.sub(r'[^A-Za-z0-9_.-]', '_', nome)[:60]}.out").write_text(saida, encoding="utf-8")

    for name in t.tests:
        um(name, cfg["test_command"].format(test=name), None)
    for i, (cmd, teste, esp) in enumerate(t.checks, 1):
        # a Godot test runs through the configured test_command; anything else runs as written
        c = cfg["test_command"].format(test=teste) if teste else _expande(cmd, cfg)
        um(teste or f"criterio{i}", c, esp)
    return falhas


def relatorio(f: str, cfg: dict) -> bool:
    """A versioned report that tests rewrite (`relatorios_gerados`): it goes in the task's commit."""
    return any(fnmatch.fnmatch(f, g) for g in cfg.get("relatorios_gerados", []))


def scope_ok(changed: list[str], t: Task, cfg: dict, task_rel: str) -> list[str]:
    ign = cfg.get("scope_ignore", []) + cfg.get("relatorios_gerados", [])
    allowed = t.files + [task_rel]
    bad = []
    for f in changed:
        if any(fnmatch.fnmatch(f, g) for g in ign):
            continue
        if not any(overlap(f, a) for a in allowed):
            bad.append(f)
    return bad


# ------------------------------------------------------------------ run

def run(root: Path, cfg: dict, max_n: int, only: set[str], dry: bool, esperar_cota: bool = False) -> int:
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
        ate = cota_ativa(read_events(root, cfg))
        if ate and not dry:
            if not esperar_cota:
                say(f"Codex sem cota até {ate}; nada despachado (use --esperar-cota para esperar)")
                return 4
            falta = _quando(agora(), ate) - time.time() + 60
            say(f"Codex sem cota até {ate}; esperando {falta / 60:.0f} min")
            time.sleep(max(falta, 0))
            continue
        tasks = load_tasks(root, cfg)
        # the ledger wins over the file status: a task waiting at a human gate, owned by a session
        # or blocked is not dispatched again even if its file still says `pronta`
        est = estados(tasks, read_events(root, cfg), cfg)
        cand = [t for t in ready(tasks, cfg) if (not only or t.id in only) and t.id not in dispatched
                and est[t.id]["estado"] in ("fila", "devolvida")]
        if only:
            for tid in sorted(only - {t.id for t in cand} - dispatched):
                if tid in est and est[tid]["estado"] not in ("fila", "devolvida"):
                    say(f"{tid}: não despachada (estado no ledger: {est[tid]['estado']})")
        batch: list[Task] = []
        for t in cand:
            if len(batch) < max_n and not conflicts(t, batch):
                probs = problemas_ficha(root, cfg, t)
                if probs:
                    # a broken task file wastes an executor; the planner fixes it and runs again
                    for p in probs:
                        say(f"checar: {p}")
                    say(f"{t.id}: não despachada (checar: {len(probs)} problemas)")
                    dispatched.add(t.id)
                    stopped += 1
                    continue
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
            # `executor: codex gpt-6.3-astra` in the task picks the model; cfg["modelo_padrao"] otherwise
            partes = t.executor.split()
            model = partes[1] if len(partes) > 1 and partes[0].lower() == cfg.get("dispatch_executor", "codex") else cfg.get("modelo_padrao", "")
            cmd = cfg["executor"].format(id=t.id, task_path=rel, effort=cfg.get("effort_map", {}).get(t.esforco, t.esforco),
                                         run_dir=str(run_dir), model=model)
            out = (run_dir / f"{t.id}.log").open("w", encoding="utf-8")
            say(f"{t.id}: executor iniciado em {wt}")
            log_event(root, cfg, t.id, "pegar", cfg.get("executor_name", "executor"), "despachada pelo harness")
            procs[t.id] = (subprocess.Popen(cmd, cwd=wt, shell=True, stdout=out, stderr=subprocess.STDOUT), wt, br, out)
        for tid, (p, wt, br, out) in procs.items():
            p.wait()
            out.close()
            ate = cota_no_log((run_dir / f"{tid}.log").read_text(encoding="utf-8", errors="replace"), cfg)
            if ate:
                # not the task's fault: back to the queue, worktree dropped, no Bloqueios copied
                sh(["git", "worktree", "remove", "--force", str(wt)], root)
                sh(["git", "branch", "-D", br], root)
                log_event(root, cfg, tid, "devolvida", "harness", f"{COTA_NOTA}{ate}; volta à fila sem contar como falha")
                say(f"{tid}: {COTA_NOTA}{ate}; devolvida à fila")
                dispatched.discard(tid)
                continue
            t = parse_task(wt / tasks[tid].path.relative_to(root), cfg)
            t.path = wt / tasks[tid].path.relative_to(root)
            if t.status != "entregue":
                # bring the block back to the main checkout, so the planner answers it there
                # and `ready` no longer picks the task until it is set to `pronta` again
                tasks[tid].path.write_text(t.path.read_text(encoding="utf-8"), encoding="utf-8")
                say(f"{tid}: PAROU (status '{t.status}'); Bloqueios copiados para {tasks[tid].path}")
                log_event(root, cfg, tid, "bloqueio", "harness", f"executor parou com status '{t.status}'; ver Bloqueios na tarefa")
                stopped += 1
                continue
            if not integrar_worktree(root, cfg, tasks[tid].path, t, wt, br, say, run_dir):
                stopped += 1


def integrar_worktree(root: Path, cfg: dict, main_task_path: Path, t: Task, wt: Path, br: str, say, run_dir: Path) -> bool:
    """Re-verify a delivered task in its worktree and, if green, commit it there, rebase and fast-forward."""
    base = cfg.get("base_branch", "main")
    tid = t.id
    for c in cfg.get("prepare", []):
        sh(c, wt, timeout=1800)
    restore_generated(wt, cfg)
    changed = [l[3:].strip().strip('"') for l in sh(["git", "status", "--porcelain", "-uall"], wt).stdout.splitlines()]
    changed = [c.split(" -> ")[-1] for c in changed]
    # sessions and executors close their task in the versioned ledger and may append to the
    # shared registries; those are always in scope (merge=union keeps parallel appends)
    comuns = cfg.get("shared_append", []) + [cfg.get("ledger", "docs/tarefas/ledger.md")]
    task_rel = main_task_path.relative_to(root).as_posix()
    tmp = Task(id=tid, path=t.path, files=t.files + comuns)
    fora = scope_ok(changed, tmp, cfg, task_rel)
    if fora:
        say(f"{tid}: FORA DO ESCOPO {fora}; worktree mantido")
        log_event(root, cfg, tid, "bloqueio", "harness", f"fora do escopo {fora}; worktree mantido")
        return False
    falhas = rodar_criterios(t, wt, cfg, run_dir, say=lambda m: None)
    restore_generated(wt, cfg)
    n = len(t.tests) + len(t.checks)
    if falhas:
        say(f"{tid}: testes falharam {falhas}; saídas em {run_dir}; worktree mantido")
        log_event(root, cfg, tid, "verificado", "—", f"falhou: testes {falhas} fora []")
        return False
    log_event(root, cfg, tid, "verificado", "—", f"ok ({n} testes)")
    txt = t.path.read_text(encoding="utf-8")
    txt = re.sub(r"(?m)^status: .*$", "status: aceita", txt, count=1)
    txt = txt.replace("- Resultado: aceita | devolvida",
                      f"- Resultado: aceita pelo harness ({time.strftime('%Y-%m-%d')}); revisão do planejador em bloco pendente\n- Testes: {', '.join(t.tests)}", 1)
    t.path.write_text(txt, encoding="utf-8")
    # stage only what belongs to the task: in-scope files, plus ignored side files
    # (e.g. .uid/.import) whose source file is in scope; engine noise elsewhere is left out
    allowed = tmp.files + [task_rel]
    keep = []
    for f in changed + [task_rel]:
        src = re.sub(r"\.(uid|import)$", "", f)
        if f not in keep and any(overlap(f, a) or overlap(src, a) for a in allowed):
            keep.append(f)
    # reports the criteria just rewrote describe the code being committed: keep them (T-0137)
    depois = [l[3:].strip().strip('"').split(" -> ")[-1] for l in sh(["git", "status", "--porcelain", "-uall"], wt).stdout.splitlines()]
    keep += [f for f in depois if relatorio(f, cfg) and f not in keep]
    sh(["git", "add", "--", *keep], wt)
    msg = cfg.get("commit_template", "feat: {titulo} ({id})\n").format(id=tid, titulo=t.titulo, executor_name=cfg.get("executor_name", "executor"))
    if cfg.get("commit_trailer"):
        msg += "\n" + cfg["commit_trailer"]
    sh(["git", "commit", "-q", "-m", msg], wt, check=True)
    return juntar(root, cfg, tid, wt, br, base, task_rel, say)


def juntar(root: Path, cfg: dict, tid: str, wt: Path, br: str, base: str, task_rel: str, say) -> bool:
    """Rebase the task's committed branch on base and fast-forward base to it. Safe to re-run."""
    # leftovers the task did not own (engine noise: imports, uids, regenerated files) would block
    # the rebase; the task is committed, and this worktree is removed after the merge
    sh(["git", "reset", "-q", "--hard", "HEAD"], wt)
    sh(["git", "clean", "-fdq"], wt)
    # the run copies Bloqueios into the main checkout's task file; the branch's copy supersedes it
    if sh(["git", "diff", "--quiet", "--", task_rel], root).returncode != 0:
        sh(["git", "checkout", "--", task_rel], root)
    r = sh(["git", "rebase", base], wt)
    if r.returncode != 0:
        sh(["git", "rebase", "--abort"], wt)
        say(f"{tid}: conflito ao rebasear em {base}; branch {br} mantido")
        log_event(root, cfg, tid, "bloqueio", "harness", f"conflito ao rebasear em {base}; branch {br} mantido")
        return False
    r = sh(["git", "merge", "--ff-only", br], root)
    if r.returncode != 0:
        say(f"{tid}: merge ff falhou: {r.stderr.strip()}; branch {br} mantido")
        log_event(root, cfg, tid, "bloqueio", "harness", f"merge ff falhou; branch {br} mantido")
        return False
    head = git("rev-parse --short HEAD", root)
    say(f"{tid}: ACEITA e integrada em {base} ({head})")
    log_event(root, cfg, tid, "aceita", "harness", f"commit {head}; revisão do planejador em bloco")
    sh(["git", "worktree", "remove", "--force", str(wt)], root)
    sh(["git", "branch", "-d", br], root)
    if cfg.get("auto_push"):
        sh(["git", "push", "-q"], root)
    return True


def cmd_integrar(root: Path, cfg: dict, tasks: dict, tid: str) -> int:
    """Integrate a delivered task whose worktree the run kept (scope or test stop), without re-dispatching."""
    if tid not in tasks:
        print(f"{tid} não existe")
        return 1
    wt = root / cfg.get("worktrees_dir", ".harness/worktrees") / tid
    if not wt.exists():
        print(f"{tid}: sem worktree em {wt}")
        return 1
    rel = tasks[tid].path.relative_to(root)
    t = parse_task(wt / rel, cfg)
    t.path = wt / rel
    say = lambda m: print(f"[{time.strftime('%H:%M:%S')}] {m}", flush=True)
    base = cfg.get("base_branch", "main")
    br = f"harness/{tid}"
    if t.status == "aceita" and git(f"rev-list --count {base}..{br}", root) not in ("", "0"):
        # an earlier integrar committed the task but the merge failed: only the merge is left
        say(f"{tid}: já commitada no branch; refazendo só o merge")
        return 0 if juntar(root, cfg, tid, wt, br, base, str(rel).replace("\\", "/"), say) else 1
    if t.status != "entregue":
        print(f"{tid}: status no worktree é '{t.status}', não 'entregue'")
        return 1
    run_dir = root / ".harness" / "runs" / time.strftime("%Y%m%d-%H%M%S")
    run_dir.mkdir(parents=True, exist_ok=True)
    return 0 if integrar_worktree(root, cfg, tasks[tid].path, t, wt, f"harness/{tid}", say, run_dir) else 1


# ------------------------------------------------------------------ ledger

EVENTOS = {"pegar", "progresso", "portao", "bloqueio", "entregue", "aceita", "devolvida", "nota", "custo", "verificado"}
ESTADO_EV = {"pegar", "progresso", "portao", "bloqueio", "entregue", "aceita", "devolvida"}
LINHA_MD = re.compile(r"^- (\d{4}-\d\d-\d\d \d\d:\d\d) · (\S+) · (\S+) · (.*?) · (.*)$")


def main_root(root: Path) -> Path:
    """The main checkout, also when running inside a worktree: the live ledger lives there."""
    r = sh(["git", "rev-parse", "--path-format=absolute", "--git-common-dir"], root)
    if r.returncode != 0:
        return root
    return Path(r.stdout.strip()).parent


def live_path(root: Path, cfg: dict) -> Path:
    return main_root(root) / cfg.get("ledger_live", ".harness/ledger-vivo.jsonl")


def md_path(root: Path, cfg: dict) -> Path:
    return root / cfg.get("ledger", "docs/tarefas/ledger.md")


def agora() -> str:
    return time.strftime("%Y-%m-%d %H:%M")


# ------------------------------------------------------------------ Codex quota (T-0143)

COTA_NOTA = "cota Codex até "


def cota_no_log(texto: str, cfg: dict) -> str | None:
    """HH:MM when the executor's log shows the usage-limit message (+3 h if it gives no time); None otherwise."""
    if not re.search(cfg.get("cota_regex", r"(?i)hit your usage limit"), texto):
        return None
    m = re.search(r"(?i)try again at (\d{1,2}):(\d{2})\s*([AP]M)?", texto)
    if not m:
        return time.strftime("%H:%M", time.localtime(time.time() + 3 * 3600))
    h, mi, ap = int(m.group(1)), int(m.group(2)), (m.group(3) or "").upper()
    if ap == "PM" and h != 12:
        h += 12
    if ap == "AM" and h == 12:
        h = 0
    return f"{h:02d}:{mi:02d}"


def _quando(ts: str, hhmm: str) -> float:
    """Epoch of HH:MM at or after the event time `ts` (next day if the hour already passed)."""
    base = time.mktime(time.strptime(ts, "%Y-%m-%d %H:%M"))
    alvo = time.mktime(time.strptime(ts[:10] + " " + hhmm, "%Y-%m-%d %H:%M"))
    return alvo + 86400 if alvo < base - 60 else alvo


def cota_ativa(evs: list[dict]) -> str | None:
    """'HH:MM' of the latest quota note while it is still in the future."""
    for e in reversed(evs):
        n = e.get("nota", "")
        if n.startswith(COTA_NOTA):
            hhmm = n[len(COTA_NOTA):len(COTA_NOTA) + 5]
            try:
                return hhmm if _quando(e["ts"], hhmm) > time.time() else None
            except ValueError:
                return None
    return None


def _limpa(s: str) -> str:
    return " ".join((s or "").split())


def log_event(root: Path, cfg: dict, task: str, evento: str, sessao: str, nota: str) -> dict:
    ev = {"ts": agora(), "task": task, "evento": evento, "sessao": _limpa(sessao) or "—", "nota": _limpa(nota)}
    p = live_path(root, cfg)
    p.parent.mkdir(parents=True, exist_ok=True)
    with p.open("a", encoding="utf-8") as f:
        f.write(json.dumps(ev, ensure_ascii=False) + "\n")
    if cfg.get("quadro_auto"):
        try:
            quadro_html(main_root(root), cfg)
        except Exception as e:  # the board is a convenience, the event is already saved
            print(f"(quadro não regerado: {e})", file=sys.stderr)
    return ev


def md_line(ev: dict) -> str:
    return f"- {ev['ts']} · {ev['task']} · {ev['evento']} · {ev.get('sessao') or '—'} · {ev.get('nota', '')}"


def read_events(root: Path, cfg: dict) -> list[dict]:
    """Versioned ledger + live ledger in time order (stable).

    `fechar` copies live events into the versioned file, so the same event shows up in both:
    an event counts as many times as it appears in the source that has it most often.
    """
    fontes: list[list[dict]] = []
    for p in {md_path(root, cfg), md_path(main_root(root), cfg)}:
        if p.exists():
            fontes.append([dict(zip(("ts", "task", "evento", "sessao", "nota"), m.groups()))
                           for m in map(LINHA_MD.match, p.read_text(encoding="utf-8").splitlines()) if m])
    lp = live_path(root, cfg)
    if lp.exists():
        vivo = []
        for line in lp.read_text(encoding="utf-8").splitlines():
            try:
                ev = json.loads(line)
            except json.JSONDecodeError:
                continue
            ev["sessao"] = _limpa(ev.get("sessao", "")) or "—"
            ev["nota"] = _limpa(ev.get("nota", ""))
            vivo.append(ev)
        fontes.append(vivo)
    chave = lambda e: (e["ts"], e["task"], e["evento"], e.get("sessao", ""), e.get("nota", ""))
    vezes: dict[tuple, int] = {}
    primeiro: dict[tuple, dict] = {}
    for f in fontes:
        cont: dict[tuple, int] = {}
        for e in f:
            k = chave(e)
            cont[k] = cont.get(k, 0) + 1
            primeiro.setdefault(k, e)
        for k, n in cont.items():
            vezes[k] = max(vezes.get(k, 0), n)
    out = [primeiro[k] for k in primeiro for _ in range(vezes[k])]
    out.sort(key=lambda e: e["ts"])
    return out


def _horas(ts: str) -> float:
    try:
        return (time.time() - time.mktime(time.strptime(ts, "%Y-%m-%d %H:%M"))) / 3600
    except ValueError:
        return 0.0


def estados(tasks: dict[str, Task], evs: list[dict], cfg: dict) -> dict[str, dict]:
    """Effective state of each task from its file status plus its last ledger event.

    aceita | esperando (gate H*, waits for the user) | rodando (owner) | bloqueada | entregue
    | devolvida | fila (ready, nobody on it) | segurada (deps not accepted)
    """
    ttl = cfg.get("piloto", {}).get("dono_ttl_horas", 3)
    ult: dict[str, dict] = {}
    ult_any: dict[str, dict] = {}
    for e in evs:
        ult_any[e["task"]] = e
        if e["evento"] in ESTADO_EV:
            ult[e["task"]] = e
    out: dict[str, dict] = {}
    for t in tasks.values():
        e = ult.get(t.id)
        st, dono = "fila", ""
        if t.status in DONE or (e and e["evento"] == "aceita"):
            st = "aceita"
        elif e:
            ev = e["evento"]
            if ev == "portao":
                gate = re.match(r"\s*(H\d)\b", e["nota"])
                st = "esperando" if gate and not re.search(r"(?i)aprovad|aceit", e["nota"]) else "fila"
            elif ev == "bloqueio":
                st = "bloqueada"
            elif ev == "entregue":
                st = "entregue"
            elif ev == "devolvida":
                st = "devolvida"
            elif ev in ("pegar", "progresso"):
                if _horas(e["ts"]) < ttl:
                    st, dono = "rodando", e["sessao"]
        elif t.status == "em execução":
            st = "rodando"
        elif t.status == "entregue":
            st = "entregue"
        out[t.id] = {"estado": st, "dono": dono, "ultimo": ult_any.get(t.id), "evento": e}
    for t in tasks.values():
        if out[t.id]["estado"] in ("fila", "devolvida"):
            falta = [d for d in t.deps if out.get(d, {}).get("estado") != "aceita"]
            if falta:
                out[t.id]["estado"] = "segurada"
                out[t.id]["falta"] = falta
    return out


def _arquivos_citados(txt: str) -> list[str]:
    cand = re.findall(r"`([^`]+)`", txt) + re.findall(r"(?<![\w/])((?:docs|content|game|tests|tools)/[^\s,;()`]+)", txt)
    return sorted({c.rstrip(".") for c in cand if "/" in c})


# ------------------------------------------------------------------ commands

def cmd_log(root: Path, cfg: dict, tasks: dict, tid: str, evento: str, nota: str, sessao: str) -> int:
    if evento not in EVENTOS - {"custo", "verificado"}:
        print(f"evento inválido: {evento} (use {sorted(EVENTOS - {'custo', 'verificado'})})")
        return 1
    if tid not in tasks and tid != "-":
        print(f"{tid} não existe em {cfg.get('tasks_dir')}")
        return 1
    ev = log_event(root, cfg, tid, evento, sessao or os.environ.get("HARNESS_SESSAO", ""), nota)
    print(md_line(ev))
    return 0


def changed_since_base(root: Path, cfg: dict) -> list[str]:
    base = cfg.get("base_branch", "main")
    files: set[str] = set()
    head = git("rev-parse --abbrev-ref HEAD", root, check=False)
    if head != base:
        files.update(x for x in git(f"diff --name-only {base}...HEAD", root, check=False).splitlines() if x)
    for l in sh(["git", "status", "--porcelain", "-uall"], root).stdout.splitlines():
        files.add(l[3:].strip().strip('"').split(" -> ")[-1])
    return sorted(files)


def restore_generated(root: Path, cfg: dict) -> None:
    for f in cfg.get("restore_generated", []):
        if (root / f).exists():
            sh(["git", "checkout", "--", f], root)


def cmd_verificar(root: Path, cfg: dict, tasks: dict, tid: str, aceitar: bool, prepare: bool, sessao: str,
                  dry: bool = False) -> int:
    t = tasks.get(tid)
    if not t:
        print(f"{tid} não existe")
        return 1
    if dry:  # run the criteria only: no scope, no ledger, no acceptance
        falhas = rodar_criterios(t, root, cfg, None)
        restore_generated(root, cfg)
        for m in t.manual:
            print(f"  conferir à mão: {m[:110]}")
        print(f"{tid}: {'ok' if not falhas else 'falhou: ' + str(falhas)} (dry-run, nada registrado)")
        return 1 if falhas else 0
    if prepare:
        for c in cfg.get("prepare", []):
            sh(c, root, timeout=1800)
    restore_generated(root, cfg)
    rel = t.path.relative_to(root).as_posix()
    tmp = Task(id=t.id, path=t.path, files=t.files + cfg.get("shared_append", []) + [cfg.get("ledger", "docs/tarefas/ledger.md")])
    fora = scope_ok(changed_since_base(root, cfg), tmp, cfg, rel)
    falhas = rodar_criterios(t, root, cfg, root / ".harness" / "runs" / "verificar", say=lambda m: print(m, flush=True))
    restore_generated(root, cfg)
    for m in t.manual:
        print(f"  conferir à mão: {m[:110]}")
    if not falhas and not fora:
        nota = f"ok ({len(t.tests) + len(t.checks)} testes)"
    else:
        nota = f"falhou: testes {falhas} fora {fora}"
    log_event(root, cfg, tid, "verificado", "—", nota)
    print(f"{tid}: {nota}")
    if falhas:
        print(f"  saídas em .harness/runs/verificar/{tid}.<teste>.out")
    if not t.tests and not t.checks:
        print("  aviso: nenhum teste nos critérios; só o escopo foi conferido")
    if falhas or fora:
        return 1
    if aceitar:
        txt = t.path.read_text(encoding="utf-8")
        txt = re.sub(r"(?m)^status: .*$", "status: aceita", txt, count=1)
        txt = txt.replace("- Resultado: aceita | devolvida", f"- Resultado: aceita ({time.strftime('%Y-%m-%d')})", 1)
        t.path.write_text(txt, encoding="utf-8")
        log_event(root, cfg, tid, "aceita", sessao or "master", "verificar PASSOU")
        print(f"{tid}: aceita (status no arquivo atualizado; falta o commit)")
    return 0


CONDICIONAL = re.compile(r"(?i)\b(se existir|se houver|quando houver)\b")


def _caminhos(txt: str) -> list[tuple[str, str]]:
    """Paths in backticks: (path as written, text right after the closing backtick)."""
    out = []
    for m in re.finditer(r"`([^`\s]+)`([^`\n]{0,12})", txt):
        c = m.group(1)
        if c.startswith("res://"):
            c = c[6:]
        c = c.split("::", 1)[0].rstrip(".,;:")
        if "/" not in c or any(ch in c for ch in "*?<>{}$") or re.match(r"^https?:", c) or c.startswith("-"):
            continue
        out.append((c, m.group(2)))
    return out


def problemas_ficha(root: Path, cfg: dict, t: Task) -> list[str]:
    text = t.path.read_text(encoding="utf-8")
    objetivo = _secao(text, "Objetivo")
    probs = []

    def existe(c: str) -> bool:
        p = Path(c.replace("~", str(Path.home()), 1)) if c.startswith("~") else Path(c)
        return (p if p.is_absolute() else root / p).exists()

    blocos = []
    m = re.search(r"\*\*Pode editar:\*\*(.*)", text)
    if m:
        blocos.append(("Pode editar", m.group(1)))
    blocos.append(("Ler antes", _secao(text, "Ler antes")))
    for nome, bloco in blocos:
        caminhos = _caminhos(bloco)
        novos = {c for c, depois in caminhos if "novo" in depois.lower() or c in objetivo
                 or re.search(rf"`?{re.escape(Path(c).name)}\b", objetivo)}
        for c, depois in caminhos:
            src = re.sub(r"\.(uid|import)$", "", c)  # an engine side file follows its source file
            if existe(c) or c in novos or existe(src) or src in novos or src in objetivo:
                continue
            probs.append(f"{t.id}: {nome}: `{c}` não existe (marque `(novo)` se é para criar)")
    crit = re.search(r"## Critérios de aceite(.*?)(\n## |\Z)", text, re.S)
    bloco = crit.group(1) if crit else ""
    for teste in sorted(set(re.findall(r"res://tests/([A-Za-z0-9_]+)\.gd", bloco))):
        rel = f"tests/{teste}.gd"
        if not existe(rel) and not any(overlap(rel, f) for f in t.files):
            probs.append(f"{t.id}: critério cita `res://{rel}`, que não existe e não está em Pode editar")
    for linha in _linhas_criterio(bloco):
        if CONDICIONAL.search(linha):
            probs.append(f"{t.id}: critério condicional: {linha[:90]}")
    return probs


def cmd_checar(root: Path, cfg: dict, tasks: dict, ids: list[str]) -> int:
    probs = []
    for tid in ids:
        if tid not in tasks:
            print(f"{tid} não existe")
            return 1
        probs += problemas_ficha(root, cfg, tasks[tid])
    for p in probs:
        print(p)
    print(f"checar: {len(probs)} problemas")
    return 1 if probs else 0


def cmd_fechar(root: Path, cfg: dict, tasks: dict, tid: str, custo: str) -> int:
    if tid not in tasks:
        print(f"{tid} não existe")
        return 1
    if custo:
        log_event(root, cfg, tid, "custo", "—", custo)
    p = md_path(root, cfg)
    atual = p.read_text(encoding="utf-8") if p.exists() else "# Ledger de tarefas\n\n"
    tem: dict[str, int] = {}
    for l in atual.splitlines():
        tem[l] = tem.get(l, 0) + 1
    novas = []
    lp = live_path(root, cfg)
    for line in (lp.read_text(encoding="utf-8").splitlines() if lp.exists() else []):
        try:
            ev = json.loads(line)
        except json.JSONDecodeError:
            continue
        if ev.get("task") == tid:
            ml = md_line(ev)
            if tem.get(ml, 0) > 0:  # already there (one copy per occurrence)
                tem[ml] -= 1
            else:
                novas.append(ml)
    if novas:
        p.write_text(atual.rstrip("\n") + "\n" + "\n".join(novas) + "\n", encoding="utf-8")
    print(f"{tid}: {len(novas)} evento(s) levados para {p.relative_to(root).as_posix()}; commite junto com a tarefa")
    return 0


def _modelo(cfg: dict, t: Task) -> str:
    m = cfg.get("modelos", {}).get(t.tipo, {})
    partes = [m.get("executor", ""), m.get("modelo", ""), m.get("esforco", "")]
    return " · ".join(p for p in partes if p) or "—"


def _secao(text: str, nome: str) -> str:
    m = re.search(rf"(?m)^#+ {nome}[^\n]*\n(.*?)(?=^#+ |^---|\Z)", text, re.S)
    return m.group(1).strip() if m else ""


def cmd_brief(root: Path, cfg: dict, tasks: dict, tid: str, sessao: str) -> int:
    t = tasks.get(tid)
    if not t:
        print(f"{tid} não existe")
        return 1
    text = t.path.read_text(encoding="utf-8")
    rel = t.path.relative_to(root).as_posix()
    h = cfg.get("harness_cmd", "python ~/.claude/skills/parallel-harness/scripts/harness.py")
    s = sessao or "<nome>"
    ev = estados(tasks, read_events(root, cfg), cfg)[tid]
    linhas = [
        f"Sessão `{s}` para **{t.id}: {t.titulo}**",
        f"Tipo {t.tipo or '—'} · executor {t.executor or '—'} · portão {t.portao or '—'} · estado {ev['estado']}",
        f"Modelo sugerido para o tipo: {_modelo(cfg, t)}",
        "",
        f"Leia só a tarefa (`{rel}`) e o que ela manda ler antes. Não rode a retomada completa do papel nem leia o estado do projeto.",
        "",
        "**Objetivo**",
        _secao(text, "Objetivo") or "(ver a tarefa)",
        "",
        "**Ler antes**",
        _secao(text, "Ler antes") or "—",
        "",
        "**Pode editar:** " + (", ".join(f"`{f}`" for f in t.files) or "—"),
    ]
    if ev.get("ultimo"):
        u = ev["ultimo"]
        linhas += ["", f"Último evento: {u['ts']} {u['evento']} ({u['sessao']}): {u['nota']}"]
    linhas += [
        "",
        "**Ledger**",
        f"- ao começar: `{h} log {t.id} pegar \"<plano>\" --sessao {s}`",
        f"- a cada bloco: `{h} log {t.id} progresso \"<nota>\" --sessao {s}`",
        f"- travou: `{h} log {t.id} bloqueio \"<o que viu>\" --sessao {s}` e pare",
        f"- portão humano (H1/H2/H3): prepare o material, `{h} log {t.id} portao \"H<n> <o que ver>\" --sessao {s}` e encerre o turno",
        f"- ao terminar: `{h} verificar {t.id}` até passar, `{h} log {t.id} entregue \"<resumo>\" --sessao {s}`, "
        f"`{h} fechar {t.id} --custo \"turnos=N contexto=K creditos=C\"` e commite o ledger junto com a tarefa",
    ]
    print("\n".join(linhas))
    return 0


def _abertas(tasks: dict, est: dict) -> list[Task]:
    return [t for t in tasks.values() if est[t.id]["estado"] != "aceita"]


def orfaos(root: Path, cfg: dict, tasks: dict, est: dict) -> list[str]:
    mr = main_root(root)
    donos = [f for t in _abertas(tasks, est) for f in t.files]
    ign = cfg.get("orphan_ignore", []) + cfg.get("scope_ignore", []) + [cfg.get("tasks_dir", "docs/tarefas") + "/*",
                                                                         cfg.get("worktrees_dir", ".harness/worktrees") + "/*"]
    out = []
    for l in sh(["git", "status", "--porcelain"], mr).stdout.splitlines():
        f = l[3:].strip().strip('"').split(" -> ")[-1]
        if any(fnmatch.fnmatch(f, g) or fnmatch.fnmatch(f.rstrip("/") + "/x", g) for g in ign):
            continue
        if not any(overlap(f, d) for d in donos):
            out.append(f)
    return out


GRUPOS = [("esperando", "Esperando você"), ("rodando", "Rodando"), ("bloqueada", "Bloqueadas"),
          ("entregue", "Entregues sem revisão"), ("devolvida", "Devolvidas"), ("fila", "Na fila"), ("segurada", "Seguradas")]


def cmd_quadro(root: Path, cfg: dict, tasks: dict, html: bool) -> int:
    evs = read_events(root, cfg)
    est = estados(tasks, evs, cfg)
    if cota_ativa(evs):
        print(f"Codex sem cota até {cota_ativa(evs)}")
    for chave, nome in GRUPOS:
        ts = [t for t in tasks.values() if est[t.id]["estado"] == chave]
        print(f"\n{nome} ({len(ts)})")
        for t in ts:
            e = est[t.id]
            u = e.get("ultimo")
            extra = f"dono {e['dono']}" if e["dono"] else (f"depende de {', '.join(e['falta'])}" if e.get("falta") else "")
            print(f"  {t.id} [{t.tipo or '—'}{' · ' + t.portao if t.portao else ''}] {t.titulo}" + (f"  ({extra})" if extra else ""))
            if u:
                print(f"      {u['ts']} {u['evento']} · {u['sessao']}: {u['nota'][:140]}")
    orf = orfaos(root, cfg, tasks, est)
    print(f"\nArquivos alterados sem tarefa dona ({len(orf)})")
    for f in orf[:20]:
        print(f"  {f}")
    if len(orf) > 20:
        print(f"  … e mais {len(orf) - 20}")
    print("\nÚltimos eventos")
    for e in evs[-8:]:
        print("  " + md_line(e)[2:])
    if html:
        print(f"\nHTML: {quadro_html(main_root(root), cfg).as_posix()}")
    return 0


def _esc(s: str) -> str:
    return (s or "").replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def quadro_html(root: Path, cfg: dict) -> Path:
    tasks = load_tasks(root, cfg)
    evs = read_events(root, cfg)
    est = estados(tasks, evs, cfg)
    secs = []
    for chave, nome in GRUPOS:
        ts = [t for t in tasks.values() if est[t.id]["estado"] == chave]
        cards = []
        for t in ts:
            e = est[t.id]
            u = e.get("ultimo") or {}
            extra = f"dono {e['dono']}" if e["dono"] else (f"depende de {', '.join(e['falta'])}" if e.get("falta") else "")
            cards.append(
                f'<div class="c"><div class="h"><b>{t.id}</b> <span>{_esc(t.tipo)}{" · " + _esc(t.portao) if t.portao else ""}</span></div>'
                f'<div class="t">{_esc(t.titulo)}</div>'
                + (f'<div class="n">{_esc(u.get("nota", ""))}</div><div class="m">{_esc(u.get("evento", ""))} · {_esc(u.get("ts", ""))} · {_esc(u.get("sessao", ""))}</div>' if u else "")
                + (f'<div class="m">{_esc(extra)}</div>' if extra else "") + "</div>")
        secs.append(f'<section><h2>{nome} <small>{len(ts)}</small></h2>{"".join(cards) or "<p class=m>—</p>"}</section>')
    aceitas = sorted(((est[t.id]["ultimo"]["ts"], t) for t in tasks.values()
                      if est[t.id]["estado"] == "aceita" and est[t.id].get("ultimo")), key=lambda x: (x[0], x[1].id))[-8:][::-1]
    secs.append('<section><h2>Aceitas recentes</h2>' + "".join(
        f'<div class="c"><b>{t.id}</b> <span class="m">{_esc(ts)}</span><div class="t">{_esc(t.titulo)}</div></div>' for ts, t in aceitas) + "</section>")
    page = f"""<!DOCTYPE html><html lang="pt-BR"><head><meta charset="utf-8"><title>Esteira de tarefas</title>
<meta name="viewport" content="width=device-width,initial-scale=1"><style>
body{{font:15px/1.45 system-ui,sans-serif;margin:0;padding:24px;background:#f6f4ef;color:#222}}
h1{{font-size:22px;margin:0 0 4px}}h2{{font-size:16px;margin:24px 0 8px}}small,.m{{color:#777;font-size:12px}}
.c{{background:#fff;border:1px solid #e2ddd3;border-radius:8px;padding:10px 12px;margin:6px 0;max-width:760px}}
.h span{{color:#8a5a2b;font-size:12px}}.t{{font-weight:600}}.n{{margin-top:4px}}
@media(prefers-color-scheme:dark){{body{{background:#1c1b19;color:#eee}}.c{{background:#262522;border-color:#3a3833}}}}
</style></head><body><h1>Esteira de tarefas</h1><p class="m">Gerado do harness em {agora()}. Para responder um portão, cite o id (ex.: "T-0056: aprovado").</p>
{"".join(secs)}</body></html>"""
    d = root / cfg.get("quadro_dir", ".harness/runs/quadro")
    d.mkdir(parents=True, exist_ok=True)
    (d / "index.html").write_text(page, encoding="utf-8")
    return d / "index.html"


def cmd_decisoes(root: Path, cfg: dict, tasks: dict, as_json: bool) -> int:
    est = estados(tasks, read_events(root, cfg), cfg)
    itens = []
    for t in tasks.values():
        if est[t.id]["estado"] == "esperando":
            e = est[t.id]["evento"]
            gate = re.match(r"\s*(H\d)", e["nota"]).group(1)
            itens.append({"id": t.id, "titulo": t.titulo, "tipo": t.tipo, "portao": gate, "pedido": e["nota"],
                          "desde": e["ts"], "sessao": e["sessao"], "arquivos": _arquivos_citados(e["nota"]),
                          "tarefa": t.path.relative_to(root).as_posix()})
    if as_json:
        print(json.dumps(itens, ensure_ascii=False, indent=2))
        return 0
    if not itens:
        print("nada esperando o usuário")
    for i in itens:
        print(f"{i['id']} [{i['tipo']} · {i['portao']}] {i['titulo']}\n  {i['pedido']}\n  desde {i['desde']} ({i['sessao']})"
              + (f"\n  ver: {', '.join(i['arquivos'])}" if i["arquivos"] else ""))
    return 0


def cmd_proxima(root: Path, cfg: dict, tasks: dict) -> int:
    evs = read_events(root, cfg)
    est = estados(tasks, evs, cfg)
    if cota_ativa(evs):
        print(f"Codex sem cota até {cota_ativa(evs)}: despachar com run --esperar-cota")
    pil = cfg.get("piloto", {})
    ign = set(pil.get("ignorar", []))
    pedem_ok = pil.get("tipos_pedem_ok", {})
    h = cfg.get("harness_cmd", "python harness.py")
    for t in _abertas(tasks, est):
        e = est[t.id]
        st = e["estado"]
        ev = e.get("evento") or {}
        ex = t.executor.lower()
        if st == "esperando":
            acao = f"usuário: {ev.get('nota', '')}"
        elif st == "rodando":
            acao = f"aguardar {e['dono'] or 'a sessão'} (último evento {ev.get('ts', '?')})"
        elif st == "bloqueada":
            acao = f"master: responder o bloqueio ({ev.get('nota', '')}) e voltar a tarefa para pronta"
        elif st == "entregue":
            acao = f"master: {h} verificar {t.id} --aceitar"
        elif st == "segurada":
            acao = f"esperar {', '.join(e['falta'])}"
        elif ex.startswith("codex"):
            acao = f"despachar: {h} run --only {t.id}"
        elif ex.startswith("usuário"):
            acao = "usuário"
        else:
            acao = f"sessão ({t.executor or 'sem executor'}): {h} brief {t.id} --sessao <nome>"
        if st in ("fila", "devolvida") and t.portao and t.portao in pedem_ok.get(t.tipo, []):
            acao = f"pedir o ok do usuário antes do portão {t.portao}; depois " + acao
        marca = " (fora do piloto)" if t.id in ign else ""
        print(f"{t.id} [{st}]{marca} {acao}")
    return 0


def _num(s: str, k: str) -> float:
    m = re.search(rf"{k}=([^\s]+)", s)
    if not m:
        return 0.0
    return float(sum(float(x) for x in re.findall(r"\d+(?:[.,]\d+)?", m.group(1).replace(",", "."))))


def cmd_retro(root: Path, cfg: dict, tasks: dict) -> int:
    evs = read_events(root, cfg)
    est = estados(tasks, evs, cfg)
    por: dict[str, dict] = {}
    for t in tasks.values():
        r = por.setdefault(t.tipo or "—", {"tarefas": 0, "aceitas": 0, "devolvidas": 0, "verif_falhou": 0,
                                            "turnos": 0.0, "contexto": 0.0, "creditos": 0.0})
        r["tarefas"] += 1
        r["aceitas"] += est[t.id]["estado"] == "aceita"
    for e in evs:
        t = tasks.get(e["task"])
        if not t:
            continue
        r = por[t.tipo or "—"]
        if e["evento"] == "devolvida":
            r["devolvidas"] += 1
        elif e["evento"] == "verificado" and e["nota"].startswith("falhou"):
            r["verif_falhou"] += 1
        elif e["evento"] == "custo":
            for k in ("turnos", "contexto", "creditos"):
                r[k] += _num(e["nota"], k)
    print(f"{'tipo':12} {'tarefas':>7} {'aceitas':>7} {'devolv':>6} {'verif✗':>6} {'turnos':>7} {'ctx(k)':>7} {'créditos':>9}")
    for tipo, r in sorted(por.items(), key=lambda x: -x[1]["tarefas"]):
        print(f"{tipo:12} {r['tarefas']:7d} {r['aceitas']:7d} {r['devolvidas']:6d} {r['verif_falhou']:6d} "
              f"{r['turnos']:7.0f} {r['contexto']:7.0f} {r['creditos']:9.0f}")
    return 0


# ------------------------------------------------------------------ main

def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["status", "plan", "hotspots", "run", "integrar", "log", "brief", "verificar", "fechar",
                                    "quadro", "decisoes", "proxima", "retro", "checar"])
    ap.add_argument("args", nargs="*", help="log: T-NNNN evento nota | brief/verificar/fechar: T-NNNN")
    ap.add_argument("--root", default=".")
    ap.add_argument("--max", type=int, default=0)
    ap.add_argument("--only", default="")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--sessao", default="")
    ap.add_argument("--custo", default="")
    ap.add_argument("--aceitar", action="store_true")
    ap.add_argument("--sem-prepare", action="store_true")
    ap.add_argument("--html", action="store_true")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--esperar-cota", action="store_true")
    a = ap.parse_args()
    root = Path(a.root).resolve()
    cfg_p = root / ".harness" / "config.json"
    if not cfg_p.exists():  # a worktree whose config is not versioned uses the main checkout's
        cfg_p = main_root(root) / ".harness" / "config.json"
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
    elif a.cmd == "run":
        return run(root, cfg, a.max or cfg.get("max_parallel", 2), {x for x in a.only.split(",") if x}, a.dry_run, a.esperar_cota)
    elif a.cmd == "integrar":
        if not a.args:
            print("uso: harness.py integrar T-NNNN")
            return 1
        return cmd_integrar(root, cfg, tasks, a.args[0].upper())
    elif a.cmd in ("log", "brief", "verificar", "fechar"):
        if not a.args:
            print(f"uso: harness.py {a.cmd} T-NNNN ...")
            return 1
        tid = a.args[0].upper()
        if a.cmd == "log":
            if len(a.args) < 2:
                print("uso: harness.py log T-NNNN <evento> \"<nota>\" [--sessao nome]")
                return 1
            return cmd_log(root, cfg, tasks, tid, a.args[1], " ".join(a.args[2:]), a.sessao)
        if a.cmd == "brief":
            return cmd_brief(root, cfg, tasks, tid, a.sessao)
        if a.cmd == "verificar":
            return cmd_verificar(root, cfg, tasks, tid, a.aceitar, not a.sem_prepare and not a.dry_run, a.sessao, a.dry_run)
        return cmd_fechar(root, cfg, tasks, tid, a.custo)
    elif a.cmd == "checar":
        if not a.args:
            print("uso: harness.py checar T-NNNN [T-NNNN ...]")
            return 1
        return cmd_checar(root, cfg, tasks, [x.upper() for x in a.args])
    elif a.cmd == "quadro":
        return cmd_quadro(root, cfg, tasks, a.html)
    elif a.cmd == "decisoes":
        return cmd_decisoes(root, cfg, tasks, a.json)
    elif a.cmd == "proxima":
        return cmd_proxima(root, cfg, tasks)
    elif a.cmd == "retro":
        return cmd_retro(root, cfg, tasks)
    return 0


if __name__ == "__main__":
    sys.exit(main())
