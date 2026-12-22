#!/usr/bin/env python3
"""Parallel harness dispatcher (stdlib only).

Usage (from the project root, or pass --root):
  python harness.py status            list tasks, parsed files, dependencies
  python harness.py plan              ready tasks, conflicts and parallel waves
  python harness.py hotspots          files listed by the most open tasks
  python harness.py run [--max N] [--only T-0007,T-0008] [--dry-run] [--esperar-cota]
                                      run ready, non-overlapping tasks in worktrees, verify, commit,
                                      rebase, check again (criteria if the base moved, cfg["gate_cmd"])
                                      and fast-forward into the base branch
  python harness.py integrar T-0007   integrate a delivered task whose worktree the run kept
  python harness.py aceitar T-0007 ["<nota>"] [--sessao nome]
                                      planner or judge accepts an integrated (or delivered) task:
                                      ledger + task file; dependents wait for this. A delivered task no
                                      command verified needs --sem-verificacao "<motivo>"
  python harness.py devolver T-0007 "<nota>" [--sessao nome]
                                      planner or judge returns an integrated (or delivered) task
  python harness.py checar T-0007 [T-0008 ...]
                                      lint task files before dispatch (run calls it too)
  python harness.py modelos           model and effort resolved for each task class
  python harness.py modelos verificar stale, unmeasured or mixed-methodology model data

Ledger and sessions (the live ledger is .harness/ledger-vivo.jsonl in the main checkout,
shared by every worktree; the versioned one is cfg["ledger"]):
  python harness.py log T-0007 <evento> "<nota>" [--sessao nome]
                                      evento: pegar progresso portao bloqueio entregue
                                      aceita devolvida nota (`integrada` is the harness's)
  python harness.py brief T-0007 [--sessao nome]   start message for a session
  python harness.py verificar T-0007 [--aceitar] [--sem-prepare]
                                      rerun the criteria tests and the scope check; --aceitar also demands
                                      a runnable criterion, the red test (or `vermelho: n/a — <motivo>`)
                                      and cfg["gate_cmd"]
  python harness.py fechar T-0007 [--custo "turnos=N contexto=K creditos=C"]
                                      copy the task's live events into the versioned ledger
  python harness.py quadro [--html]   open tasks by state, owner, last event, orphan files
  python harness.py decisoes [--json] everything waiting for the user
  python harness.py proxima           what to do next with each open task
  python harness.py retro             cost and outcome by task type and by model + effort
  python harness.py custo             tokens and US$ per task: by class (feature | fix), brain node,
                                      model + effort, and what rework cost
  python harness.py custo registrar T-0007 --tokens N [--in N --out N --cache N] [--modelo M --esforco E]
                                      [--braco X] [--tentativa N] [--resultado R]
                                      record a subagent's tokens the harness cannot see
  python harness.py custo ab          compare the A/B arms (`braco:` in the task)

Exit codes of `run`:
  0  nothing left to dispatch (everything dispatched was integrated, or nothing was ready)
  2  the main checkout is not on the base branch
  3  at least one task stopped: blocked, out of scope, failing criteria, returned (red test) or lint
  4  the dispatch executor is out of quota and ready tasks still wait for it. It wins over 3 and 5:
     while something waits for the quota the run is not over, and the message lists what was
     integrated on the fallback executor, what stopped and what was not dispatched meanwhile
  5  ready tasks with a class were not dispatched: their executor needs a session or a command
     in executores_cmd
Precedence: 2, then 4, then 3, then 5, then 0. With the quota out and nothing waiting for the dispatch
executor, the run ends with 0, 3 or 5 as if there were no quota problem.
Other commands: 0 ok, 1 usage error, missing task or failed check.

Every command of a task runs with HARNESS_TASK, HARNESS_SLOT, HARNESS_PORT and cfg["env"]. Work the harness would
drop with a worktree or a branch goes first to a branch `resgate/<id>-<date-time>`. Declared noise dropped by an
integration, and `restore_generated` files it reverts, are copied to .harness/runs/sobras/.

Config: .harness/config.json (see modules/setup.md of the parallel-harness skill).
Model data: data/models.json and data/routing.json next to this skill (see modules/models.md).
Cost ledger: .harness/ledger-custo.jsonl in the main checkout, outside git (see modules/custo.md).
"""
from __future__ import annotations

import argparse
import fnmatch
import functools
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path

DONE = {"aceita"}
INTEGRADA = "integrada"  # merged by the harness on green criteria; `aceita` is the planner's or the judge's
READY = {"pronta"}
# a folder pattern (`dir/**`) or a file-name pattern (no slash) matches at any depth: see _casa_glob
TEST_GLOBS = ["tests/**", "__tests__/**", "test_*.*", "*_test.*", "*.test.*", "*.spec.*"]
# default for cfg["harness_cmd"]: where an installed skill lives, whatever the source repo's path
HARNESS_CMD = "python ~/.claude/skills/parallel-harness/scripts/harness.py"
DATA_DIR = Path(__file__).resolve().parent.parent / "data"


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
    classe: str = ""  # task class for model routing (data/routing.json); empty = today's behaviour
    esforco_explicito: bool = False
    vermelho: str = ""  # `vermelho: n/a — <motivo>` waives the red-test check
    braco: str = ""  # A/B arm for the cost ledger (`brain` | `sem-brain`), modules/custo.md
    deps: list[str] = field(default_factory=list)
    files: list[str] = field(default_factory=list)
    tests: list[str] = field(default_factory=list)
    # `cmd` → espera: `texto` (saída N): (comando, teste ou "", texto esperado, código de saída esperado)
    checks: list[tuple[str, str, str, int]] = field(default_factory=list)
    manual: list[str] = field(default_factory=list)


FRONT_RE = re.compile(r"^\ufeff?---[ \t]*\n(.*?)\n---[ \t]*(?:\n|\Z)", re.S)
# sections the executor may write in a task file; everything else (frontmatter, criteria, scope) is the planner's
SECOES_EXECUTOR = ["Bloqueios", "Relatório"]


def _front(text: str) -> dict[str, str]:
    """Frontmatter keys. Only `key: value` lines that start at column 0 with a plain key count: an indented
    line (space, TAB or any other whitespace) is a continuation, never a key; keys are case-sensitive."""
    m = FRONT_RE.match(text.replace("\r\n", "\n"))
    out: dict[str, str] = {}
    if not m:
        return out
    for line in m.group(1).split("\n"):
        if ":" not in line or line[:1].isspace():
            continue
        k, v = line.split(":", 1)
        if re.fullmatch(r"[A-Za-z_][A-Za-z0-9_-]*", k):
            out.setdefault(k, v.split("#", 1)[0].strip())
    return out


def _secoes(text: str) -> tuple[str, list[str]]:
    """(frontmatter block, body parts): the body is cut at every `## ` heading; the first part may have none."""
    text = text.replace("\r\n", "\n")
    m = FRONT_RE.match(text)
    front = m.group(0) if m else ""
    return front, [x for x in re.split(r"(?m)^(?=## )", text[len(front):]) if x]


def _do_executor(parte: str, cfg: dict) -> str:
    """Name of the executor section this part is (cfg["secoes_executor"], default SECOES_EXECUTOR), else ''."""
    if not parte.startswith("## "):
        return ""
    nome = parte.split("\n", 1)[0][3:].strip().lower()
    return next((x for x in cfg.get("secoes_executor", SECOES_EXECUTOR) if nome.startswith(x.lower())), "")


def _so_planejador(text: str, cfg: dict) -> str:
    """The task file without the executor's sections: what criteria, scope and frontmatter are read from."""
    front, partes = _secoes(text)
    return front + "".join(x for x in partes if not _do_executor(x, cfg))


def ficha_fundida(plano: str, wt: str, cfg: dict) -> str:
    """The planner's task file with only the executor's sections taken from the worktree copy.

    Frontmatter, "Critérios de aceite", scope and every other section stay as the planner wrote them; the
    sections named in SECOES_EXECUTOR ("Bloqueios", "Relatório") come from the worktree. This is what is
    verified, committed and copied back to the main checkout.
    """
    front, partes = _secoes(plano)
    do_wt: dict[str, str] = {}
    for x in _secoes(wt)[1]:
        n = _do_executor(x, cfg)
        if n:
            do_wt.setdefault(n, x)
    out = []
    for x in partes:
        n = _do_executor(x, cfg)
        out.append(do_wt.pop(n) if n and n in do_wt else x)
    extra = list(do_wt.values())  # executor sections the planner's file did not have: before "Revisão", else at the end
    i = next((k for k, x in enumerate(out) if x.startswith("## Revis")), len(out))
    out[i:i] = extra
    out = [x if x.endswith("\n") else x + "\n" for x in out]
    return front + "".join(out)


def mudancas_do_executor(recebida: str, wt: str, cfg: dict) -> list[str]:
    """What the executor changed in the task file outside its own sections and `status:`."""
    def partes(text: str) -> tuple[list[str], dict[str, str]]:
        front, ps = _secoes(text)
        fl = [l.rstrip() for l in front.split("\n") if l.strip() and not re.match(r"status\s*:", l)]
        secs = {}
        for x in ps:
            if not _do_executor(x, cfg):
                secs[x.split("\n", 1)[0].strip()] = re.sub(r"- \[[xX]\]", "- [ ]", x).strip()  # ticking a box is not a change
        return fl, secs
    (f0, s0), (f1, s1) = partes(recebida), partes(wt)
    out = []
    if f0 != f1:
        out.append("frontmatter")
    for h in sorted(set(s0) | set(s1)):
        if s0.get(h) != s1.get(h):
            out.append(f"seção `{h.lstrip('# ') or 'início'}`")
    return out


def _texto_planejador(root: Path, cfg: dict, main_task_path: Path) -> str:
    """The planner's task file: the main checkout's copy, else the one committed on the base branch."""
    if main_task_path.exists():
        return main_task_path.read_text(encoding="utf-8")
    rel = main_task_path.relative_to(root).as_posix()
    r = sh(["git", "show", f"{cfg.get('base_branch', 'main')}:{rel}"], root)
    return r.stdout if r.returncode == 0 else ""


# what the executor may declare in `status:`. Anything else (empty, another word, odd characters) reads as `bloqueada`
STATUS_EXECUTOR = ("entregue", "bloqueada")


def status_do_executor(wt_txt: str) -> tuple[str, str]:
    """(status from the closed list, what was written, cleaned for a log line)."""
    bruto = _front(wt_txt).get("status", "")
    return (bruto if bruto in STATUS_EXECUTOR else "bloqueada"), re.sub(r"[^A-Za-zÀ-ÿ0-9 _-]", "?", bruto)[:30]


def capturar_ficha(root: Path, cfg: dict, main_task_path: Path, wt: Path, say) -> dict:
    """Read the worktree's task file ONCE, before any command of the task runs, and keep in memory all the
    harness will use from it: {"status", "declarado", "texto", "plano", "task"} (`plano`: the planner's file as read).

    The worktree copy is the executor's to edit, and the criteria and tests are the executor's code: both can
    rewrite the file. So `texto` (the planner's file plus the executor's sections, `status: entregue`) and `task`
    (parsed from `texto`) are fixed here; the checks, the return, the block and the commit use them and the file
    is never read again. A change outside the executor's sections is recorded in the ledger and dropped.
    """
    rel = main_task_path.relative_to(root).as_posix()
    wt_path = wt / rel
    wt_txt = wt_path.read_text(encoding="utf-8", errors="replace") if wt_path.is_file() else ""
    plano = _texto_planejador(root, cfg, main_task_path) or wt_txt
    tid = _front(plano).get("id", main_task_path.stem)
    base_sha = base_registrada(root, cfg, tid)
    # what the executor received: the task file at the base registered at dispatch, asked from the main checkout
    r = sh(["git", "show", f"{base_sha}:{rel}"], root) if base_sha else None
    # without a registered base there is nothing to compare with: the planner's version is used all the same
    mud = mudancas_do_executor(r.stdout, wt_txt, cfg) if r is not None and r.returncode == 0 else []
    # a part that already equals the planner's current file is the harness's own earlier fusion, not an edit
    igual_ao_plano = mudancas_do_executor(plano, wt_txt, cfg)
    mud = [x for x in mud if x in igual_ao_plano]
    if mud:
        log_event(root, cfg, tid, "nota", "harness",
                  f"executor alterou {', '.join(mud)} da ficha no worktree; ignorado, vale a versão do planejador")
        say(f"{tid}: executor alterou {', '.join(mud)} da ficha; ignorado, vale a versão do planejador")
    st, declarado = status_do_executor(wt_txt)
    texto = _com_status(ficha_fundida(plano, wt_txt, cfg), "entregue")
    return {"status": st, "declarado": declarado, "texto": texto, "plano": plano, "task": parse_texto(texto, wt_path, cfg)}


def registrar_base(root: Path, cfg: dict, tid: str, sha: str) -> None:
    """Record, at dispatch, the commit a task's worktree starts from. Written to the live ledger of the main
    checkout as a `base` event, a type `log` refuses: the worktree's own HEAD is the executor's to move."""
    log_event(root, cfg, tid, "base", "harness", f"base={sha} branch=harness/{tid}")


def base_registrada(root: Path, cfg: dict, tid: str) -> str:
    """The base sha of the task's current worktree: the last `base` event in the LIVE ledger ('' when none).
    The versioned ledger is not read here: an executor may append lines to it inside its scope."""
    lp = live_path(root, cfg)
    sha = ""
    if lp.exists():
        for line in lp.read_text(encoding="utf-8").splitlines():
            try:
                e = json.loads(line)
            except json.JSONDecodeError:
                continue
            if isinstance(e, dict) and e.get("task") == tid and e.get("evento") == "base" and e.get("sessao") == "harness":
                m = re.match(r"base=([0-9a-f]{40})\b", str(e.get("nota", "")))
                if m:
                    sha = m.group(1)
    return sha


BRANCH_NOTA = "o branch do worktree mudou (HEAD/branch ≠ base registrada)"


def conferir_base(root: Path, cfg: dict, tid: str, wt: Path) -> tuple[str, str]:
    """(base sha, '') when the worktree still is what the harness created: its HEAD is the branch
    `harness/<id>`, that branch still points at the registered base, and the worktree belongs to this
    repository. Else ('' or the sha, the note to block the task with)."""
    base_sha = base_registrada(root, cfg, tid)
    if not base_sha:
        return "", "worktree sem base registrada (criado por uma versão anterior do harness): redespache a tarefa"
    br = f"refs/heads/harness/{tid}"
    ref = sh(["git", "symbolic-ref", "-q", "HEAD"], wt).stdout.strip()
    head = sh(["git", "rev-parse", "HEAD"], wt).stdout.strip()
    tip = sh(["git", "rev-parse", "-q", "--verify", br], root).stdout.strip()  # asked from the main checkout
    mesmo_repo = _do_repositorio(root, wt)
    if ref == br and head == base_sha and tip == base_sha and mesmo_repo:
        return base_sha, ""
    if ref == br and mesmo_repo and head == tip and sh(["git", "merge-base", "--is-ancestor", base_sha, head], wt).returncode == 0:
        return base_sha, "o executor commitou; o harness é quem commita"
    return base_sha, BRANCH_NOTA


def _com_status(texto: str, status: str) -> str:
    """Set the frontmatter's `status:` line. Lines are replaced as whole strings, never through a regex
    replacement template: a value can carry a backslash escape or a group reference and must stay text."""
    m = FRONT_RE.match(texto)
    if not m:
        return texto
    linhas = m.group(1).split("\n")
    i = next((k for k, l in enumerate(linhas) if re.match(r"status\s*:", l)), None)
    if i is None:
        linhas.append(f"status: {status}")
    else:
        linhas[i] = f"status: {status}"
    return texto[:m.start(1)] + "\n".join(linhas) + texto[m.end(1):]


def _tokens(cmd: str) -> list[str]:
    """The command's words, comments left out (an unquoted `#` starts one)."""
    try:
        return shlex.split(cmd, comments=True, posix=True)
    except ValueError:
        return re.split(r"\s+", cmd.split("#", 1)[0].strip())


def _sem_comentario(cmd: str) -> str:
    return " ".join(_tokens(cmd))


def parse_task(p: Path, cfg: dict) -> Task:
    return parse_texto(p.read_text(encoding="utf-8"), p, cfg)


def parse_texto(texto: str, p: Path, cfg: dict) -> Task:
    # the executor's sections (report, blocks) never define scope or criteria
    text = _so_planejador(texto, cfg)
    fm = _front(text)
    t = Task(id=fm.get("id", p.stem.split("-")[0] + "-" + p.stem.split("-")[1]), path=p)
    t.titulo = fm.get("titulo", "")
    t.status = fm.get("status", "")
    t.tipo = fm.get("tipo", "")
    t.executor = fm.get("executor", "")
    t.portao = fm.get("portao", "").strip("—- ")
    t.esforco = fm.get("esforco", "medium")
    t.esforco_explicito = bool(fm.get("esforco"))
    t.classe = fm.get("classe", "")
    t.vermelho = fm.get("vermelho", "")
    t.braco = fm.get("braco", "")
    t.deps = re.findall(r"[A-Z]+-\d+", fm.get("depende_de", ""))
    m = re.search(r"\*\*Pode editar:\*\*(.*)", text)
    if m:
        t.files = [f.strip() for f in re.findall(r"`([^`]+)`", m.group(1)) if "/" in f or "." in f]
    crit = re.search(r"(?m)^## Critérios de aceite(.*?)(\n## |\Z)", text, re.S)
    if crit:
        pat = cfg.get("test_pattern", r"tests/([A-Za-z0-9_]+)\.\w+")
        barra = lambda x: x.replace("\\", "/")  # `tests\x.py` names the same test as `tests/x.py`
        todos = set(re.findall(pat, barra(crit.group(1))))
        com_espera: set[str] = set()
        for linha in _linhas_criterio(crit.group(1)):
            m = ESPERA_RE.match(linha)
            if m:
                cmd, esp = m.group(1).strip(), m.group(2)
                tm = re.search(pat, _sem_comentario(barra(cmd)))  # a test named only in a comment is not run
                teste = tm.group(1) if tm else ""
                t.checks.append((cmd, teste, esp, int(m.group(3) or 0)))
                if teste:
                    com_espera.add(teste)
            elif not re.search(pat, barra(linha)):
                t.manual.append(linha)
        # a test with an explicit `espera:` is judged by that text, not by "0 falhas"
        t.tests = sorted(todos - com_espera)
    return t


# `` `comando` → espera: `texto` `` right after the checkbox; prose before the arrow makes it manual. A command
# meant to fail says so right after the text: `` `comando` → espera: `texto` (saída 2) ``
ESPERA_RE = re.compile(r"^`+([^`]+?)`+\s*(?:→|->)\s*espera:\s*`+([^`]+?)`+(?:\s*\(sa[ií]da:?\s*(\d+)\))?")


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


def liberam(cfg: dict | None) -> set[str]:
    """States of a dependency that release its dependents: `aceita`; also `integrada` when the config
    says `"liberar_dependentes_em": "integrada"` (the behaviour before the two were told apart)."""
    return {"aceita", INTEGRADA} if (cfg or {}).get("liberar_dependentes_em") == INTEGRADA else {"aceita"}


def ready(tasks: dict[str, Task], cfg: dict | None = None, est: dict | None = None, so_executor: bool = True) -> list[Task]:
    """Ready to dispatch: status pronta, deps released and, when cfg names a dispatch executor, owned by it.

    With `est` (from `estados`: file status + last ledger event) the ledger decides: the task must be in
    the queue and its deps released there. Without it only the task files are read.
    """
    ex = (cfg or {}).get("dispatch_executor", "") if so_executor else ""
    lib = liberam(cfg)

    def dep_ok(d: str) -> bool:
        if est is not None:
            return est.get(d, {}).get("estado") in lib
        return bool(tasks.get(d)) and tasks[d].status in lib

    return [t for t in tasks.values() if t.status in READY and all(dep_ok(d) for d in t.deps)
            and (est is None or est[t.id]["estado"] in ("fila", "devolvida"))
            and (not ex or not t.executor or t.executor.lower().startswith(ex))]


def waves(tasks: dict[str, Task], cfg: dict | None = None, est: dict | None = None) -> list[list[Task]]:
    """Simulate: each wave = greedy set of non-overlapping tasks whose deps are released or in earlier waves."""
    lib = liberam(cfg)
    done = {i for i, t in tasks.items() if (est[i]["estado"] if est is not None else t.status) in lib}
    pending = [t for t in tasks.values() if t.status in READY
               and (est is None or est[t.id]["estado"] in ("fila", "devolvida", "segurada"))]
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

def sh(cmd: str | list, cwd: Path, check=False, timeout=None, env=None) -> subprocess.CompletedProcess:
    p = subprocess.Popen(cmd, cwd=cwd, shell=isinstance(cmd, str), stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                         text=True, encoding="utf-8", errors="replace", env=env)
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


def _caiu(rc: int) -> bool:
    """Did the process die of a crash (access violation, abort...) instead of choosing its exit code?"""
    if os.name == "nt":
        return 0xC0000000 <= rc % 2**32 < 0xD0000000 and rc % 2**32 != 0xC000013A  # NTSTATUS errors; the last is Ctrl+C
    return (rc - 128 if rc > 128 else -rc) in (4, 5, 6, 7, 8, 10, 11)


def passou(saida: str, rc: int | None, cfg: dict, esp: str | None = None, rc_esp: int = 0) -> bool:
    """A test (`esp` None) passes on its success line, a check on its expected text, and both only with the
    expected exit code. `rc` is None on a timeout, which never passes. cfg["aceitar_queda_ao_sair"] (off by default)
    lets through an engine that prints success, prints no failure and then crashes while closing."""
    if rc is None:
        return False
    if esp is None:
        ok = test_ok(saida, cfg)
    else:  # `1 passed` is not found inside `21 passed`
        ok = bool(re.search((r"(?<!\d)" if esp[:1].isdigit() else "") + re.escape(esp) + (r"(?!\d)" if esp[-1:].isdigit() else ""), saida))
    if not ok or rc == rc_esp:
        return ok
    return (rc_esp == 0 and cfg.get("aceitar_queda_ao_sair") is True and _caiu(rc)
            and not re.search(cfg.get("test_fail_regex", r"FAIL\b"), saida))


def _expande(cmd: str, cfg: dict | None = None) -> str:
    cmd = re.sub(r"(^|\s)~(?=/)", lambda m: m.group(1) + Path.home().as_posix(), cmd)
    # `$G` in a task file is the Godot executable: cfg["godot"], else the first word of test_command
    g = (cfg or {}).get("godot") or (cfg or {}).get("test_command", "").split(" ")[0]
    return re.sub(r"\$G\b", lambda m: g, cmd) if g else cmd


def preparar(cwd: Path, cfg: dict) -> None:
    for c in cfg.get("prepare", []):
        sh(c, cwd, timeout=1800, env=cfg.get("_env"))


def rodar_criterios(t: Task, cwd: Path, cfg: dict, out_dir: Path | None, say=print, timeouts: list | None = None,
                    saidas: dict | None = None) -> list[str]:
    """Run the task's tests ("0 falhas") and its `→ espera:` checks; return the names that failed.
    `timeouts`, when given, receives the names that failed by running past test_timeout; `saidas`, the output of
    each one that failed. cfg["_env"] is the task's environment (`pegar_slot`)."""
    falhas = []

    def um(nome: str, cmd: str, esp: str | None, rc_esp: int = 0) -> None:
        say(f"  {nome} ...")
        try:
            r = sh(cmd, cwd, timeout=cfg.get("test_timeout", 900), env=cfg.get("_env"))
            saida, rc = r.stdout + r.stderr, r.returncode
        except subprocess.TimeoutExpired:
            saida, rc = "TIMEOUT", None
            if timeouts is not None:
                timeouts.append(nome)
        ok = passou(saida, rc, cfg, esp, rc_esp)
        cod = "" if rc is None or rc == rc_esp else f"saída {rc}, esperada {rc_esp}"
        say(f"  {nome}: {'ok' if ok else 'FALHOU'}" + (f" (espera: {esp})" if esp is not None else "") + (f" ({cod})" if cod else ""))
        if not ok:
            falhas.append(nome)
            if saidas is not None:
                saidas[nome] = saida
            if out_dir:
                out_dir.mkdir(parents=True, exist_ok=True)
                (out_dir / f"{t.id}.{re.sub(r'[^A-Za-z0-9_.-]', '_', nome)[:60]}.out").write_text(
                    saida + (f"\n[harness] {cod}\n" if cod else ""), encoding="utf-8")

    for name in t.tests:
        um(name, cfg["test_command"].format(test=name), None)
    for i, (cmd, teste, esp, rc_esp) in enumerate(t.checks, 1):
        # a Godot test runs through the configured test_command; anything else runs as written
        c = cfg["test_command"].format(test=teste) if teste else _expande(cmd, cfg)
        um(teste or f"criterio{i}", c, esp, rc_esp)
    return falhas


def rodar_gate(tid: str, cwd: Path, cfg: dict, log: Path) -> str:
    """Run cfg["gate_cmd"] (a command or a list), the project's own checks, stopping at the first that fails. '' when
    every one exits 0, else the reason. The output of all of them goes to `log`."""
    cmds = cfg.get("gate_cmd") or []
    limite = cfg.get("gate_timeout", 1800)
    log.parent.mkdir(parents=True, exist_ok=True)
    with log.open("a", encoding="utf-8") as f:
        for c in [cmds] if isinstance(cmds, str) else cmds:
            f.write(f"$ {c}\n")
            try:
                r = sh(_expande(c, cfg), cwd, timeout=limite, env=cfg.get("_env"))
            except subprocess.TimeoutExpired:
                f.write(f"[harness] TIMEOUT ({limite} s)\n")
                return f"gate_cmd passou de {limite} s: `{c}`; saída em {log}"
            f.write(f"{r.stdout}{r.stderr}\n[harness] saída {r.returncode}\n")
            if r.returncode != 0:
                return f"gate_cmd falhou (saída {r.returncode}): `{c}`; saída em {log}"
    return ""


def como_liberar(cfg: dict, tid: str) -> str:
    """A `bloqueio` holds the task whatever its file says: the exact command that lets `run` take it again."""
    return f"corrigida no worktree: {cfg.get('harness_cmd', HARNESS_CMD)} integrar {tid}; {como_redespachar(cfg, tid)}"


def como_redespachar(cfg: dict, tid: str) -> str:
    return f"para redespachar: ficha em `status: pronta` e {cfg.get('harness_cmd', HARNESS_CMD)} log {tid} devolvida \"<nota>\""


# ------------------------------------------------------------------ slots

def _trava(p: Path, espera: float = 0):
    """The open file, holding an exclusive lock the OS drops when this process ends; None when it is someone else's."""
    p.parent.mkdir(parents=True, exist_ok=True)
    f = p.open("a+b")
    fim = time.time() + espera
    while True:
        try:
            if os.name == "nt":
                import msvcrt
                f.seek(0)
                msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return f
        except OSError:
            if time.time() >= fim:
                f.close()
                return None
            time.sleep(0.05)


def _solta(f) -> None:
    if f and not f.closed:
        if os.name == "nt":
            import msvcrt
            f.seek(0)
            msvcrt.locking(f.fileno(), msvcrt.LK_UNLCK, 1)
        f.close()


def pegar_slot(root: Path, cfg: dict, tid: str, avulso: bool = False) -> dict | None:
    """Give the task a slot: {"trava", "env"}, `env` being the environment of every command run for it.

    A number is the task's while its worktree exists or a process works on it (a lock the OS releases if that
    process dies), so `integrar` finds the one `run` gave and no two live tasks share one. None when another process
    is working on this task; with `avulso` (`verificar`, which may run beside it) an extra number is given instead.
    """
    meu = os.environ.get("HARNESS_SLOT", "")
    if avulso and os.environ.get("HARNESS_TASK") == tid and meu.isdigit():
        return {"trava": None, "env": ambiente(cfg, tid, int(meu))}  # called by this task's own executor
    mr = main_root(root)
    d, wts = mr / ".harness" / "runs" / "slots", mr / cfg.get("worktrees_dir", ".harness/worktrees")

    def em_uso(n: int) -> bool:
        f = _trava(d / f"{n}.lock")
        _solta(f)
        return f is None

    geral = _trava(d / "geral.lock", 30)
    if not geral:
        raise RuntimeError(f"registro de slots ocupado: {d}")
    try:
        p = d / "slots.json"
        try:
            reg = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            reg = {}
        reg = {k: n for k, n in reg.items() if (wts / k).exists() or em_uso(n)}
        chave = tid
        if tid in reg and em_uso(reg[tid]):
            if not avulso:
                return None
            chave = f"{tid}#{os.getpid()}"
        reg.setdefault(chave, next(n for n in range(1, len(reg) + 2) if n not in reg.values()))
        trava = _trava(d / f"{reg[chave]}.lock")
        p.write_text(json.dumps(reg), encoding="utf-8")
        return {"trava": trava, "env": ambiente(cfg, tid, reg[chave])}
    finally:
        _solta(geral)


def ambiente(cfg: dict, tid: str, slot: int) -> dict:
    """The process environment plus cfg["env"] ({slot}, {port} and {id} filled in) and HARNESS_TASK, _SLOT and _PORT."""
    porta = cfg.get("port_base", 21000) + 10 * slot
    env = dict(os.environ)
    for k, v in cfg.get("env", {}).items():
        env[k] = str(v).replace("{slot}", str(slot)).replace("{port}", str(porta)).replace("{id}", tid)
    return {**env, "HARNESS_TASK": tid, "HARNESS_SLOT": str(slot), "HARNESS_PORT": str(porta)}


def com_slot(root: Path, cfg: dict, tid: str, avulso: bool, f) -> int:
    """Run f(cfg) with the task's slot and environment, for the commands that work on one task."""
    s = pegar_slot(root, cfg, tid, avulso)
    if s is None:
        print(f"{tid}: em execução em outro processo do harness; espere ele terminar")
        return 1
    try:
        return f({**cfg, "_env": s["env"]})
    finally:
        _solta(s["trava"])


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

def _do_repositorio(root: Path, wt: Path) -> bool:
    """Is `wt` the top of a worktree of this very repository?"""
    ls = sh(["git", "rev-parse", "--path-format=absolute", "--show-toplevel", "--git-common-dir"], wt).stdout.splitlines()
    try:
        return len(ls) == 2 and Path(ls[0]).resolve() == wt.resolve() and Path(ls[1]).resolve().parent == main_root(root).resolve()
    except OSError:
        return False


def _pendentes(wt: Path) -> list[str]:
    """Uncommitted changes and new files git does not ignore."""
    return [l[3:] for l in sh(["git", "status", "--porcelain", "-uall", "--no-renames", "-z"], wt, check=True).stdout.split("\0") if l]


def guardar_sobras(root: Path, tid: str, wt: Path, files: list[str], sobras: dict) -> None:
    """Copy files the harness is about to revert or drop (declared noise, so no rescue branch) to
    .harness/runs/sobras/<id>-<date-time>/, where they also survive a harness that is killed. `sobras` receives
    {path: its copy, or None for a deleted file}; a path already there keeps its first copy."""
    d = main_root(root) / ".harness" / "runs" / "sobras" / f"{tid}-{time.strftime('%Y%m%d-%H%M%S')}"
    for f in files:
        if f in sobras:
            continue
        if (wt / f).is_file():
            (d / f).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(wt / f, d / f)
        sobras[f] = d / f if (wt / f).is_file() else None
    if sobras:  # next to the copies: the full list, deletions included, for a ledger note that only sums it up
        d.parent.mkdir(parents=True, exist_ok=True)
        Path(f"{d}.txt").write_text("".join(f"{'copiado' if c else 'apagado'}\t{f}\n" for f, c in sobras.items()), encoding="utf-8")


def devolver_sobras(tid: str, wt: Path, sobras: dict, say) -> None:
    """The integration stopped: the worktree gets back what `guardar_sobras` copied."""
    try:
        for f, copia in sobras.items():
            if copia:
                (wt / f).parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(copia, wt / f)
            else:
                (wt / f).unlink(missing_ok=True)
        say(f"{tid}: fora do commit, de volta ao worktree: {_resumo(sobras)}")
    except OSError as e:
        say(f"{tid}: não foi possível devolver ao worktree {_resumo(sobras)} ({e}); cópias em {_pasta_sobras(sobras)}")


def _pasta_sobras(sobras: dict) -> str:
    return ", ".join(sorted({c.as_posix()[:-len(f) - 1] for f, c in sobras.items() if c})) or "nenhuma (só apagados)"


def _resumo(fs) -> str:
    return f"{list(fs)[:5]}" + (f" e mais {len(fs) - 5}" if len(fs) > 5 else "")


def gerados_alterados(wt: Path, cfg: dict) -> list[str]:
    """What `restore_generated` is about to revert."""
    ger = [f for f in cfg.get("restore_generated", []) if (wt / f).exists()]
    return [f for f in sh(["git", "diff", "--name-only", "-z", "--", *ger], wt, check=True).stdout.split("\0") if f] if ger else []


def _head_registrado(root: Path, wt: Path) -> str:
    """The commit git has on record for the worktree at `wt`, '' when it has none."""
    for bloco in sh(["git", "worktree", "list", "--porcelain"], root, check=True).stdout.split("\n\n"):
        d = dict(l.partition(" ")[::2] for l in bloco.splitlines())
        if d.get("worktree") and Path(d["worktree"]).resolve() == wt.resolve():
            return d.get("HEAD", "")
    return ""


def resgatar(root: Path, cfg: dict, tid: str, wt: Path, br: str, say, commit: str = "") -> str:
    """Called before the harness drops a task's worktree or branch: whatever would be lost (uncommitted changes, new
    files, commits outside base, or just `commit`) goes to a branch `resgate/<id>-<date-time>`, named in the output
    and in the ledger. Returns its name, '' when there was nothing to keep. RuntimeError when the work could not be
    kept: the caller must then leave the worktree alone.
    """
    base = cfg.get("base_branch", "main")
    pend: list[str] = []
    pontas = [commit]
    if not commit:
        if wt.exists():
            if _do_repositorio(root, wt):
                pend = _pendentes(wt)  # `restore_generated` files too: the executor may have worked on one
                pontas.append(sh(["git", "rev-parse", "HEAD"], wt, check=True).stdout.strip())
            elif any(wt.iterdir()):
                raise RuntimeError(f"{wt} tem arquivos e não é um worktree deste repositório")
        else:  # folder moved or deleted by hand: git still knows which commit it was on
            pontas.append(_head_registrado(root, wt))
        pontas.append(sh(["git", "rev-parse", "-q", "--verify", f"refs/heads/{br}"], root).stdout.strip())
    fora = [s for s in dict.fromkeys(pontas) if s and sh(["git", "rev-list", "-n1", s, "--not", base], root, check=True).stdout.strip()]
    if not pend and not fora:
        return ""
    alvo = fora[0] if fora else ""
    if pend or len(fora) > 1:
        arv = sh(["git", "rev-parse", f"{alvo}^{{tree}}"], root).stdout.strip()
        pais = list(fora)
        if pend:
            sh(["git", "add", "-A"], wt, check=True)
            # a repository inside the worktree would enter as an empty link, its files lost
            novos = sh(["git", "diff", "--cached", "--raw", "HEAD"], wt, check=True).stdout.splitlines()
            if any(l.split()[1] == "160000" for l in novos) or sh(["git", "diff", "--quiet"], wt).returncode != 0:
                raise RuntimeError("há um repositório git dentro do worktree, ou um arquivo que o git não consegue guardar")
            arv = sh(["git", "write-tree"], wt, check=True).stdout.strip()
            pais = list(dict.fromkeys([sh(["git", "rev-parse", "HEAD"], wt, check=True).stdout.strip()] + fora))
        alvo = sh(["git", "commit-tree", arv, *[x for s in pais for x in ("-p", s)], "-m", f"resgate do worktree de {tid}"],
                  wt if pend else root, check=True).stdout.strip()
    nome = quando = f"resgate/{tid}-{time.strftime('%Y%m%d-%H%M%S')}"
    n = 1
    while sh(["git", "show-ref", "--verify", "-q", f"refs/heads/{nome}"], root).returncode == 0:
        n += 1
        nome = f"{quando}-{n}"
    sh(["git", "branch", nome, alvo], root, check=True)
    if not commit:
        nota = f"trabalho anterior guardado em {nome} ({len(pend)} arquivo(s) não commitado(s), {len(fora)} ponta(s) com commit fora de {base})"
        say(f"{tid}: {nota}")
        log_event(root, cfg, tid, "nota", "harness", nota)
    return nome


def _modelo_run(cfg: dict, t: Task, esc: dict | None) -> dict:
    """What `run` really starts for a task: executor, model, effort, and whether it left the dispatch executor.

    `executor: codex gpt-6.3-astra` in the task picks the model, cfg["modelo_padrao"] otherwise; the effort is the
    task's. With class routing (not a hand-written cfg["modelos"] entry, which is only a suggestion) the class
    decides, except that a model named in the task and an explicit `esforco:` still win on the dispatch executor.
    """
    partes = t.executor.split()
    nomeado = len(partes) > 1 and partes[0].lower() == cfg.get("dispatch_executor", "codex")
    ef = {"executor": _disp(cfg), "modelo": partes[1] if nomeado else cfg.get("modelo_padrao", ""),
          "esforco": t.esforco, "outro": False}
    if esc and esc.get("classe") and esc.get("origem") != "config":
        ef["outro"] = esc["executor"] != _disp(cfg)
        if ef["outro"]:
            ef["executor"] = esc["executor"]
        if esc["modelo"] and (ef["outro"] or not nomeado):
            ef["modelo"] = esc["modelo"]
        if esc["esforco"] and (ef["outro"] or not t.esforco_explicito):
            ef["esforco"] = esc["esforco"]
    return ef


def run(root: Path, cfg: dict, max_n: int, only: set[str], dry: bool, esperar_cota: bool = False) -> int:
    """Dispatch loop. Exit codes: see the module docstring."""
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
    integradas: list[str] = []    # integrated in this run
    por_fallback: list[str] = []  # ... of which on another executor than the dispatch one (quota fallback or the class's plan 1)
    sem_despacho: list[str] = []  # ready, with a class, on an executor this run has no command for
    por_cota: list[str] = []      # dispatched and sent back to the queue by the quota message

    def feito() -> str:
        partes = []
        if integradas:
            partes.append(f"{len(integradas)} tarefa(s) integrada(s) ({', '.join(integradas)})"
                          + (f", {len(por_fallback)} fora do executor de despacho ({', '.join(por_fallback)})" if por_fallback else ""))
        if stopped:
            partes.append(f"{stopped} parada(s)")
        if sem_despacho:
            partes.append(f"{len(sem_despacho)} com classe não despachada(s) ({', '.join(sem_despacho)})")
        if por_cota:
            partes.append(f"{len(por_cota)} despachada(s) e devolvida(s) à fila por cota ({', '.join(sorted(set(por_cota)))})")
        return "; ".join(partes)

    while True:
        ate = cota_ativa(read_events(root, cfg))
        # with fallback_automatico (on by default), tasks whose class has a plan on another executor still run
        esperam = _esperam_despacho(root, cfg, only, dispatched) if ate and not dry else []
        # nothing ready waits for the dispatch executor: the quota changes nothing, the run ends below (0, 3 or 5)
        if esperam and not _redirecionaveis(root, cfg, only, dispatched):
            for linha in _sugestoes_plano(root, cfg, only) + _avisos_fallback(root, cfg, only):
                say(linha)
            if not esperar_cota:
                say(f"Codex sem cota até {ate}; {feito() or 'nada despachado'}; esperam a cota: {', '.join(esperam)}"
                    " (use --esperar-cota para esperar)")
                return 4
            falta = _quando(agora(), ate) - time.time() + 60
            say(f"Codex sem cota até {ate}; esperando {falta / 60:.0f} min")
            time.sleep(max(falta, 0))
            continue
        tasks = load_tasks(root, cfg)
        # the ledger wins over the file status: a task waiting at a human gate, owned by a session
        # or blocked is not dispatched again even if its file still says `pronta`
        evs_agora = read_events(root, cfg)
        est = estados(tasks, evs_agora, cfg)
        cand = [t for t in ready(tasks, cfg, est) if (not only or t.id in only) and t.id not in dispatched]
        if only:
            for tid in sorted(only - {t.id for t in cand} - dispatched):
                if tid in est and est[tid]["estado"] not in ("fila", "devolvida"):
                    say(f"{tid}: não despachada (estado no ledger: {est[tid]['estado']})")
        batch: list[Task] = []
        escolhas: dict[str, dict] = {}
        for t in cand:
            if len(batch) < max_n and not conflicts(t, batch):
                esc = resolver(root, cfg, t, evs_agora)
                if ate and not dry and not (esc["classe"] and esc["origem"] != "config" and esc["executor"] != _disp(cfg)):
                    continue  # still the dispatch executor's: it waits for the quota, the redirected ones go
                if esc["classe"] and not _despachavel(cfg, esc):
                    # the class resolved to an executor this run cannot start (no command for it in
                    # executores_cmd, or fallback_automatico turned off): hand it to a session
                    say(f"{t.id}: não despachada; {_escolha_txt(esc)}; {_falta_cmd(cfg, esc['executor'])}. "
                        f"Use: {cfg.get('harness_cmd', HARNESS_CMD)} brief {t.id} --sessao <nome>")
                    dispatched.add(t.id)
                    sem_despacho.append(t.id)
                    continue
                escolhas[t.id] = esc
                probs = problemas_ficha(root, cfg, t)
                modelo = _modelo_run(cfg, t, esc)["modelo"]
                if familia_sem_versao(root, cfg, modelo):
                    probs = probs + [f"{t.id}: modelo '{modelo}' é uma família, ou não está em nenhuma tabela, e nenhum models.json legível diz a versão"]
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
            if stopped:
                say(f"fim com tarefa(s) parada(s): {feito()}")
                return 3
            if sem_despacho:
                say(f"fim: {feito()}; passe-as a uma sessão com `brief` ou configure executores_cmd")
                return 5
            say(f"fim: {feito()}" if integradas else "nada pronto para rodar")
            return 0
        say("onda: " + ", ".join(t.id for t in batch))
        if dry:
            return 0
        dispatched.update(t.id for t in batch)
        procs = {}
        for t in batch:
            wt = wt_dir / t.id
            br = f"harness/{t.id}"
            slot = pegar_slot(root, cfg, t.id)
            # another `run` may hold the task, or have finished it since the wave was chosen
            if slot is None or estados(load_tasks(root, cfg), read_events(root, cfg), cfg).get(t.id, {}).get("estado") not in ("fila", "devolvida"):
                _solta(slot and slot["trava"])
                say(f"{t.id}: não despachada, outro processo do harness está com ela ou já a terminou")
                continue
            cfg_t = {**cfg, "_env": slot["env"]}
            try:
                resgatar(root, cfg, t.id, wt, br, say)
                if wt.exists() and not any(wt.iterdir()):
                    wt.rmdir()
                # also when the folder is gone: its record still holds the branch. Not `worktree prune`, which would
                # drop the record of any other worktree whose folder is away (an unplugged disk).
                sh(["git", "worktree", "remove", "--force", str(wt)], root)
                sh(["git", "branch", "-D", br], root)
                git(f'worktree add "{wt}" -b {br} {base}', root)
            except (RuntimeError, OSError) as e:
                nota = f"não foi possível guardar ou recriar o worktree anterior: {_limpa(str(e))[:300]}"
                say(f"{t.id}: {nota}; mova ou apague {wt} à mão; {como_redespachar(cfg, t.id)}")
                log_event(root, cfg, t.id, "bloqueio", "harness", nota)
                _solta(slot["trava"])
                stopped += 1
                continue
            registrar_base(root, cfg, t.id, git("rev-parse HEAD", wt))
            preparar(wt, cfg_t)
            rel = t.path.relative_to(root).as_posix()
            esc = escolhas.get(t.id) or {}
            ef = _modelo_run(cfg, t, esc)
            model, esforco = ef["modelo"], ef["esforco"]
            modelo_cmd, quem, nota = cfg["executor"], cfg.get("executor_name", "executor"), "despachada pelo harness"
            # effort_map translates effort names for the dispatch executor only; a redirected task uses
            # cfg["effort_maps"][<executor>] when there is one, else the plan's effort as written
            emap = cfg.get("effort_map", {})
            if ef["outro"]:
                modelo_cmd, quem = cfg["executores_cmd"][ef["executor"]], ef["executor"]
                emap = cfg.get("effort_maps", {}).get(ef["executor"], {})
            com_classe = bool(esc.get("classe") and esc["origem"] != "config")
            if not com_classe and model:
                nota += f" modelo={model} esforco={esforco}"  # run knows what it starts: retro reads it from here
            if com_classe:
                nota += f" ({esc['origem']}) modelo={model or '—'} esforco={esforco}"
                txt = _escolha_txt(esc)
                if (model, esforco) != (esc["modelo"], esc["esforco"]):
                    # the task's own `executor:` model or `esforco:` won over the class: log what really runs
                    txt += f"; roda com {ef['executor']} · {model or '—'} · {esforco} (a ficha manda)"
                say(f"{t.id}: {txt}")
            cmd = modelo_cmd.format(id=t.id, task_path=rel, effort=emap.get(esforco, esforco),
                                    run_dir=str(run_dir), model=model)
            out = (run_dir / f"{t.id}.log").open("w", encoding="utf-8")
            say(f"{t.id}: executor iniciado em {wt}" + (f" ({ef['executor']} · {model or '—'} · {esforco})" if com_classe else ""))
            log_event(root, cfg, t.id, "pegar", quem, nota)
            procs[t.id] = (subprocess.Popen(cmd, cwd=wt, shell=True, stdout=out, stderr=subprocess.STDOUT, env=slot["env"]), wt, br, out, quem, ef, cfg_t, slot)
        anterior = None
        for tid, (p, wt, br, out, quem, ef, cfg_t, slot) in procs.items():
            _solta(anterior)  # the previous task is done with its slot
            anterior = slot["trava"]
            p.wait()
            out.close()
            texto_log = (run_dir / f"{tid}.log").read_text(encoding="utf-8", errors="replace")
            medida = custo_do_log(cfg, ef["executor"], texto_log, say, tid)

            def custo(resultado: str, nos: list | None = None) -> None:
                if medida is not None:
                    custo_evento(root, cfg, tasks[tid], ef, medida, resultado, nos)

            # the quota message is the dispatch executor's; a redirected task ran somewhere else
            ate = None
            if quem == cfg.get("executor_name", "executor"):
                ate = cota_no_log(texto_log, cfg)
            if ate:
                # not the task's fault: back to the queue, worktree dropped, no Bloqueios copied
                try:
                    resgatar(root, cfg, tid, wt, br, say)
                    sh(["git", "worktree", "remove", "--force", str(wt)], root)
                    sh(["git", "branch", "-D", br], root)
                except (RuntimeError, OSError) as e:
                    nota = f"{COTA_NOTA}{ate}; não foi possível guardar o trabalho parcial: {_limpa(str(e))[:300]}; worktree mantido"
                    say(f"{tid}: {nota}; mova ou apague {wt} à mão; {como_redespachar(cfg, tid)}")
                    log_event(root, cfg, tid, "bloqueio", "harness", nota)
                    custo("cota")
                    stopped += 1
                    continue
                log_event(root, cfg, tid, "devolvida", "harness", f"{COTA_NOTA}{ate}; volta à fila sem contar como falha")
                say(f"{tid}: {COTA_NOTA}{ate}; devolvida à fila")
                custo("cota")
                por_cota.append(tid)
                dispatched.discard(tid)
                continue
            # everything the harness takes from the worktree's task file is captured here, before any check runs
            cap = capturar_ficha(root, cfg, tasks[tid].path, wt, say)
            if cap["status"] != "entregue":
                # bring the block back to the main checkout, so the planner answers it there and `ready` no longer
                # picks the task until it is set to `pronta` again. Only the executor's sections travel, and the
                # planner's file gets `bloqueada` whatever the executor wrote
                tasks[tid].path.write_text(_com_status(cap["texto"], "bloqueada"), encoding="utf-8")
                say(f"{tid}: PAROU (status '{cap['declarado']}'); Bloqueios copiados para {tasks[tid].path}; depois de responder, {como_liberar(cfg, tid)}")
                log_event(root, cfg, tid, "bloqueio", "harness", f"executor parou com status '{cap['declarado']}'; ver Bloqueios na tarefa")
                custo("bloqueio")
                stopped += 1
                continue
            info: dict = {}
            if integrar_worktree(root, cfg_t, tasks[tid].path, cap, wt, br, say, run_dir, info):
                integradas.append(tid)
                if ef["outro"]:
                    por_fallback.append(tid)
            else:
                stopped += 1
            custo(info.get("resultado", "bloqueio"), info.get("nos_brain"))
        _solta(anterior)


def _casa_glob(f: str, g: str) -> bool:
    """A pattern without a slash (or `**/pattern`) is matched against the file name, at any depth; `dir/**`
    matches anything under a folder `dir`, at any depth; any other pattern is fnmatch on the whole path."""
    if g.startswith("**/") and "/" not in g[3:]:
        g = g[3:]
    if "/" not in g:
        return fnmatch.fnmatch(f.rsplit("/", 1)[-1], g)
    if g.endswith("/**") and not any(c in g[:-3] for c in "*?["):
        return ("/" + f).find("/" + g[:-3] + "/") >= 0
    return fnmatch.fnmatch(f, g)


def _sha(b: bytes) -> str:
    import hashlib
    return hashlib.sha256(b).hexdigest()


def fotografar(wt: Path, base_sha: str, fora: set[str] = frozenset(), blobs: bool = False) -> dict[str, dict]:
    """Snapshot of what the worktree changed against the registered base, taken before any command of the task
    runs: {path: {"sha": sha256 of the bytes or None when deleted, "blob": git blob id, "bytes": the bytes}}.
    The red check and the commit use this, never the files as they are after the task's code ran."""
    snap: dict[str, dict] = {}
    for f in alterados_no_wt(wt, base_sha):
        if f in fora:
            continue
        fp = wt / f
        if fp.is_file() and not fp.is_symlink():
            b = fp.read_bytes()
            snap[f] = {"sha": _sha(b), "bytes": b, "blob": sh(["git", "hash-object", "--", f], wt).stdout.strip() if blobs else ""}
        else:
            snap[f] = {"sha": None, "bytes": None, "blob": ""}
    return snap


def mudou_desde(snap: dict[str, dict], wt: Path, base_sha: str, cfg: dict, fora: set[str]) -> list[str]:
    """Paths whose content is no longer the snapshot's (changed, created or removed since), generated reports,
    `restore_generated` and `scope_ignore` noise left out."""
    ign = cfg.get("scope_ignore", []) + cfg.get("relatorios_gerados", [])
    livres = set(cfg.get("restore_generated", [])) | set(fora)
    agora_ = fotografar(wt, base_sha, fora)
    out = []
    for f in sorted(set(snap) | set(agora_)):
        if f in livres or any(fnmatch.fnmatch(f, g) for g in ign):
            continue
        a, b = snap.get(f), agora_.get(f)
        if a is None:
            # not in the snapshot and now differs from the base: created or edited during the verification
            out.append(f)
        elif b is None:
            if a["sha"] is not None or (wt / f).exists():
                out.append(f)  # was changed, now equals the base again (or reappeared)
        elif a["sha"] != b["sha"]:
            out.append(f)
    return out


def versionados_alterados(snap: dict[str, dict], wt: Path, cfg: dict) -> list[str]:
    """`mudou_desde` for the checks that may leave new files behind (a gate's coverage report): tracked files only."""
    vers = {l.strip('"') for c in (["ls-tree", "-r", "--name-only", "HEAD"], ["ls-files"]) for l in sh(["git", *c], wt).stdout.splitlines()}
    return [f for f in mudou_desde(snap, wt, "HEAD", cfg, set()) if f in vers]


def testes_da_tarefa(snap: dict[str, dict], cfg: dict, apagados: bool = False) -> list[str]:
    """Test files (cfg["test_globs"]) the task added or changed against the base (or deleted, with `apagados`),
    task files left out: read from the snapshot taken before the green run, so a test rewritten by the task's code
    is not one of them."""
    tdir = cfg.get("tasks_dir", "docs/tarefas").rstrip("/") + "/"
    globs = cfg.get("test_globs", TEST_GLOBS)
    return sorted(f for f, x in snap.items() if (x["sha"] is None) == apagados and not f.startswith(tdir) and any(_casa_glob(f, g) for g in globs))


AVISO = "aviso: "


def avisos_testes_antigos(root: Path, cfg: dict, snap: dict[str, dict], base_sha: str) -> list[str]:
    """Warnings for whoever accepts: the task changed or deleted tests the base already had."""
    tinha = lambda f: sh(["git", "cat-file", "-e", f"{base_sha}:{f}"], root).returncode == 0
    out = []
    for verbo, apagados in (("altera", False), ("apaga", True)):
        fs = [f for f in testes_da_tarefa(snap, cfg, apagados) if tinha(f)]
        if fs:
            out.append(f"{AVISO}{verbo} teste que já existia na base: {fs}")
    return out


# a red test that never reached an assertion: the module it imports does not exist on the base yet
SO_IMPORT = re.compile(r"ModuleNotFoundError|ImportError|No module named|Cannot find module|ERR_MODULE_NOT_FOUND|Failed to resolve import"
                       r"|unresolved import|cannot find package|no required module provides package|Could not preload resource|Could not resolve (?:script|class)")
ASSERCAO = re.compile(r"AssertionError|AssertionFailed|\bFAIL: |Expected:|assertion .{0,80}failed|(?m:^E\s+assert\b)")


def avisos_vermelho(saidas: list[str]) -> list[str]:
    if saidas and all(SO_IMPORT.search(x) and not ASSERCAO.search(x) for x in saidas):
        return [f"{AVISO}o vermelho do teste novo veio só de erro de import ou de módulo inexistente, não de asserção: "
                "confira se o teste exercita o comportamento"]
    return []


def avisos_da_integracao(root: Path, cfg: dict, tid: str) -> list[str]:
    """The warnings `juntar` wrote in the task's last `integrada` event."""
    nota = next((e["nota"] for e in reversed(read_events(root, cfg)) if e["task"] == tid and e["evento"] == INTEGRADA), "")
    return [AVISO + x for x in nota.split(f"; {AVISO}")[1:]]


VERMELHO_NOTA = "teste novo não falha antes da mudança"
COMMIT_NOTA = "verificada e commitada pelo harness: "


def _cita(cmd: str, f: str) -> bool:
    """Does the command name the file as one of its arguments? Slashes are normalised on both sides and a
    mention inside a comment or inside another word does not count."""
    toks = _tokens(cmd.replace("\\", "/"))
    f = f.replace("\\", "/")
    return any(re.sub(r"^(\./)+", "", tk) == f or tk.endswith("/" + f) for tk in toks)


def criterios_do_teste(t: Task, testes: list[str], cfg: dict) -> Task:
    """The task's criteria tied to its new or changed test files: the tests whose name `test_pattern`
    reads from one of those paths, and the `espera:` checks whose test or command cites one of them.
    `t` must be the planner's task (see `capturar_ficha`), never the worktree's own copy."""
    pat = cfg.get("test_pattern", r"tests/([A-Za-z0-9_]+)\.\w+")
    nomes = {m.group(1) for f in testes for m in [re.search(pat, f.replace("\\", "/"))] if m}
    return Task(id=t.id, path=t.path, tests=[n for n in t.tests if n in nomes],
                checks=[c for c in t.checks if (c[1] and c[1] in nomes) or any(_cita(c[0], f) for f in testes)])


def checar_vermelho(root: Path, cfg: dict, t: Task, wt: Path, say, base_sha: str, snap: dict[str, dict], avisos: list | None = None) -> str:
    """The red-test rule of modules/tasks.md: a new test must fail before the change. '' when satisfied
    (or waived by the planner), else the note the task is returned with.

    The task's new or changed test files alone, as they were in the snapshot taken before the green run, are
    written onto a temporary checkout of the base registered at dispatch. Only the
    criteria tied to those files (`criterios_do_teste`) run there, through `rodar_criterios`, the same path
    that verifies the delivery, and one of them has to fail by itself: a criterion that does not cite the
    new test proves nothing about it, and neither a timeout nor a crash after the success line is a red test.
    `avisos` receives a warning when the red came only from a missing import. `wt` only names the checkout (`<wt>-base`).
    """
    if not cfg.get("exigir_vermelho", True):
        return ""
    # the waiver and the criteria are the planner's: `t` comes from the captured file (`capturar_ficha`), whose
    # frontmatter and criteria are read from the main checkout (or the base branch), never from the worktree
    v = t.vermelho
    if v:
        m = re.match(r"(?i)n\s*/?\s*a\b[\s—–:,-]*(.*)", v)
        motivo = m.group(1).strip() if m else ""
        if not motivo:
            return f"`vermelho: {v}` na ficha não dispensa: escreva `vermelho: n/a — <motivo>`"
        log_event(root, cfg, t.id, "nota", "harness", f"vermelho dispensado na ficha: {motivo}")
        say(f"{t.id}: vermelho dispensado na ficha ({motivo})")
        return ""
    mb = base_sha
    testes = testes_da_tarefa(snap, cfg)
    if not testes:
        return ("sem teste novo ou alterado no diff (test_globs): falta o teste que falha antes da mudança, "
                "ou `vermelho: n/a — <motivo>` na ficha do planejador")
    ligados = criterios_do_teste(t, testes, cfg)
    if not ligados.tests and not ligados.checks:
        return (f"nenhum critério da ficha cita o teste novo {testes}: sem critério que rode esse teste não dá para "
                "conferir que ele falha antes da mudança")
    tmp = wt.parent / f"{t.id}-base"
    if tmp.exists():
        sh(["git", "worktree", "remove", "--force", str(tmp)], root)
    r = sh(["git", "worktree", "add", "--detach", str(tmp), mb], root)
    if r.returncode != 0:
        return f"não foi possível criar o checkout da base para conferir o vermelho: {r.stderr.strip()[:120]}"
    lentos: list[str] = []
    saidas: dict[str, str] = {}
    try:
        preparar(tmp, cfg)
        for f in testes:
            (tmp / f).parent.mkdir(parents=True, exist_ok=True)
            (tmp / f).write_bytes(snap[f]["bytes"])  # the snapshot's bytes, never the worktree's after the green run
        falhas = rodar_criterios(ligados, tmp, {**cfg, "aceitar_queda_ao_sair": True}, None, say=lambda m: None, timeouts=lentos, saidas=saidas)
    finally:
        sh(["git", "worktree", "remove", "--force", str(tmp)], root)
    vermelhos = [f for f in falhas if f not in lentos]
    if not vermelhos:
        return (f"{VERMELHO_NOTA}: os critérios do teste novo passam na base só com {testes}"
                + (f" (TIMEOUT em {lentos} não conta como vermelho)" if lentos else ""))
    log_event(root, cfg, t.id, "nota", "harness", f"vermelho ok: {vermelhos} falham na base com {testes}")
    say(f"{t.id}: vermelho ok ({vermelhos} falham na base)")
    if avisos is not None:
        avisos += avisos_vermelho([saidas[f] for f in vermelhos])
    return ""


def marcar_ficha(p: Path, status: str, resultado: str, texto: str | None = None) -> None:
    """Set `status:` and record the outcome under "Revisão": fills the template line, else adds after the last one."""
    txt = _com_status(texto if texto is not None else p.read_text(encoding="utf-8"), status)
    novo = f"- Resultado: {resultado}"
    modelo = "- Resultado: aceita | devolvida"
    i = txt.rfind(modelo)  # the last one: the planner's "Revisão" comes after the executor's sections
    if i >= 0:
        txt = txt[:i] + novo + txt[i + len(modelo):]
    else:
        ms = list(re.finditer(r"(?m)^- Resultado: .*$", txt))
        if ms:
            txt = txt[:ms[-1].end()] + "\n" + novo + txt[ms[-1].end():]
    p.write_text(txt, encoding="utf-8")


def alterados_no_wt(wt: Path, base_sha: str) -> list[str]:
    """Every path the worktree changed against the commit it started from: committed, staged, unstaged and
    untracked. `git status` alone would miss what a commit made inside the worktree carries."""
    linhas = sh(["git", "diff", "--name-only", "-z", base_sha], wt).stdout.split("\0")  # -z: names as they are, unquoted
    linhas += sh(["git", "ls-files", "--others", "--exclude-standard", "-z"], wt).stdout.split("\0")
    st = iter(sh(["git", "status", "--porcelain", "-uall", "-z"], wt).stdout.split("\0"))
    for l in st:
        linhas.append(l[3:])
        if l[:1] in ("R", "C"):
            next(st, None)  # the name it had before
    return [f for f in dict.fromkeys(linhas) if f]


def proibidos(changed: list[str], cfg: dict, task_rel: str) -> list[str]:
    """Paths no task may touch, whatever its "Pode editar", scope_ignore or shared_append say: `.harness/`
    (config, ledgers) and the task files of other tasks. Tested before the shared registries are allowed."""
    tdir = cfg.get("tasks_dir", "docs/tarefas").rstrip("/") + "/"
    glob = cfg.get("task_glob", "T-*.md")
    bad = []
    for f in changed:
        if f == task_rel:
            continue
        if f.startswith(".harness/") or (f.startswith(tdir) and fnmatch.fnmatch(f.rsplit("/", 1)[-1], glob)):
            bad.append(f)
    return bad


def integrar_worktree(root: Path, cfg: dict, main_task_path: Path, cap: dict, wt: Path, br: str, say, run_dir: Path,
                      info: dict | None = None) -> bool:
    """`_integrar`, giving back to the worktree what it had set aside when the task is not integrated."""
    sobras: dict = {}
    ok = False
    try:
        ok = _integrar(root, cfg, main_task_path, cap, wt, br, say, run_dir, info, sobras)
    finally:
        if not ok and sobras and wt.exists():
            devolver_sobras(cap["task"].id, wt, sobras, say)
    return ok


def _integrar(root: Path, cfg: dict, main_task_path: Path, cap: dict, wt: Path, br: str, say, run_dir: Path,
              info: dict | None, sobras: dict) -> bool:
    """Verify a delivered task in its worktree and, if green and its new test was red on the base, commit it
    there, rebase and fast-forward. The task ends `integrada`: `aceita` is the planner's or the judge's (`aceitar`).

    `cap` is `capturar_ficha`'s capture, taken before this function runs anything: criteria, scope, waiver and the
    text written back come from it, and the worktree's task file is not read here. The harness is the only one
    that commits: a commit already in the worktree blocks the task. There is no shortcut around the checks.

    `info` receives `resultado` (integrada | fora_escopo | verif_falhou | devolvida | conflito) and `nos_brain`;
    `sobras`, the files reverted or dropped on the way (`guardar_sobras`).
    """
    base = cfg.get("base_branch", "main")
    t: Task = cap["task"]
    tid = t.id
    info = info if info is not None else {}
    info["resultado"] = "conflito"
    task_rel = main_task_path.relative_to(root).as_posix()
    ficha_wt = wt / task_rel

    def parar(nota: str) -> bool:
        say(f"{tid}: {nota}; worktree mantido; {como_liberar(cfg, tid)}")
        log_event(root, cfg, tid, "bloqueio", "harness", f"{nota}; worktree mantido")
        info["resultado"] = "fora_escopo"
        return False

    # the base is the one registered at dispatch, and the worktree must still sit on it, on its own branch:
    # HEAD, the branch and the history inside the worktree are the executor's to move
    mb, erro = conferir_base(root, cfg, tid, wt)
    if erro:
        return parar(erro)
    try:
        guardar_sobras(root, tid, wt, gerados_alterados(wt, cfg), sobras)
    except (RuntimeError, OSError) as e:
        return parar(f"não foi possível guardar os arquivos de restore_generated: {_limpa(str(e))[:300]}")
    preparar(wt, cfg)
    restore_generated(wt, cfg)
    changed = alterados_no_wt(wt, mb)
    # sessions and executors close their task in the versioned ledger and may append to the
    # shared registries; those are in scope (merge=union keeps parallel appends), after the forbidden paths
    comuns = cfg.get("shared_append", []) + [cfg.get("ledger", "docs/tarefas/ledger.md")]
    tmp = Task(id=tid, path=ficha_wt, files=t.files + comuns)
    fora = proibidos(changed, cfg, task_rel)
    fora += [f for f in scope_ok(changed, tmp, cfg, task_rel) if f not in fora]
    if fora:
        say(f"{tid}: FORA DO ESCOPO {fora}; worktree mantido; {como_liberar(cfg, tid)}")
        log_event(root, cfg, tid, "bloqueio", "harness", f"fora do escopo {fora}; worktree mantido")
        info["resultado"] = "fora_escopo"
        return False
    # snapshot: paths and bytes of the delivery, fixed before any command of the task runs (brain command,
    # green criteria, red check). The red check and the commit use it; a later difference blocks the task
    so_ficha = {task_rel}
    snap = fotografar(wt, mb, so_ficha, blobs=True)
    avisos = avisos_testes_antigos(root, cfg, snap, mb)

    def alterou() -> list[str]:
        return mudou_desde(snap, wt, mb, cfg, so_ficha)

    info["nos_brain"] = nos_brain(cfg, wt, say, tid)
    falhas = rodar_criterios(t, wt, cfg, run_dir, say=lambda m: None)
    restore_generated(wt, cfg)
    n = len(t.tests) + len(t.checks)
    if falhas:
        say(f"{tid}: critérios falharam {falhas}; saídas em {run_dir}; worktree mantido; {como_liberar(cfg, tid)}")
        log_event(root, cfg, tid, "verificado", "—", f"falhou: testes {falhas} fora []")
        log_event(root, cfg, tid, "bloqueio", "harness", f"critérios falharam {falhas}; saídas em {run_dir}; worktree mantido")
        info["resultado"] = "verif_falhou"
        return False
    log_event(root, cfg, tid, "verificado", "—", f"ok ({n} testes)")
    dif = alterou()
    if dif:
        return parar(f"a verificação alterou arquivos: {dif}")
    nota = checar_vermelho(root, cfg, t, wt, say, mb, snap, avisos)
    if nota:
        # returned, not integrated: the main checkout's task file gets the executor's report and the note,
        # with `status: devolvida`, so `run` does not dispatch it again until the planner answers
        marcar_ficha(main_task_path, "devolvida", f"devolvida pelo harness ({time.strftime('%Y-%m-%d')}): {nota}", cap["texto"])
        log_event(root, cfg, tid, "devolvida", "harness", f"{nota}; worktree mantido")
        say(f"{tid}: DEVOLVIDA: {nota}; worktree mantido")
        info["resultado"] = "devolvida"
        return False
    # the criteria and the tests ran the task's code: what they did to the task file, to the index, to the
    # branch or to the files is not trusted. Everything is checked against the registry and the snapshot again
    _, erro = conferir_base(root, cfg, tid, wt)
    if erro:
        return parar(erro if erro == BRANCH_NOTA else "um comando da verificação commitou no worktree; o harness é quem commita")
    dif = alterou()
    if dif:
        return parar(f"a verificação alterou arquivos: {dif}")
    marcar_ficha(ficha_wt, INTEGRADA, f"integrada pelo harness ({time.strftime('%Y-%m-%d')}); aceite do planejador ou do juiz pendente"
                 f"\n- Testes: {', '.join(t.tests)}", cap["texto"])
    # stage only what belongs to the task, from the snapshot's paths: in-scope files, plus ignored side files
    # (e.g. .uid/.import) whose source file is in scope; engine noise elsewhere is left out
    allowed = tmp.files + [task_rel]
    keep = []
    for f in list(snap) + [task_rel]:
        src = re.sub(r"\.(uid|import)$", "", f)
        if f not in keep and any(overlap(f, a) or overlap(src, a) for a in allowed):
            keep.append(f)
    # reports the criteria just rewrote describe the code being committed: keep them (T-0137)
    keep += [f for f in alterados_no_wt(wt, mb) if relatorio(f, cfg) and f not in keep]
    sh(["git", "add", "--", *keep], wt)
    msg = cfg.get("commit_template", "feat: {titulo} ({id})\n").format(id=tid, titulo=t.titulo, executor_name=cfg.get("executor_name", "executor"))
    if cfg.get("commit_trailer"):
        msg += "\n" + cfg["commit_trailer"]
    # `-- paths` commits those paths only: whatever else a test left staged stays out
    sh(["git", "commit", "-q", "-m", msg, "--", *keep], wt, check=True)
    # the harness's commit and the base it sits on; `juntar` updates both when it rebases
    feito = {"sha": git("rev-parse HEAD", wt), "pai": mb}

    def desfazer() -> None:
        # undo the harness's own commit: the worktree is again a delivered, uncommitted task on a registered
        # base, and `integrar` runs every check from the start (a commit found in a worktree is never trusted).
        # A branch that is not on that commit any more was moved by someone else: left as it is, on the base of the
        # dispatch, so that the next `integrar` blocks it
        if not _no_commit(root, wt, br, feito["sha"]):
            return
        sh(["git", "reset", "-q", "--soft", feito["pai"]], wt)
        ficha_wt.write_text(cap["texto"], encoding="utf-8")
        if feito["pai"] != mb:
            registrar_base(root, cfg, tid, feito["pai"])  # the rebase moved the work onto a newer base

    # what was committed is the snapshot, blob by blob: a file swapped between the last check and `git add` is caught
    arvore = dict(reversed(l.split("\t", 1)) for l in sh(["git", "ls-tree", "-r", "-z", "HEAD"], wt).stdout.split("\0") if "\t" in l)
    trocados = [f for f in keep if f in snap and not relatorio(f, cfg)
                and (arvore.get(f, "").split(" ")[-1] if f in arvore else "") != snap[f]["blob"]]
    if trocados:
        desfazer()
        return parar(f"a verificação alterou arquivos: {trocados} (o conteúdo commitado não era o conferido)")
    # information for whoever reads the ledger, never a proof: `integrar` re-verifies every time
    log_event(root, cfg, tid, "nota", "harness", f"{COMMIT_NOTA}{feito['sha']}")
    for a in avisos:
        log_event(root, cfg, tid, "nota", "harness", a)
    ok = False
    try:
        ok = juntar(root, cfg, cap, wt, br, base, task_rel, say, feito, run_dir, info, avisos, sobras)
    finally:  # also when the gate is interrupted: the worktree goes back to a delivered task
        if not ok:
            desfazer()
    if ok:
        info["resultado"] = INTEGRADA
    return ok


def _no_commit(root: Path, wt: Path, br: str, sha: str) -> bool:
    """Is the worktree on its own branch, and that branch on this commit?"""
    ref = f"refs/heads/{br}"
    return (sh(["git", "rev-parse", "HEAD", "--symbolic-full-name", "HEAD"], wt).stdout.split() == [sha, ref]
            and sh(["git", "rev-parse", "-q", "--verify", ref], root).stdout.strip() == sha)


def _limpar(wt: Path) -> None:
    sh(["git", "reset", "-q", "--hard", "HEAD"], wt)
    sh(["git", "clean", "-fdq"], wt)


VOLTAS_MERGE = 3  # how many times a base that moves during the checks is followed


def juntar(root: Path, cfg: dict, cap: dict, wt: Path, br: str, base: str, task_rel: str, say, feito: dict, run_dir: Path,
           info: dict, avisos: list[str], sobras: dict) -> bool:
    """Rebase the harness's commit on base, check the result (`conferir_rebaseado`) and fast-forward base to that
    very commit. A base that moves meanwhile starts it over, up to VOLTAS_MERGE times. `integrada` is said, and the
    worktree removed, only after the commit is confirmed to be in base."""
    tid = cap["task"].id
    ficha = root / task_rel

    def falhou(nota: str) -> bool:
        say(f"{tid}: {nota}; worktree mantido; {como_liberar(cfg, tid)}")
        log_event(root, cfg, tid, "bloqueio", "harness", f"{nota}; worktree mantido")
        return False

    if not _no_commit(root, wt, br, feito["sha"]):
        return falhou("o worktree não está no commit do harness antes do merge")
    # leftovers the task did not own (engine noise the config declares: imports, uids, regenerated files) would
    # block the rebase: copied, then dropped. Anything else here appeared after the checks and gets a rescue branch
    ruido = cfg.get("scope_ignore", []) + cfg.get("relatorios_gerados", []) + cfg.get("restore_generated", [])
    restos = _pendentes(wt)
    try:
        if any((wt / f).is_dir() or (wt / f).is_symlink() or not any(fnmatch.fnmatch(f, g) for g in ruido) for f in restos):
            resgatar(root, cfg, tid, wt, br, say)
        guardar_sobras(root, tid, wt, [f for f in restos if not (wt / f).is_dir()], sobras)
    except (RuntimeError, OSError) as e:
        return falhou(f"não foi possível guardar o que sobrou no worktree: {_limpa(str(e))[:300]}")
    _limpar(wt)
    # why the criteria's first run does not speak for the commit yet, and the base it ran on
    motivo = f"passavam com arquivos fora do commit {_resumo(restos)}" if restos else ""
    conferida = feito["pai"]
    for _ in range(VOLTAS_MERGE):
        antes = git(f"rev-parse refs/heads/{base}", root, check=False)
        r = sh(["git", "rebase", antes], wt)
        if r.returncode != 0:
            sh(["git", "rebase", "--abort"], wt)
            return falhou(f"conflito ao rebasear em {base}")
        tip = git("rev-parse HEAD", wt, check=False)
        # the branch must be exactly one commit, the harness's, on top of base
        if git(f"rev-parse {tip}~1", root, check=False) != antes or not _no_commit(root, wt, br, tip):
            return falhou("o branch da tarefa não é o commit do harness sobre a base; nada foi integrado")
        feito.update(sha=tip, pai=antes)
        if antes != conferida:
            motivo = "; ".join(x for x in (motivo, f"passavam antes de {base} andar") if x)
        if motivo or cfg.get("gate_cmd"):
            nota = conferir_rebaseado(root, cfg, cap["task"], wt, br, tip, motivo, run_dir, say, info)
            if _no_commit(root, wt, br, tip):
                _limpar(wt)  # only what the checks themselves left: the tree was clean before them
            if nota:
                try:
                    nota += f"; commit testado em {resgatar(root, cfg, tid, wt, br, say, tip)}"
                except RuntimeError:
                    nota += f"; commit testado: {tip}"
                return falhou(nota)
            conferida, motivo = antes, ""
        if git(f"rev-parse refs/heads/{base}", root, check=False) != antes:
            say(f"{tid}: {base} andou durante a conferência; rebaseando de novo")
            continue
        if git("rev-parse --abbrev-ref HEAD", root, check=False) != base:
            return falhou(f"o checkout principal saiu de {base}")
        # the commit carries the planner's file as it was captured, plus the executor's sections: it supersedes the
        # main checkout's copy, unless that one was edited since
        salvo = ficha.read_bytes() if ficha.exists() else None
        if salvo is not None and ficha.read_text(encoding="utf-8") != cap["plano"]:
            return falhou(f"{task_rel} mudou no checkout principal durante a conferência")
        if sh(["git", "diff", "--quiet", "--", task_rel], root).returncode != 0:
            sh(["git", "checkout", "--", task_rel], root)
        r = sh(["git", "merge", "--ff-only", tip], root)
        if r.returncode != 0:
            if salvo is not None:
                ficha.write_bytes(salvo)
            if git(f"rev-parse refs/heads/{base}", root, check=False) != antes:
                continue
            return falhou(f"merge ff falhou: {r.stderr.strip()}")
        break
    else:
        return falhou(f"{base} andou {VOLTAS_MERGE} vezes durante a conferência; nada foi integrado")
    if sh(["git", "merge-base", "--is-ancestor", tip, f"refs/heads/{base}"], root).returncode != 0:
        return falhou(f"o commit do harness ({tip[:7]}) não está em {base} depois do merge; nada foi integrado")
    head = git("rev-parse --short HEAD", root)
    say(f"{tid}: INTEGRADA em {base} ({head}); falta o aceite: {cfg.get('harness_cmd', HARNESS_CMD)} aceitar {tid}")
    for a in avisos:
        say(f"{tid}: {a}")
    if sobras:
        say(f"{tid}: fora do commit, descartado: {_resumo(sobras)}; cópias em {_pasta_sobras(sobras)}")
        log_event(root, cfg, tid, "nota", "harness", f"fora do commit, descartado ao integrar: {_resumo(sobras)}; cópias em {_pasta_sobras(sobras)}; lista completa em .harness/runs/sobras/{tid}-*.txt")
    log_event(root, cfg, tid, INTEGRADA, "harness", "; ".join([f"commit {head}; aceite do planejador ou do juiz pendente"] + avisos))
    sh(["git", "worktree", "remove", "--force", str(wt)], root)
    sh(["git", "branch", "-d", br], root)
    if cfg.get("auto_push"):
        sh(["git", "push", "-q"], root)
    return True


def conferir_rebaseado(root: Path, cfg: dict, t: Task, wt: Path, br: str, tip: str, motivo: str, run_dir: Path, say, info: dict) -> str:
    """Check the commit that is about to enter base: the task's criteria again when `motivo` says why their first
    run does not speak for it (base moved, files left out of the commit), then cfg["gate_cmd"]. '' when green and the worktree still is that commit, else the reason."""
    tid = t.id
    try:
        preparar(wt, cfg)  # base may have brought new dependencies, and the worktree was just cleaned
    except subprocess.TimeoutExpired:
        return "prepare passou do tempo depois do rebase"
    restore_generated(wt, cfg)
    feitos = []
    nota = ""
    if motivo:
        falhas = rodar_criterios(t, wt, cfg, run_dir, say=lambda m: None)
        feitos.append(f"{len(t.tests) + len(t.checks)} testes depois do rebase")
        if falhas:
            nota = f"critérios falharam depois do rebase {falhas}: {motivo}; saídas em {run_dir}"
    if not nota and cfg.get("gate_cmd"):
        nota = rodar_gate(tid, wt, cfg, run_dir / f"{tid}.gate.log")
        feitos.append("gate ok")
    if nota:
        info["resultado"] = "verif_falhou"
        log_event(root, cfg, tid, "verificado", "—", f"falhou: {nota}")
        return nota
    restore_generated(wt, cfg)
    if not _no_commit(root, wt, br, tip):
        return "a conferência depois do rebase moveu o branch ou commitou no worktree"
    dif = versionados_alterados({}, wt, cfg)
    if dif:
        return f"a conferência depois do rebase alterou arquivos versionados: {dif}"
    log_event(root, cfg, tid, "verificado", "—", f"ok ({', '.join(feitos)})")
    say(f"{tid}: conferida sobre a base atual ({', '.join(feitos)})")
    return ""


def cmd_integrar(root: Path, cfg: dict, tasks: dict, tid: str) -> int:
    """Integrate a delivered task whose worktree the run kept (scope or test stop), without re-dispatching."""
    if tid not in tasks:
        print(f"{tid} não existe")
        return 1
    wt = root / cfg.get("worktrees_dir", ".harness/worktrees") / tid
    if not wt.exists():
        print(f"{tid}: sem worktree em {wt}")
        return 1
    say = lambda m: print(f"[{time.strftime('%H:%M:%S')}] {m}", flush=True)
    # no "merge only" path: whatever is in the worktree is verified again (planner's criteria, red test, scope),
    # and a commit already there blocks the task. A note in the ledger proves nothing
    cap = capturar_ficha(root, cfg, tasks[tid].path, wt, say)
    if cap["status"] != "entregue":
        print(f"{tid}: status no worktree é '{cap['declarado']}', não 'entregue'"
              + (" (o harness parou no meio de uma integração)" if cap["declarado"] == INTEGRADA else "") + f"; {como_redespachar(cfg, tid)}")
        return 1
    run_dir = root / ".harness" / "runs" / time.strftime("%Y%m%d-%H%M%S")
    run_dir.mkdir(parents=True, exist_ok=True)
    info: dict = {}
    ok = integrar_worktree(root, cfg, tasks[tid].path, cap, wt, f"harness/{tid}", say, run_dir, info)
    custo_resultado(root, cfg, tid, info.get("resultado", "conflito"), info.get("nos_brain"))
    return 0 if ok else 1


# ------------------------------------------------------------------ ledger

EVENTOS = {"pegar", "progresso", "portao", "bloqueio", "entregue", INTEGRADA, "aceita", "devolvida", "nota", "custo", "verificado", "base"}
ESTADO_EV = {"pegar", "progresso", "portao", "bloqueio", "entregue", INTEGRADA, "aceita", "devolvida"}
SO_HARNESS = {"custo", "verificado", INTEGRADA, "base"}  # not accepted by `log`: written by the harness's own commands
LINHA_MD = re.compile(r"^- (\d{4}-\d\d-\d\d \d\d:\d\d) · (\S+) · (\S+) · (.*?) · (.*)$")


@functools.lru_cache(maxsize=None)  # every ledger event asks for it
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

    aceita | integrada (merged by the harness, waits for `aceitar` or `devolver`) | esperando (gate H*,
    waits for the user) | rodando (owner) | bloqueada | entregue | devolvida | fila (ready, nobody on it)
    | segurada (deps not released: see `liberam`)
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
        # a `devolvida` or `bloqueio` logged after the accept undoes it, even while the file still says `aceita`
        desfeito = bool(e and e["evento"] in ("devolvida", "bloqueio"))
        if (t.status in DONE and not desfeito) or (e and e["evento"] == "aceita"):
            st = "aceita"
        elif (e and e["evento"] == INTEGRADA) or (t.status == INTEGRADA and not (e and e["evento"] in ("devolvida", "bloqueio"))):
            st = INTEGRADA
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
        elif t.status == "devolvida":
            st = "devolvida"
        out[t.id] = {"estado": st, "dono": dono, "ultimo": ult_any.get(t.id), "evento": e}
    lib = liberam(cfg)
    for t in tasks.values():
        if out[t.id]["estado"] in ("fila", "devolvida"):
            falta = [d for d in t.deps if out.get(d, {}).get("estado") not in lib]
            if falta:
                out[t.id]["estado"] = "segurada"
                out[t.id]["falta"] = falta
    return out


def _arquivos_citados(txt: str) -> list[str]:
    cand = re.findall(r"`([^`]+)`", txt) + re.findall(r"(?<![\w/])((?:docs|content|game|tests|tools)/[^\s,;()`]+)", txt)
    return sorted({c.rstrip(".") for c in cand if "/" in c})


# ------------------------------------------------------------------ commands

def cmd_log(root: Path, cfg: dict, tasks: dict, tid: str, evento: str, nota: str, sessao: str) -> int:
    if evento not in EVENTOS - SO_HARNESS:
        print(f"evento inválido: {evento} (use {sorted(EVENTOS - SO_HARNESS)})")
        return 1
    if tid not in tasks and tid != "-":
        print(f"{tid} não existe em {cfg.get('tasks_dir')}")
        return 1
    quem = _limpa(sessao or os.environ.get("HARNESS_SESSAO", "")).strip().lower()
    if quem == "harness" or _limpa(nota).strip().lower().startswith(COMMIT_NOTA.strip().lower()[:-1]):
        print("`log` não grava como sessão `harness` nem notas com o prefixo reservado do harness "
              f"(\"{COMMIT_NOTA.strip()}\"): essas só os comandos do harness escrevem")
        return 1
    if evento == "pegar" and tid in tasks:
        # the base of the red check of a session that commits as it goes (`base_da_sessao`)
        ini = git("rev-parse HEAD", root, check=False)
        if ini:
            log_event(root, cfg, tid, "nota", "harness", f"inicio={ini}")
    if evento == "aceita" and tid in tasks:
        evs = read_events(root, cfg)
        if estados(tasks, evs, cfg)[tid]["estado"] != INTEGRADA and not _verificada(evs, tid):
            print(f"aviso: {tid} aceita sem verificação anterior do harness (fica no ledger)")
            log_event(root, cfg, tid, "nota", "harness", "aceita por `log` sem verificação anterior do harness")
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


def base_da_sessao(root: Path, cfg: dict, tid: str) -> tuple[str, bool]:
    """(commit a session's work is compared with, whether it is a recorded starting point).

    On a branch: where it left the base branch. On the base branch: HEAD when the session first took the task (`log
    pegar`) since the last accept. Without either, HEAD, which only shows uncommitted work."""
    head = git("rev-parse HEAD", root)
    mb = git(f"merge-base HEAD {cfg.get('base_branch', 'main')}", root, check=False)
    if mb and mb != head:
        return mb, True
    ini = ""
    for e in read_events(root, cfg):
        if e["task"] == tid and e["evento"] == "aceita":
            ini = ""
        m = re.match(r"inicio=([0-9a-f]{40})$", e["nota"]) if e["task"] == tid and e["sessao"] == "harness" else None
        if m and not ini and sh(["git", "merge-base", "--is-ancestor", m.group(1), "HEAD"], root).returncode == 0:
            ini = m.group(1)
    return (ini, True) if ini else (head, False)


def exigir_para_aceitar(root: Path, cfg: dict, t: Task, integrada: bool) -> str:
    """What `run` demands before integrating and a session's accept would otherwise skip: a runnable criterion, a
    test that was red before the change (or the planner's `vermelho: n/a — <motivo>`) and cfg["gate_cmd"].
    '' when satisfied, else the reason. A task the harness integrated already had its red test checked."""
    say = lambda m: print(m, flush=True)
    dispensa = re.match(r"(?i)n\s*/?\s*a\b[\s—–:,-]*[^\s—–:,-]", t.vermelho)
    if not t.tests and not t.checks and not dispensa:
        return "nenhum critério executável: cite um teste ou um comando, ou escreva `vermelho: n/a — <motivo>` na ficha"
    if not integrada:
        base, marcada = base_da_sessao(root, cfg, t.id)
        # other tasks may have landed since: only this task's files count
        snap = {f: x for f, x in fotografar(root, base).items() if any(overlap(f, a) for a in t.files)}
        if cfg.get("exigir_vermelho", True) and not t.vermelho and not marcada and not testes_da_tarefa(snap, cfg):
            return ("vermelho não calculável: nenhum teste do escopo difere de HEAD e o ledger não tem o commit em que a sessão começou "
                    "(`log <id> pegar` grava); se já foi conferido à mão, escreva `vermelho: n/a — <motivo>` na ficha")
        avisos = avisos_testes_antigos(root, cfg, snap, base)
        nota = checar_vermelho(root, cfg, t, main_root(root) / cfg.get("worktrees_dir", ".harness/worktrees") / t.id, say, base, snap, avisos)
        if nota:
            return nota
        for a in avisos:
            say(f"{t.id}: {a}")
            log_event(root, cfg, t.id, "nota", "harness", a)
    if cfg.get("gate_cmd"):
        antes = fotografar(root, "HEAD")
        nota = rodar_gate(t.id, root, cfg, main_root(root) / ".harness" / "runs" / "verificar" / f"{t.id}.gate.log")
        dif = [] if nota else versionados_alterados(antes, root, cfg)
        if nota or dif:
            return nota or f"o gate alterou arquivos versionados: {dif}"
    return ""


def cmd_verificar(root: Path, cfg: dict, tasks: dict, tid: str, aceitar: bool, prepare: bool, sessao: str,
                  dry: bool = False) -> int:
    t = tasks.get(tid)
    if not t:
        print(f"{tid} não existe")
        return 1
    if aceitar and main_root(root).resolve() != root:
        # the accept is judged by the planner's criteria and waiver, not by the copy in the session's worktree
        plano = _texto_planejador(main_root(root), cfg, main_root(root) / t.path.relative_to(root))
        t = parse_texto(plano, t.path, cfg) if plano else t
    sobras: dict = {}
    guardar_sobras(root, tid, root, gerados_alterados(root, cfg), sobras)
    if sobras:
        print(f"{tid}: restore_generated reverte {_resumo(sobras)}; cópias em {_pasta_sobras(sobras)}")
    if dry:  # run the criteria only: no scope, no ledger, no acceptance
        falhas = rodar_criterios(t, root, cfg, None)
        restore_generated(root, cfg)
        for m in t.manual:
            print(f"  conferir à mão: {m[:110]}")
        print(f"{tid}: {'ok' if not falhas else 'falhou: ' + str(falhas)} (dry-run, nada registrado)")
        return 1 if falhas else 0
    if prepare:
        preparar(root, cfg)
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
        integrada = estados(tasks, read_events(root, cfg), cfg)[tid]["estado"] == INTEGRADA
        motivo = exigir_para_aceitar(root, cfg, t, integrada)
        if motivo:
            log_event(root, cfg, tid, "nota", "harness", f"aceite recusado: {motivo}")
            print(f"{tid}: não aceita: {motivo}")
            return 1
        for a in avisos_da_integracao(root, cfg, tid) if integrada else []:
            print(f"{tid}: {a}")
        marcar_ficha(t.path, "aceita", f"aceita ({time.strftime('%Y-%m-%d')})")
        log_event(root, cfg, tid, "aceita", sessao or "master", "verificar PASSOU")
        custo_resultado(root, cfg, tid, "aceita")
        print(f"{tid}: aceita (status no arquivo atualizado; falta o commit)")
    return 0


def _quem(sessao: str) -> str:
    return sessao or os.environ.get("HARNESS_SESSAO", "") or "master"


def _verificada(evs: list[dict], tid: str) -> bool:
    """Did `verificar` pass, with at least one test, since the task was last taken, returned or blocked?"""
    ok = False
    for e in evs:
        if e["task"] == tid and e["evento"] in ("pegar", "devolvida", "bloqueio"):
            ok = False
        elif e["task"] == tid and e["evento"] == "verificado":
            ok = bool(re.match(r"ok \((?!0 )", e["nota"]))
    return ok


def cmd_aceitar(root: Path, cfg: dict, tasks: dict, tid: str, nota: str, sessao: str, sem_verificacao: str | None = None) -> int:
    """The planner or the judge accepts an integrated (or delivered) task: ledger and task file. A delivered task
    that no command verified needs `--sem-verificacao "<motivo>"`, which the ledger records."""
    t = tasks.get(tid)
    if not t:
        print(f"{tid} não existe")
        return 1
    evs = read_events(root, cfg)
    st = estados(tasks, evs, cfg)[tid]["estado"]
    if st == "aceita":
        print(f"{tid}: já está aceita")
        return 0
    if st not in (INTEGRADA, "entregue"):
        print(f"{tid}: estado '{st}'; só se aceita tarefa integrada ou entregue")
        return 1
    if st == "entregue":
        h = cfg.get("harness_cmd", HARNESS_CMD)
        if _verificada(evs, tid):
            nota = f"{nota or 'aceita depois da revisão'} (sem integração: vermelho e gate não conferidos)"
        elif _limpa(sem_verificacao or ""):
            nota = "; ".join(x for x in (f"sem verificação: {_limpa(sem_verificacao)}", nota) if x)
        else:
            print(f"{tid}: entregue, mas nunca verificada nem integrada. Rode `{h} verificar {tid} --aceitar`, ou aceite sem teste "
                  f"dizendo por quê: {h} aceitar {tid} --sem-verificacao \"<motivo>\"")
            return 1
    for a in avisos_da_integracao(root, cfg, tid) if st == INTEGRADA else []:
        print(f"{tid}: {a}")
    quem = _quem(sessao)
    marcar_ficha(t.path, "aceita", f"aceita ({time.strftime('%Y-%m-%d')}) por {quem}" + (f": {_limpa(nota)}" if nota else ""))
    log_event(root, cfg, tid, "aceita", quem, nota or "aceita depois da revisão")
    custo_resultado(root, cfg, tid, "aceita")
    if st == "entregue":
        print(f"  aviso: {tid} estava só entregue, sem integração do harness: {nota}")
    dep = [o.id for o in tasks.values() if tid in o.deps]
    print(f"{tid}: aceita (ledger e ficha; falta commitar a ficha)" + (f"; libera {', '.join(dep)}" if dep else ""))
    return 0


def cmd_devolver(root: Path, cfg: dict, tasks: dict, tid: str, nota: str, sessao: str) -> int:
    """The planner or the judge returns an integrated (or delivered) task: ledger and task file."""
    t = tasks.get(tid)
    if not t:
        print(f"{tid} não existe")
        return 1
    if not _limpa(nota):
        print("uso: harness.py devolver T-NNNN \"<nota: o que está errado>\"")
        return 1
    st = estados(tasks, read_events(root, cfg), cfg)[tid]["estado"]
    if st not in (INTEGRADA, "entregue"):
        print(f"{tid}: estado '{st}'; só se devolve tarefa integrada ou entregue (para as outras: log {tid} devolvida)")
        return 1
    quem = _quem(sessao)
    marcar_ficha(t.path, "devolvida", f"devolvida ({time.strftime('%Y-%m-%d')}) por {quem}: {_limpa(nota)}")
    log_event(root, cfg, tid, "devolvida", quem, nota)
    custo_resultado(root, cfg, tid, "devolvida")
    print(f"{tid}: devolvida (ledger e ficha)." + (" O commit integrado continua na base:" if st == INTEGRADA else "")
          + " escreva a resposta na ficha, ponha `status: pronta`, commite e rode de novo, ou abra uma tarefa de correção")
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
    est = estados(tasks, read_events(root, cfg), cfg)
    lib = liberam(cfg)
    h = cfg.get("harness_cmd", HARNESS_CMD)
    for tid in ids:  # notes, not problems: where the task stands on integration and acceptance
        if est[tid]["estado"] == INTEGRADA:
            print(f"{tid}: nota: integrada, sem aceite ({h} aceitar {tid} | devolver {tid} \"<nota>\")")
        for d in tasks[tid].deps:
            if d in est and est[d]["estado"] == INTEGRADA and INTEGRADA not in lib:
                print(f"{tid}: nota: depende de {d}, integrada e ainda não aceita; só despacha depois de `aceitar {d}`")
    if not cfg.get("gate_cmd"):
        print("aviso: sem gate_cmd na config, só os testes citados na ficha rodam antes de integrar (modules/setup.md)")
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


# ------------------------------------------------------------------ models and routing (modules/models.md)

def _disp(cfg: dict) -> str:
    return cfg.get("dispatch_executor") or "codex"


def _json_dados(root: Path, cfg: dict, chave: str, nome: str) -> dict | None:
    """data/<nome> next to the skill, or cfg[chave] (absolute, ~ or relative to the project root). None if absent."""
    v = cfg.get(chave)
    p = Path(os.path.expanduser(v)) if v else DATA_DIR / nome
    if not p.is_absolute():
        p = root / p
    if not p.is_file():
        return None
    try:
        d = json.loads(p.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError) as e:
        print(f"({p.name} ignorado: {e})", file=sys.stderr)
        return None
    return d if isinstance(d, dict) else None


def _versao(modelo: str) -> tuple[int, ...]:
    """'claude-opus-5-6' -> (5, 6), 'gpt-6.2-sol' -> (6, 2). A date suffix (20261221, 2026-12-21) is not a version."""
    return tuple(int(n) for n in re.findall(r"\d+", re.sub(r"-\d{4}-?\d{2}-?\d{2}\b", "", modelo)))


def _mais_novos(models: dict | None) -> dict[str, str]:
    """{familia: exact id of its newest version in models.json}."""
    novos: dict[str, str] = {}
    for e in (models or {}).get("entradas", []):
        f, m = e.get("familia"), e.get("modelo")
        if f and m and (f not in novos or _versao(m) > _versao(novos[f])):
            novos[f] = m
    return novos


def _familias(root: Path, cfg: dict, models: dict | None = None) -> dict[str, str]:
    """{familia: newest id}: the project's table first, the skill's own for what it lacks (absent or broken file too)."""
    models = models or _json_dados(root, cfg, "models_path", "models.json")
    return {**_mais_novos(_json_dados(root, {}, "models_path", "models.json")), **_mais_novos(models)}


def familia_sem_versao(root: Path, cfg: dict, modelo: str) -> bool:
    """A name without a version ('sol') that no table can explain: it must never reach an executor. With the skill's
    table readable the name is known not to be a family, so a project's own model (`llama-local`) goes through."""
    if not modelo or re.search(r"\d", modelo) or _mais_novos(_json_dados(root, {}, "models_path", "models.json")):
        return False
    do_projeto = (_json_dados(root, cfg, "models_path", "models.json") or {}).get("entradas", [])
    return not any(modelo in (e.get("familia"), e.get("modelo")) for e in do_projeto)


def dados_modelos(root: Path, cfg: dict) -> tuple[dict | None, dict | None]:
    """models.json and routing.json. A plan that names a family ('opus') comes back with its newest version."""
    models, routing = _json_dados(root, cfg, "models_path", "models.json"), _json_dados(root, cfg, "routing_path", "routing.json")
    novos = _familias(root, cfg, models)
    for rota in ((routing or {}).get("classes") or {}).values():
        for p in (rota.get("planos") or []) + ([rota["fallback"]] if rota.get("fallback") else []):
            p["modelo"] = novos.get(p.get("modelo", ""), p.get("modelo", ""))
    return models, routing


def familias_na_config(root: Path, cfg: dict) -> None:
    """The same for the config: modelo_padrao and modelos.<tipo>.modelo may name a family. Exact ids stay as written."""
    novos = _familias(root, cfg)
    alvos = [(cfg, "modelo_padrao")] + [(m, "modelo") for m in cfg.get("modelos", {}).values() if isinstance(m, dict)]
    for d, k in alvos:
        if d.get(k) in novos:
            d[k] = novos[d[k]]


def _fora_da_tabela(models: dict) -> list[str]:
    """Models that ran on this machine and models.json does not have: a newer version of a known family, or a new family.

    Read from the tail of the most recent Claude Code and Codex transcripts; nothing leaves the machine.
    """
    novos = _mais_novos(models)
    conhecidos = {e.get("modelo") for e in models.get("entradas", [])}
    casa = Path.home()
    pastas = (Path(os.environ.get("CLAUDE_CONFIG_DIR") or casa / ".claude") / "projects",
              Path(os.environ.get("CODEX_HOME") or casa / ".codex") / "sessions")
    vistos: set[str] = set()
    for pasta in pastas:
        arqs = []
        for p in pasta.rglob("*.jsonl") if pasta.is_dir() else ():
            try:
                arqs.append((p.stat().st_mtime, p))
            except OSError:
                continue
        for _, p in sorted(arqs, key=lambda x: x[0], reverse=True)[:40]:
            try:
                with p.open("rb") as f:
                    f.seek(max(0, f.seek(0, 2) - 262144))
                    txt = f.read().decode("utf-8", "replace")
            except OSError:
                continue
            for linha in txt.splitlines():
                if '"model"' not in linha:
                    continue
                try:
                    d = json.loads(linha)
                except json.JSONDecodeError:
                    continue  # the first line of the tail is usually cut
                # where a run records its model: message.model (Claude Code), payload.model (Codex)
                for campo in ("message", "payload"):
                    v = d.get(campo) if isinstance(d, dict) else None
                    m = re.match(r"(?:claude|gpt)-[\w.\-]+", str(v.get("model") or "")) if isinstance(v, dict) else None
                    if m:
                        vistos.add(m.group(0))
    out = []
    for m in sorted(vistos - conhecidos):
        fam = next((f for f in novos if f in re.split(r"[-.]", m)), "")
        if not fam:
            out.append(f"{m}: rodou nesta máquina e a família não está no models.json")
        elif _versao(m) > _versao(novos[fam]):
            out.append(f"{m}: versão mais nova que {novos[fam]}, já rodou nesta máquina e falta no models.json")
    return out


def indisponivel(cfg: dict, executor: str, evs: list[dict]) -> str:
    """Why an executor cannot take work now ('' when it can).

    Not enabled: cfg["executores"] exists and does not set it true (without the key, every executor counts
    as enabled). Out of quota: the ledger's quota note, the same one `run` writes and waits on.
    """
    hab = cfg.get("executores")
    if isinstance(hab, dict) and not hab.get(executor):
        return "não habilitado na config"
    if executor == _disp(cfg):
        ate = cota_ativa(evs)
        if ate:
            return f"cota até {ate}"
    return ""


def _custo(e: dict) -> float | None:
    """Ordering proxy, USD of output per benchmark task: preco_out × tokens_medios. None when either is missing."""
    if e.get("preco_out") is None or e.get("tokens_medios") is None:
        return None
    return e["preco_out"] * e["tokens_medios"] / 1e6


def _entrada(models: dict | None, modelo: str, esforco: str) -> dict:
    for e in (models or {}).get("entradas", []):
        if e.get("modelo") == modelo and e.get("esforco") == esforco:
            return e
    return {}


def _por_piso(models: dict, routing: dict, rota: dict, cfg: dict, evs: list[dict]) -> dict | None:
    """Cheapest (or most capable) measured model × effort at or above the class floor, on an available executor."""
    piso = rota.get("piso_index")
    if piso is None:
        return None
    met = routing.get("index_metodologia")
    aceitos = {k: v.get("esforcos") for k, v in models.get("executores", {}).items() if isinstance(v, dict)}
    novos = _mais_novos(models)
    cand = []
    for e in models.get("entradas", []):
        if e.get("familia") and e.get("modelo") != novos.get(e["familia"]):
            continue  # a superseded version stays in the file for the cost history only
        if e.get("status") != "medido" or e.get("index") is None or e["index"] < piso or _custo(e) is None:
            continue
        if met and e.get("index_metodologia") != met:
            continue  # never compare across methodologies
        ex = e.get("executor", "")
        if indisponivel(cfg, ex, evs) or (aceitos.get(ex) and e.get("esforco") not in aceitos[ex]):
            continue
        cand.append(e)
    if not cand:
        return None
    if rota.get("preferencia") == "capacidade":
        return min(cand, key=lambda e: (-e["index"], _custo(e)))
    return min(cand, key=lambda e: (_custo(e), -e["index"]))


def resolver(root: Path, cfg: dict, t: Task, evs: list[dict] | None = None) -> dict:
    """Executor, model and effort for a task, and where the choice came from.

    1. cfg["modelos"][tipo] with a hand-written executor/modelo/esforco (today's behaviour; it wins)
    2. the task's class (`classe:` in the task, or cfg["modelos"][tipo]["classe"]) through routing.json and
       models.json: the cheapest measured model × effort whose index reaches the class floor
    3. the first of the class's `planos` whose executor is available
    4. cfg["modelo_padrao"]
    Without a class the answer is step 1 or empty, exactly as before the data files existed.
    """
    m = cfg.get("modelos", {}).get(t.tipo, {})
    esc = {"executor": m.get("executor", ""), "modelo": m.get("modelo", ""), "esforco": m.get("esforco", ""),
           "origem": "", "classe": "", "pulos": [], "index": None}
    escrito = any(esc[k] for k in ("executor", "modelo", "esforco"))
    classe = t.classe or m.get("classe", "")
    if escrito or not classe:
        esc["origem"] = "config" if escrito else ""
        esc["classe"] = classe if escrito else ""
        return esc
    esc["classe"] = classe
    if evs is None:
        evs = read_events(root, cfg)
    models, routing = dados_modelos(root, cfg)
    rota = ((routing or {}).get("classes") or {}).get(classe)
    if rota is None:
        esc["pulos"].append("sem routing.json" if routing is None else f"classe '{classe}' não está no routing.json")
    else:
        e = _por_piso(models, routing, rota, cfg, evs) if models else None
        if e:
            esc.update(executor=e["executor"], modelo=e["modelo"], esforco=e["esforco"], index=e["index"],
                       origem=f"routing (index {e['index']} ≥ piso {rota['piso_index']})")
            return esc
        planos = rota.get("planos") or ([rota["fallback"]] if rota.get("fallback") else [])
        for i, p in enumerate(planos, 1):
            motivo = indisponivel(cfg, p.get("executor", ""), evs)
            if motivo:
                esc["pulos"].append(f"{p.get('executor')} indisponível: {motivo}")
                continue
            esc.update(executor=p.get("executor", ""), modelo=p.get("modelo", ""), esforco=p.get("esforco", ""),
                       index=_entrada(models, p.get("modelo", ""), p.get("esforco", "")).get("index"), origem=f"plano {i}")
            return esc
        if not planos:
            esc["pulos"].append(f"classe '{classe}' sem planos")
    esc.update(executor=_disp(cfg), modelo=cfg.get("modelo_padrao", ""), esforco=t.esforco, origem="padrão")
    return esc


def _escolha_txt(esc: dict) -> str:
    """'classe implementacao · codex indisponível: cota até 18:00 → plano 2 claude-code · claude-sonnet-5-5 · high'"""
    alvo = " · ".join(x for x in (esc["executor"], esc["modelo"], esc["esforco"]) if x) or "—"
    return " · ".join([f"classe {esc['classe']}"] + esc["pulos"]) + f" → {esc['origem']} {alvo}"


def _fallback(cfg: dict) -> bool:
    """fallback_automatico is on unless the config says false."""
    return bool(cfg.get("fallback_automatico", True))


def _despachavel(cfg: dict, esc: dict) -> bool:
    """Can `run` start this choice? The dispatch executor always; another one with fallback_automatico
    (on by default) and a command for it in cfg["executores_cmd"]."""
    if esc["executor"] == _disp(cfg) or esc["origem"] == "config":
        return True
    return _fallback(cfg) and esc["executor"] in cfg.get("executores_cmd", {})


def _falta_cmd(cfg: dict, executor: str) -> str:
    """Why `run` cannot start a task on this executor."""
    if not _fallback(cfg):
        return "fallback_automatico desligado na config"
    return f"falta configurar executores_cmd.{executor} na config para o run despachar no {executor}"


def _prontas_com_classe(root: Path, cfg: dict, only: set[str]) -> list[tuple[Task, dict]]:
    tasks = load_tasks(root, cfg)
    evs = read_events(root, cfg)
    est = estados(tasks, evs, cfg)
    out = []
    for t in ready(tasks, cfg, est):
        if only and t.id not in only:
            continue
        esc = resolver(root, cfg, t, evs)
        if esc["classe"] and esc["origem"] != "config" and esc["executor"] != _disp(cfg):
            out.append((t, esc))
    return out


def _redirecionaveis(root: Path, cfg: dict, only: set[str], feitas: set[str]) -> list[str]:
    """Ready tasks that `run` may start on another executor while the dispatch executor is out of quota."""
    if not _fallback(cfg):
        return []
    return [t.id for t, esc in _prontas_com_classe(root, cfg, only) if t.id not in feitas and _despachavel(cfg, esc)]


def _esperam_despacho(root: Path, cfg: dict, only: set[str], feitas: set[str]) -> list[str]:
    """Ready tasks that are the dispatch executor's when it has quota: no class, a hand-written config,
    or a class whose choice without the quota note is that executor."""
    tasks = load_tasks(root, cfg)
    evs = read_events(root, cfg)
    est = estados(tasks, evs, cfg)
    sem_cota = [e for e in evs if not e.get("nota", "").startswith(COTA_NOTA)]
    out = []
    for t in ready(tasks, cfg, est):
        if (only and t.id not in only) or t.id in feitas:
            continue
        esc = resolver(root, cfg, t, sem_cota)
        if not esc["classe"] or esc["origem"] == "config" or esc["executor"] == _disp(cfg):
            out.append(t.id)
    return out


def _sugestoes_plano(root: Path, cfg: dict, only: set[str]) -> list[str]:
    h = cfg.get("harness_cmd", HARNESS_CMD)
    return [f"{t.id}: {_escolha_txt(esc)}; para seguir sem esperar: {h} brief {t.id} --sessao <nome>"
            for t, esc in _prontas_com_classe(root, cfg, only)]


def _avisos_fallback(root: Path, cfg: dict, only: set[str]) -> list[str]:
    """One warning per executor the fallback would use but `run` has no command for."""
    if not _fallback(cfg):
        return []
    faltam = sorted({esc["executor"] for _, esc in _prontas_com_classe(root, cfg, only)
                     if esc["executor"] not in cfg.get("executores_cmd", {})})
    return [f"AVISO: fallback_automatico está ligado, mas {_falta_cmd(cfg, ex)}; por isso o run só sugere o plano acima"
            for ex in faltam]


def cmd_modelos(root: Path, cfg: dict, verificar: bool) -> int:
    models, routing = dados_modelos(root, cfg)
    if routing is None:
        print("sem " + ("models.json nem " if models is None else "") + "routing.json (ver modules/models.md); as tarefas usam cfg[\"modelos\"] e modelo_padrao")
        return 1 if verificar else 0
    if models is None:
        print("sem models.json legível (ver modules/models.md): o run segue os planos do routing.json; " + (
            "as famílias usam a tabela da skill" if _familias(root, cfg) else "as famílias são recusadas, porque nenhuma tabela diz a versão"))
        if verificar:
            return 1
        models = {}
    if verificar:
        return _modelos_verificar(models, routing, cfg)
    evs = read_events(root, cfg)
    print(f"models.json atualizado em {models.get('atualizado_em', '?')} · routing.json em {routing.get('atualizado_em', '?')}"
          f" · metodologia {routing.get('index_metodologia') or '—'}")
    for ex in sorted({p.get("executor", "") for r in routing.get("classes", {}).values() for p in r.get("planos", [])} | set(models.get("executores", {}))):
        motivo = indisponivel(cfg, ex, evs)
        print(f"executor {ex}: {'indisponível (' + motivo + ')' if motivo else 'disponível'}")
    print(f"\n{'classe':14} {'piso':>4} {'pref':10} {'origem':30} {'executor':12} {'modelo':20} {'esforço':7} {'index':>5}")
    for classe, rota in routing.get("classes", {}).items():
        esc = resolver(root, cfg, Task(id="-", path=root, classe=classe), evs)
        piso = rota.get("piso_index")
        print(f"{classe:14} {'—' if piso is None else piso:>4} {rota.get('preferencia', '—'):10} {esc['origem'][:30]:30} "
              f"{esc['executor'] or '—':12} {esc['modelo'] or '—':20} {esc['esforco'] or '—':7} {'—' if esc['index'] is None else esc['index']:>5}")
        for pulo in esc["pulos"]:
            print(f"{'':14} pulou: {pulo}")
    return 0


def _modelos_verificar(models: dict, routing: dict, cfg: dict) -> int:
    dias = cfg.get("modelos_validade_dias", 60)
    novos = _mais_novos(models)
    avisos = []

    def velho(data: str) -> bool:
        try:
            return (time.time() - time.mktime(time.strptime(data, "%Y-%m-%d"))) / 86400 > dias
        except (ValueError, TypeError):
            return True

    execs = models.get("executores", {})
    mets: dict[str, int] = {}
    for e in models.get("entradas", []):
        nome = f"{e.get('modelo')} × {e.get('esforco')}"
        if velho(e.get("coletado_em")) and e.get("modelo") == novos.get(e.get("familia"), e.get("modelo")):
            avisos.append(f"{nome}: coletado em {e.get('coletado_em') or '?'}, há mais de {dias} dias")
        if e.get("status") != "medido":
            avisos.append(f"{nome}: status '{e.get('status')}' (só 'medido' entra na escolha por piso)")
        if e.get("index") is not None:
            mets[e.get("index_metodologia") or "?"] = mets.get(e.get("index_metodologia") or "?", 0) + 1
        aceitos = (execs.get(e.get("executor")) or {}).get("esforcos")
        if e.get("executor") not in execs:
            avisos.append(f"{nome}: executor '{e.get('executor')}' não está em executores")
        elif aceitos and e.get("esforco") not in aceitos:
            avisos.append(f"{nome}: esforço não aceito pelo executor {e.get('executor')} ({', '.join(aceitos)})")
    if len(mets) > 1:
        avisos.append("metodologias misturadas no index: " + ", ".join(f"{k} ({n})" for k, n in sorted(mets.items()))
                      + "; compare só entradas da mesma")
    met = routing.get("index_metodologia")
    if met and mets and met not in mets:
        avisos.append(f"routing.json usa '{met}', que nenhuma entrada medida tem")
    if not met and any(r.get("piso_index") is not None for r in routing.get("classes", {}).values()):
        avisos.append("routing.json tem piso_index mas não diz index_metodologia")
    if velho(routing.get("atualizado_em")):
        avisos.append(f"routing.json atualizado em {routing.get('atualizado_em') or '?'}, há mais de {dias} dias")
    for classe, rota in routing.get("classes", {}).items():
        if not rota.get("planos"):
            avisos.append(f"classe {classe}: sem planos")
        for i, p in enumerate(rota.get("planos", []), 1):
            if not _entrada(models, p.get("modelo", ""), p.get("esforco", "")):
                avisos.append(f"classe {classe} plano {i}: {p.get('modelo')} × {p.get('esforco')} não está no models.json")
        if len({p.get("executor") for p in rota.get("planos", [])}) < 2:
            avisos.append(f"classe {classe}: todos os planos no mesmo executor; sem segundo plano se ele ficar indisponível")
    avisos += _fora_da_tabela(models)
    for a in avisos:
        print(a)
    print(f"modelos verificar: {len(avisos)} avisos")
    return 1 if avisos else 0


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
    h = cfg.get("harness_cmd", HARNESS_CMD)
    s = sessao or "<nome>"
    evs = read_events(root, cfg)
    ev = estados(tasks, evs, cfg)[tid]
    esc = resolver(root, cfg, t, evs)
    linhas = [
        f"Sessão `{s}` para **{t.id}: {t.titulo}**",
        f"Tipo {t.tipo or '—'} · executor {t.executor or '—'} · portão {t.portao or '—'} · estado {ev['estado']}",
        f"Modelo sugerido para o tipo: {_modelo(cfg, t)}",
    ]
    if esc["classe"]:
        # a task or type with a class: say what was chosen, from where, and what was skipped
        linhas[-1] = "Modelo sugerido: " + (" · ".join(x for x in (esc["executor"], esc["modelo"], esc["esforco"]) if x) or "—")
        linhas.append(f"Escolha: {_escolha_txt(esc)}" if esc["origem"] != "config" else f"Escolha: classe {esc['classe']} → config (cfg modelos.{t.tipo})")
        if esc["executor"] == "claude-code":
            # the project's table first, then the skill's own, like the plan's version
            fam = next((e["familia"] for d in (cfg, {}) for e in (_json_dados(root, d, "models_path", "models.json") or {}).get("entradas", [])
                        if e.get("modelo") == esc["modelo"] and e.get("familia")), esc["modelo"])
            linhas.append(f"Subagent do Claude Code: passe `model: {fam}` e `effort: {esc['esforco']}` na chamada Agent")
    linhas += [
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
        f"- ao começar: `{h} log {t.id} pegar \"<plano>" + (f" modelo={esc['modelo']} esforco={esc['esforco']}" if esc["classe"] and esc["modelo"] else "") + f"\" --sessao {s}`",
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
          (INTEGRADA, "Integradas, esperando aceite"), ("entregue", "Entregues sem revisão"), ("devolvida", "Devolvidas"), ("fila", "Na fila"), ("segurada", "Seguradas")]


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
    h = cfg.get("harness_cmd", HARNESS_CMD)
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
            acao = f"master: responder o bloqueio ({ev.get('nota', '')}); {como_liberar(cfg, t.id)}"
        elif st == "entregue":
            acao = f"master: {h} verificar {t.id} --aceitar"
        elif st == INTEGRADA:
            acao = f"master ou juiz: revisar o commit e {h} aceitar {t.id} [nota] | {h} devolver {t.id} \"<nota>\""
        elif st == "devolvida" and t.status != "pronta":
            acao = f"master: responder a devolução na ficha ({ev.get('nota', '')[:90]}) e voltar a tarefa para pronta"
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
    zero = lambda: {"tarefas": 0, "aceitas": 0, "integradas": 0, "devolvidas": 0, "verif_falhou": 0,
                    "turnos": 0.0, "contexto": 0.0, "creditos": 0.0, "juiz": 0.0}
    # a quota return is not the task's fault and is not counted as returned
    devolvida = lambda e: e["evento"] == "devolvida" and not e["nota"].startswith(COTA_NOTA)
    por: dict[str, dict] = {}
    for t in tasks.values():
        r = por.setdefault(t.tipo or "—", zero())
        r["tarefas"] += 1
        r["aceitas"] += est[t.id]["estado"] == "aceita"
        r["integradas"] += est[t.id]["estado"] == INTEGRADA
    for e in evs:
        t = tasks.get(e["task"])
        if not t:
            continue
        r = por[t.tipo or "—"]
        if devolvida(e):
            r["devolvidas"] += 1
        elif e["evento"] == "verificado" and e["nota"].startswith("falhou"):
            r["verif_falhou"] += 1
        elif e["evento"] == "custo":
            for k in ("turnos", "contexto", "creditos"):
                r[k] += _num(e["nota"], k)
    print(f"{'tipo':12} {'tarefas':>7} {'aceitas':>7} {'integr':>6} {'devolv':>6} {'verif✗':>6} {'turnos':>7} {'ctx(k)':>7} {'créditos':>9}")
    for tipo, r in sorted(por.items(), key=lambda x: -x[1]["tarefas"]):
        print(f"{tipo:12} {r['tarefas']:7d} {r['aceitas']:7d} {r['integradas']:6d} {r['devolvidas']:6d} {r['verif_falhou']:6d} "
              f"{r['turnos']:7.0f} {r['contexto']:7.0f} {r['creditos']:9.0f}")
    # the same counters by model + effort: what calibrates data/routing.json (modules/models.md).
    # Events are walked in order; each one goes to the (model, effort) that held the task at that moment:
    # the pair of the latest `pegar`. A `pegar` without `modelo=`, and anything before the first `pegar`, gets
    # what `run` would start today (marked ~): the task's `executor:` line, else modelo_padrao, and its effort.
    vig: dict[str, tuple[str, str, bool]] = {}
    for t in tasks.values():
        ef = _modelo_run(cfg, t, resolver(root, cfg, t, evs))
        vig[t.id] = (ef["modelo"] or "—", ef["esforco"], False)
    estimado = dict(vig)
    pm: dict[tuple, dict] = {}
    rodou: dict[str, set] = {}
    for e in evs:
        if e["task"] not in tasks or e["evento"] == "base":  # the dispatch record is bookkeeping, not history of a model
            continue
        mm = re.search(r"\bmodelo=(\S+)", e["nota"])
        if e["evento"] == "pegar":
            if mm and mm.group(1) != "—":
                me = re.search(r"\besforco=(\S+)", e["nota"])
                vig[e["task"]] = (mm.group(1), me.group(1) if me else "—", True)
            else:  # someone took the task without saying the model: back to the ~ estimate, not the previous pair
                vig[e["task"]] = estimado[e["task"]]
            rodou.setdefault(e["task"], set()).add(vig[e["task"]])
        r = pm.setdefault(vig[e["task"]], zero())
        if devolvida(e):
            r["devolvidas"] += 1
        elif e["evento"] == "verificado" and e["nota"].startswith("falhou"):
            r["verif_falhou"] += 1
        r["juiz"] += _num(e["nota"], "juiz")
    for t in tasks.values():
        # a task counts once for each pair it ran on (or its ~ pair when the ledger names none);
        # its final state goes to the pair that held it last
        for par in rodou.get(t.id) or {vig[t.id]}:
            pm.setdefault(par, zero())["tarefas"] += 1
        r = pm.setdefault(vig[t.id], zero())
        r["aceitas"] += est[t.id]["estado"] == "aceita"
        r["integradas"] += est[t.id]["estado"] == INTEGRADA
    print(f"\n{'modelo':24} {'esforço':7} {'tarefas':>7} {'aceitas':>7} {'integr':>6} {'devolv':>6} {'verif✗':>6} {'juiz':>5}")
    for (modelo, esforco, medido), r in sorted(pm.items(), key=lambda x: -x[1]["tarefas"]):
        print(f"{('' if medido else '~') + modelo:24} {esforco:7} {r['tarefas']:7d} {r['aceitas']:7d} {r['integradas']:6d} "
              f"{r['devolvidas']:6d} {r['verif_falhou']:6d} {r['juiz']:5.0f}")
    if any(not k[2] for k in pm):
        print("~ sem `modelo=` no ledger: é o que o run despacharia hoje, não o que rodou")
    print("devolv não conta as devoluções por cota; uma tarefa conta em cada modelo + esforço em que rodou")
    resumo = custo_resumo(root, cfg)
    if resumo:
        print(f"\n{resumo}; detalhe: {cfg.get('harness_cmd', HARNESS_CMD)} custo")
    return 0


# ------------------------------------------------------------------ cost ledger (modules/custo.md)

RETRABALHO = {"devolvida", "verif_falhou", "fora_escopo"}  # attempts whose spend bought nothing
GRUPO_CLASSE = {"implementacao": "feature", "refatoracao": "feature", "bug-simples": "fix", "bug-complexo": "fix"}
TOKENS = ("tokens_in", "tokens_out", "tokens_cache_read", "tokens_cache_write")


def custo_path(root: Path, cfg: dict) -> Path:
    return main_root(root) / cfg.get("ledger_custo", ".harness/ledger-custo.jsonl")


def ler_custo(root: Path, cfg: dict) -> list[dict]:
    p = custo_path(root, cfg)
    out = []
    for line in (p.read_text(encoding="utf-8").splitlines() if p.exists() else []):
        try:
            ev = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(ev, dict) and ev.get("task"):
            out.append(ev)
    return out


def _custo_append(root: Path, cfg: dict, ev: dict) -> dict:
    """Append-only: an outcome that changes later is a new `resultado` event, never an edit."""
    ev = {"id": str(uuid.uuid4()), "ts": time.strftime("%Y-%m-%d %H:%M:%S"), **ev}
    p = custo_path(root, cfg)
    p.parent.mkdir(parents=True, exist_ok=True)
    with p.open("a", encoding="utf-8") as f:
        f.write(json.dumps(ev, ensure_ascii=False) + "\n")
    return ev


def _json_objs(texto: str):
    """JSON objects in an executor log: the whole text as one document, else one object per line (JSONL)."""
    try:
        d = json.loads(texto.strip())
        yield from (d if isinstance(d, list) else [d])
        return
    except (json.JSONDecodeError, ValueError):
        pass
    for line in texto.splitlines():
        line = line.strip()
        if line.startswith("{"):
            try:
                yield json.loads(line)
            except json.JSONDecodeError:
                continue


def _parse_codex_json(texto: str) -> dict | None:
    """`codex exec --json`: JSONL whose `turn.completed` events carry
    usage {input_tokens, cached_input_tokens, output_tokens, reasoning_output_tokens}.
    cached_input_tokens is taken as part of input_tokens (OpenAI's usage convention), so the uncached
    input is the difference; reasoning tokens are part of output_tokens. No cache-write count is reported.
    """
    tot = {"input_tokens": 0, "cached_input_tokens": 0, "output_tokens": 0}
    achou = False
    for o in _json_objs(texto):
        if isinstance(o, dict) and o.get("type") == "turn.completed" and isinstance(o.get("usage"), dict):
            achou = True
            for k in tot:
                tot[k] += int(o["usage"].get(k) or 0)
    if not achou:
        return None
    return {"tokens_in": max(tot["input_tokens"] - tot["cached_input_tokens"], 0), "tokens_out": tot["output_tokens"],
            "tokens_cache_read": tot["cached_input_tokens"], "tokens_cache_write": None, "usd_executor": None}


def _parse_claude_json(texto: str) -> dict | None:
    """`claude -p --output-format json` (or stream-json): the last `result` object, with
    usage {input_tokens, output_tokens, cache_read_input_tokens, cache_creation_input_tokens} and
    total_cost_usd (the executor's own client-side estimate, kept as usd_executor).
    `usage` covers the main loop: tokens of nested subagents are only in total_cost_usd.
    """
    res = [o for o in _json_objs(texto) if isinstance(o, dict) and isinstance(o.get("usage"), dict)
           and (o.get("type") == "result" or "total_cost_usd" in o)]
    if not res:
        return None
    u = res[-1]["usage"]
    return {"tokens_in": int(u.get("input_tokens") or 0), "tokens_out": int(u.get("output_tokens") or 0),
            "tokens_cache_read": int(u.get("cache_read_input_tokens") or 0),
            "tokens_cache_write": int(u.get("cache_creation_input_tokens") or 0),
            "usd_executor": res[-1].get("total_cost_usd")}


CUSTO_PARSERS = {"codex-json": _parse_codex_json, "claude-json": _parse_claude_json}


def custo_do_log(cfg: dict, executor: str, texto: str, say, tid: str) -> dict | None:
    """Token usage read from the executor's log by cfg["custo_parser"][<executor>]. None without a parser
    (nothing is recorded, as before the cost ledger existed) or when the log carries no usage."""
    cp = cfg.get("custo_parser")
    nome = cp.get(executor) if isinstance(cp, dict) else (cp if executor == _disp(cfg) else None)
    if not nome:
        return None
    if nome not in CUSTO_PARSERS:
        say(f"{tid}: custo_parser '{nome}' desconhecido (use {sorted(CUSTO_PARSERS)}); custo não registrado")
        return None
    m = CUSTO_PARSERS[nome](texto)
    if m is None:
        say(f"{tid}: custo não registrado: o log do executor não traz uso de tokens no formato {nome}")
    return m


def calcular_usd(models: dict | None, modelo: str, esforco: str, m: dict) -> dict:
    """US$ of a measurement from models.json prices (USD per million tokens).

    usd is None without a price or without the in/out split (a bare total: usd_min/usd_max bound it, nothing
    is apportioned). usd_estimado marks an approximation: cache charged as input for want of a cache price,
    or a model with a long-prompt tier (`faixa_longa`) whose requests may have crossed the threshold, which
    a run total cannot tell, so the short tier is used.
    """
    e = _entrada(models, modelo, esforco) or next((x for x in (models or {}).get("entradas", []) if x.get("modelo") == modelo), {})
    out = {"usd": None, "usd_estimado": False}
    pin, pout = e.get("preco_in"), e.get("preco_out")
    if pin is None or pout is None:
        return out
    pcr, pcw = e.get("preco_cache_read"), e.get("preco_cache_write")
    tin, tout = m.get("tokens_in"), m.get("tokens_out")
    cr, cw = m.get("tokens_cache_read") or 0, m.get("tokens_cache_write") or 0
    if tin is None or tout is None:
        total = m.get("tokens_total") or 0
        out["usd_min"] = round(total * min(pin, pout, pcr if pcr is not None else pin) / 1e6, 6)
        out["usd_max"] = round(total * max(pin, pout, pcw if pcw is not None else pin) / 1e6, 6)
        return out
    if (cr and pcr is None) or (cw and pcw is None):
        out["usd_estimado"] = True
    faixa = e.get("faixa_longa") or {}
    if faixa.get("acima_de_tokens_entrada") and tin + cr + cw > faixa["acima_de_tokens_entrada"]:
        out["usd_estimado"] = True
    out["usd"] = round((tin * pin + tout * pout + cr * (pcr if pcr is not None else pin)
                        + cw * (pcw if pcw is not None else pin)) / 1e6, 6)
    return out


def _proxima_tentativa(root: Path, cfg: dict, tid: str) -> int:
    return max([int(e.get("tentativa") or 0) for e in ler_custo(root, cfg) if e["task"] == tid] or [0]) + 1


def _classe(cfg: dict, t: Task) -> str:
    return t.classe or cfg.get("modelos", {}).get(t.tipo, {}).get("classe", "")


def custo_evento(root: Path, cfg: dict, t: Task, ef: dict, m: dict, resultado: str, nos: list | None,
                 fonte: str = "executor-json", tentativa: int = 0, braco: str = "") -> dict:
    """One cost event for one attempt of a task. Lives only in the cost ledger; the task id is the cross-reference."""
    med = {k: m.get(k) for k in TOKENS}
    partes = [v for v in med.values() if v is not None]
    med["tokens_total"] = m.get("tokens_total") if m.get("tokens_total") is not None else (sum(partes) if partes else None)
    ev = {"tipo": "custo", "task": t.id, "tentativa": tentativa or _proxima_tentativa(root, cfg, t.id),
          "executor": ef.get("executor") or None, "modelo": ef.get("modelo") or None, "esforco": ef.get("esforco") or None,
          "classe": _classe(cfg, t) or None, **med,
          **calcular_usd(dados_modelos(root, cfg)[0], ef.get("modelo") or "", ef.get("esforco") or "", med),
          "usd_executor": m.get("usd_executor"), "fonte_medida": fonte, "nos_brain": nos,
          "braco": braco or t.braco or None, "resultado": resultado or None}
    return _custo_append(root, cfg, ev)


def custo_resultado(root: Path, cfg: dict, tid: str, resultado: str, nos: list | None = None) -> None:
    """The outcome of the task's latest attempt changed (integrada, aceita, devolvida...). Does nothing, and
    creates no file, when the cost ledger has no attempt of the task."""
    ts = [int(e.get("tentativa") or 0) for e in ler_custo(root, cfg) if e["task"] == tid and e.get("tipo") == "custo"]
    if ts:
        ev = {"tipo": "resultado", "task": tid, "tentativa": max(ts), "resultado": resultado}
        if nos is not None:
            ev["nos_brain"] = nos
        _custo_append(root, cfg, ev)


def nos_brain(cfg: dict, wt: Path, say, tid: str) -> list | None:
    """Brain nodes the task's changes touch, from cfg["brain_touched_cmd"] ({base}, {head}), run in the
    worktree before the checks (the command must see uncommitted changes, as `brain.mjs touched` does). Accepts JSON ({"nodes": [...]} or a list) or text (`nodes: a, b`, or ids by line or comma).
    None without the command or when it fails: nothing else depends on it."""
    cmd = cfg.get("brain_touched_cmd")
    if not cmd:
        return None
    try:
        base = sh(["git", "merge-base", "HEAD", cfg.get("base_branch", "main")], wt).stdout.strip()
        head = sh(["git", "rev-parse", "HEAD"], wt).stdout.strip()
        r = sh(_expande(cmd.format(base=base, head=head), cfg), wt, timeout=cfg.get("brain_timeout", 120))
        txt = r.stdout.strip()
        if r.returncode != 0:  # a failed command says nothing about the nodes: null, never an empty list
            raise RuntimeError(f"saída {r.returncode}: {(r.stderr or txt).strip()[:120]}")
        try:
            d = json.loads(txt)
        except json.JSONDecodeError:
            m = re.search(r"(?m)^nodes:\s*(.*)$", txt)
            ns = re.split(r"[,\n]", m.group(1) if m else txt)
        else:
            if isinstance(d, dict) and d.get("ok") is False:
                raise RuntimeError(f"ok:false {str(d.get('errors') or '')[:120]}")
            ns = d.get("nodes") if isinstance(d, dict) else d
            if not isinstance(ns, list):
                raise RuntimeError("JSON sem lista de nós")
        return sorted({str(n).strip() for n in ns if str(n).strip() and str(n).strip() != "(none)"})
    except Exception as e:  # the cost event is still written, with nos_brain null
        say(f"{tid}: brain_touched_cmd falhou ({e}); nos_brain fica null")
        return None


def tentativas(root: Path, cfg: dict) -> list[dict]:
    """Cost events folded by (task, attempt): tokens and US$ summed, the latest outcome, the nodes."""
    out: dict[tuple, dict] = {}
    for e in ler_custo(root, cfg):
        k = (e["task"], int(e.get("tentativa") or 0))
        a = out.setdefault(k, {"task": k[0], "tentativa": k[1], "tokens": 0, "usd": 0.0, "sem_usd": 0, "estimado": 0,
                               "usd_min": 0.0, "usd_max": 0.0, "eventos": 0, "resultado": None, "nos": None,
                               "classe": None, "braco": None, "modelo": None, "esforco": None, "executor": None})
        if e.get("tipo") == "resultado":
            a["resultado"] = e.get("resultado") or a["resultado"]
        else:
            a["eventos"] += 1
            a["tokens"] += e.get("tokens_total") or 0
            if e.get("usd") is None:
                a["sem_usd"] += 1
                a["usd_min"] += e.get("usd_min") or 0
                a["usd_max"] += e.get("usd_max") or 0
            else:
                a["usd"] += e["usd"]
            a["estimado"] += bool(e.get("usd_estimado"))
            for c in ("classe", "braco", "modelo", "esforco", "executor", "resultado"):
                a[c] = e.get(c) or a[c]
        if e.get("nos_brain") is not None:
            a["nos"] = sorted(set(a["nos"] or []) | set(e["nos_brain"]))
    return [a for a in out.values() if a["eventos"]]


def custo_resumo(root: Path, cfg: dict) -> str:
    ts = tentativas(root, cfg)
    if not ts:
        return ""
    total = sum(a["usd"] for a in ts)
    re_ = sum(a["usd"] for a in ts if a["resultado"] in RETRABALHO)
    return (f"custo: US$ {total:.4f} em {len(ts)} tentativa(s) de {len({a['task'] for a in ts})} tarefa(s), "
            f"{sum(a['tokens'] for a in ts)} tokens; retrabalho US$ {re_:.4f} ({100 * re_ / total if total else 0:.0f}%)")


def _por_tarefa(ts: list[dict], tasks: dict, est: dict, evs: list[dict] | None = None) -> dict[str, dict]:
    """Per task: its attempts, class, arm, nodes, tokens, US$, rework US$, and the rework counters:
    `devolv` (returns: the task ledger's `devolvida` events, quota returns left out, or the cost ledger's
    returned attempts, whichever is larger) and `juiz` (judge rounds, `juiz=N` in the task ledger)."""
    out: dict[str, dict] = {}
    for a in sorted(ts, key=lambda a: (a["task"], a["tentativa"])):
        t = out.setdefault(a["task"], {"tents": [], "classe": None, "braco": None, "nos": set()})
        t["tents"].append(a)
        t["classe"] = a["classe"] or t["classe"]
        t["braco"] = a["braco"] or t["braco"]
        t["nos"] |= set(a["nos"] or [])
    for tid, t in out.items():
        # the task ledger wins: a `devolvida` logged after the accept counts. The cost ledger's own outcome is
        # used only for a task the task ledger says nothing about (measurements recorded by hand)
        e = est.get(tid)
        t["aceita"] = e["estado"] == "aceita" if e and e.get("evento") else bool(e and e["estado"] == "aceita") or t["tents"][-1]["resultado"] == "aceita"
        reais = [a for a in t["tents"] if a["resultado"] != "cota"]  # a quota return is not an attempt at the task
        t["aceita_1a"] = t["aceita"] and len(reais) == 1
        t["tokens"] = sum(a["tokens"] for a in t["tents"])
        t["usd"] = sum(a["usd"] for a in t["tents"])
        t["sem_usd"] = sum(a["sem_usd"] for a in t["tents"])
        t["retrabalho"] = sum(a["usd"] for a in t["tents"] if a["resultado"] in RETRABALHO)
        meus = [e for e in evs or [] if e["task"] == tid]
        t["devolv"] = max(sum(e["evento"] == "devolvida" and not e["nota"].startswith(COTA_NOTA) for e in meus),
                          sum(a["resultado"] == "devolvida" for a in t["tents"]))
        t["juiz"] = sum(_num(e["nota"], "juiz") for e in meus)
    return out


def _linhas_custo(titulo: str, grupos: dict[str, list[dict]], total: float) -> None:
    falta = False
    print(f"\n{titulo:28} {'tarefas':>7} {'aceitas':>7} {'tent':>4} {'devolv':>6} {'juiz':>4} {'tokens':>10} {'US$':>9} {'US$/aceita':>10} {'retrab US$':>10} {'%':>4}")
    for nome, ts in sorted(grupos.items(), key=lambda x: -sum(t["usd"] for t in x[1])):
        usd, ac, re_ = sum(t["usd"] for t in ts), sum(t["aceita"] for t in ts), sum(t["retrabalho"] for t in ts)
        sem = sum(t["sem_usd"] for t in ts)
        print(f"{nome[:28]:28} {len(ts):7d} {ac:7d} {sum(len(t['tents']) for t in ts):4d} {sum(t['devolv'] for t in ts):6d} "
              f"{sum(t['juiz'] for t in ts):4.0f} {sum(t['tokens'] for t in ts):10d} "
              f"{usd:9.4f}{'*' if sem else ' '}{(f'{usd / ac:.4f}' if ac and not sem else '—'):>10} {re_:10.4f} {100 * re_ / usd if usd else 0:4.0f}")
        falta = falta or bool(sem)
    if falta:
        print("  * há medida sem US$ no grupo: o US$ mostrado é só o das medidas com preço e US$/aceita fica '—'")


def cmd_custo(root: Path, cfg: dict, tasks: dict, a) -> int:
    sub = a.args[0] if a.args else ""
    if sub == "registrar":
        return _custo_registrar(root, cfg, tasks, a)
    if sub not in ("", "ab"):
        print("uso: harness.py custo [registrar T-NNNN --tokens N ... | ab]")
        return 1
    ts = tentativas(root, cfg)
    if not ts:
        print(f"sem eventos de custo em {custo_path(root, cfg).as_posix()} (ver modules/custo.md: custo_parser ou `custo registrar`)")
        return 0
    evs = read_events(root, cfg)
    est = estados(tasks, evs, cfg)
    pt = _por_tarefa(ts, tasks, est, evs)
    if sub == "ab":
        return _custo_ab(cfg, pt)
    total = sum(x["usd"] for x in ts)
    print(f"{len(ts)} tentativa(s) de {len(pt)} tarefa(s) · {sum(x['tokens'] for x in ts)} tokens · US$ {total:.4f}"
          f" · média por tarefa aceita: " + ("— (nenhuma aceita)" if not any(t["aceita"] for t in pt.values()) else
                                               "— (há medida sem US$)" if any(t["sem_usd"] for t in pt.values()) else
                                               f"US$ {total / sum(t['aceita'] for t in pt.values()):.4f}"))
    sem = [x for x in ts if x["sem_usd"]]
    if sem:
        print(f"  sem US$ (modelo sem preço ou só o total de tokens): {sum(x['sem_usd'] for x in sem)} evento(s), fora da soma"
              + (f"; entre US$ {sum(x['usd_min'] for x in sem):.4f} e US$ {sum(x['usd_max'] for x in sem):.4f}" if any(x["usd_max"] for x in sem) else ""))
    if any(x["estimado"] for x in ts):
        print(f"  US$ estimado em {sum(x['estimado'] for x in ts)} evento(s): cache cobrado como entrada, ou faixa de prompt longo que o total não distingue")
    grupos: dict[str, list] = {}
    for t in pt.values():
        c = t["classe"] or "(sem classe)"
        grupos.setdefault(f"{GRUPO_CLASSE.get(c, 'outras')} · {c}" if t["classe"] else c, []).append(t)
    _linhas_custo("grupo · classe", grupos, total)
    for g in ("feature", "fix"):
        gs = [t for t in pt.values() if GRUPO_CLASSE.get(t["classe"] or "") == g]
        if gs:
            ac, usd = sum(t["aceita"] for t in gs), sum(t["usd"] for t in gs)
            print(f"  {g}: {len(gs)} tarefa(s), US$ {usd:.4f}, por tarefa aceita "
                  + (f"US$ {usd / ac:.4f}" if ac and not any(t["sem_usd"] for t in gs) else "—"))
    nos: dict[str, list] = {}
    for t in pt.values():
        for n in t["nos"] or ["(sem nó)"]:
            nos.setdefault(n, []).append(t)
    _linhas_custo("nó do brain", nos, total)
    if any(len(t["nos"]) > 1 for t in pt.values()):
        print("  uma tarefa que toca vários nós conta inteira em cada um: a soma dos nós pode passar do total")
    final = {(x["task"], x["tentativa"]): x["resultado"] for x in ts}
    mods: dict[str, list] = {}
    for e in ler_custo(root, cfg):  # by event: one attempt may hold events of more than one model
        if e.get("tipo") != "resultado":
            mods.setdefault(f"{e.get('modelo') or '—'} · {e.get('esforco') or '—'}", []).append(e)
    print(f"\n{'modelo · esforço':34} {'eventos':>7} {'tarefas':>7} {'devolv':>6} {'juiz':>4} {'tokens':>10} {'US$':>9} {'retrab US$':>10}")
    for nome, xs in sorted(mods.items(), key=lambda x: -sum(y.get("usd") or 0 for y in x[1])):
        ids = sorted({y["task"] for y in xs})
        print(f"{nome[:34]:34} {len(xs):7d} {len(ids):7d} {sum(pt[i]['devolv'] for i in ids):6d} {sum(pt[i]['juiz'] for i in ids):4.0f} "
              f"{sum(y.get('tokens_total') or 0 for y in xs):10d} {sum(y.get('usd') or 0 for y in xs):9.4f} "
              f"{sum(y.get('usd') or 0 for y in xs if final.get((y['task'], int(y.get('tentativa') or 0))) in RETRABALHO):10.4f}")
    print("  devolv = devoluções da tarefa (as por cota não contam); juiz = rodadas de juiz (`juiz=N` no ledger de tarefas). "
          "Por modelo, as duas são das tarefas com evento naquele modelo: uma tarefa que rodou em dois conta nos dois")
    re_ = [x for x in ts if x["resultado"] in RETRABALHO]
    usd_re = sum(x["usd"] for x in re_)
    juiz = sum(_num(e["nota"], "juiz") for e in evs)
    print(f"\nretrabalho: US$ {usd_re:.4f} ({100 * usd_re / total if total else 0:.0f}% do total) em {len(re_)} tentativa(s)"
          + "".join(f", {r} {sum(x['resultado'] == r for x in re_)}" for r in sorted(RETRABALHO) if any(x["resultado"] == r for x in re_))
          + f"; devoluções: {sum(t['devolv'] for t in pt.values())}; rodadas de juiz: {sum(t['juiz'] for t in pt.values()):.0f}"
          + (f" (mais {juiz - sum(t['juiz'] for t in pt.values()):.0f} em tarefas sem evento de custo)" if juiz > sum(t["juiz"] for t in pt.values()) else ""))
    return 0


def _custo_registrar(root: Path, cfg: dict, tasks: dict, a) -> int:
    """Record tokens the harness cannot see: a subagent the coordinator started with the Agent tool."""
    tid = a.args[1].upper() if len(a.args) > 1 else ""
    t = tasks.get(tid)
    partes = {"tokens_in": a.tokens_in, "tokens_out": a.tokens_out, "tokens_cache_read": a.tokens_cache,
              "tokens_cache_write": a.tokens_cache_write}
    if not t or (a.tokens is None and (a.tokens_in is None or a.tokens_out is None)):
        print(f"{tid} não existe" if tid and not t else
              "uso: harness.py custo registrar T-NNNN --tokens N | --in N --out N [--cache N] [--modelo M --esforco E] [--braco X]\n"
              "  dê o total (--tokens) ou entrada e saída juntas (--in e --out); só uma das duas não é uma medida")
        return 1
    if (a.tokens_in is None) != (a.tokens_out is None):
        print("--in e --out vêm juntos; com só um deles, registre o total com --tokens e deixe os dois de fora")
        return 1
    modelo, esforco = a.modelo, a.esforco
    if not modelo:  # what the ledger says the task last ran on; nothing is guessed beyond that
        for e in reversed(read_events(root, cfg)):
            mm = re.search(r"\bmodelo=(\S+)", e["nota"])
            if e["task"] == tid and e["evento"] == "pegar" and mm:
                me = re.search(r"\besforco=(\S+)", e["nota"])
                modelo, esforco = mm.group(1), esforco or (me.group(1) if me else "")
                break
    # only the total: in and out stay unknown (null), no proportion is invented
    m = {**partes, "tokens_total": a.tokens if a.tokens is not None else None, "usd_executor": None}
    ev = custo_evento(root, cfg, t, {"executor": a.executor or "claude-code", "modelo": modelo, "esforco": esforco}, m,
                      a.resultado, None, fonte=a.fonte, tentativa=a.tentativa, braco=a.braco)
    usd = (f"US$ {ev['usd']:.6f}" + (" (estimado)" if ev["usd_estimado"] else "")) if ev["usd"] is not None else \
          ("US$ — (só o total: entre " + f"{ev['usd_min']:.6f} e {ev['usd_max']:.6f})" if "usd_max" in ev else "US$ — (modelo sem preço no models.json)")
    print(f"{tid}: custo registrado, tentativa {ev['tentativa']}, {ev['tokens_total']} tokens, "
          f"{ev['modelo'] or 'modelo ?'} · {ev['esforco'] or '—'}, {usd}, fonte {ev['fonte_medida']}")
    return 0


def _custo_ab(cfg: dict, pt: dict[str, dict]) -> int:
    """Compare the arms of an A/B (modules/custo.md). Tooling for the experiment, not a verdict by itself.

    tokens/aceita and US$/aceita divide everything the arm spent (every attempt of every task, returned and
    not yet accepted ones included) by its accepted tasks: spend that delivered nothing is not a saving.
    """
    piso = cfg.get("piso_ruido_tokens", 27000)
    bracos: dict[str, list] = {}
    for t in pt.values():
        if t["braco"]:
            bracos.setdefault(t["braco"], []).append(t)
    if not bracos:
        print("nenhuma tarefa com `braco` no ledger de custo (ponha `braco: brain | sem-brain` na ficha ou use --braco)")
        return 0
    avisos = []
    lin, ns = {}, {}
    print(f"{'braço':12} {'n':>3} {'aceitas':>7} {'1ª tent':>7} {'tent':>4} {'sem US$':>7} {'tokens/tarefa':>13} {'tokens/aceita':>13} {'US$/tarefa':>10} {'US$/aceita':>10}")
    for b, ts in sorted(bracos.items()):
        n, ac, pri = len(ts), sum(t["aceita"] for t in ts), sum(t["aceita_1a"] for t in ts)
        tok, usd, sem = sum(t["tokens"] for t in ts), sum(t["usd"] for t in ts), sum(t["sem_usd"] for t in ts)
        ruins = sum(x["resultado"] in RETRABALHO for t in ts for x in t["tents"])
        lin[b], ns[b] = (tok / ac if ac else None), n
        # a measurement without US$ would enter the sum as 0: the arm's US$ is then unknown, not smaller
        print(f"{b[:12]:12} {n:3d} {ac:7d} {f'{100 * pri / n:.0f}%':>7} {sum(len(t['tents']) for t in ts):4d} {sem:7d} {tok / n:13.0f} "
              f"{(f'{tok / ac:.0f}' if ac else '—'):>13} {('—' if sem else f'{usd / n:.4f}'):>10} {(f'{usd / ac:.4f}' if ac and not sem else '—'):>10}")
        if sem:
            avisos.append(f"braço {b}: {sem} medida(s) sem US$ (só o total de tokens, ou modelo sem preço): US$ do braço fica '—'; compare por tokens")
        if n < 5:
            avisos.append(f"braço {b}: n={n}, abaixo de 5: inconclusivo")
        if ruins:
            avisos.append(f"braço {b}: {ruins} tentativa(s) devolvida(s) ou com verificação falha; entrega devolvida não conta "
                          "como economia, e o gasto dela entra em tokens/aceita")
        if ac < n:
            avisos.append(f"braço {b}: {n - ac} tarefa(s) ainda sem aceite; o gasto delas já está em tokens/aceita, que divide por só {ac} aceita(s)")
        pares = {(x["modelo"], x["esforco"]) for t in ts for x in t["tents"]}
        if len(pares) > 1:
            avisos.append(f"braço {b}: mais de um modelo + esforço ({', '.join(f'{m or chr(63)} · {e or chr(63)}' for m, e in sorted(pares, key=str))})")
    print("tokens/aceita e US$/aceita = tudo o que o braço gastou (todas as tentativas de todas as tarefas) ÷ tarefas aceitas")
    if len({(x["modelo"], x["esforco"]) for ts in bracos.values() for t in ts for x in t["tents"]}) > 1:
        avisos.append("os braços não usam um único modelo + esforço: a diferença pode ser do modelo, não do brain")
    if len(lin) == 2 and all(v is not None for v in lin.values()):
        (b1, v1), (b2, v2) = sorted(lin.items(), key=lambda x: x[1])
        d = v2 - v1
        if min(ns.values()) < 5:
            print(f"\ninconclusivo (n<5): diferença observada de {d:.0f} tokens por tarefa aceita, sem amostra para concluir")
        elif d < piso:
            print(f"\ninconclusivo: diferença de {d:.0f} tokens por tarefa aceita, dentro do piso de ruído ({piso})")
        else:
            print(f"\n{b1} gasta {d:.0f} tokens a menos por tarefa aceita que {b2} ({100 * d / v2:.0f}%), acima do piso de ruído ({piso})")
    elif len(lin) != 2:
        avisos.append(f"{len(lin)} braço(s) no ledger: a comparação pede exatamente dois")
    else:
        avisos.append("um dos braços não tem tarefa aceita: sem tokens/aceita para comparar")
    for av in avisos:
        print(f"AVISO: {av}")
    return 0


# ------------------------------------------------------------------ main

def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["status", "plan", "hotspots", "run", "integrar", "aceitar", "devolver", "log", "brief",
                                    "verificar", "fechar", "quadro", "decisoes", "proxima", "retro", "checar", "modelos", "custo"])
    ap.add_argument("args", nargs="*", help="log: T-NNNN evento nota | brief/verificar/fechar/aceitar/devolver: T-NNNN | custo [registrar T-NNNN | ab]")
    ap.add_argument("--root", default=".")
    ap.add_argument("--max", type=int, default=0)
    ap.add_argument("--only", default="")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--sessao", default="")
    ap.add_argument("--custo", default="")
    ap.add_argument("--aceitar", action="store_true")
    ap.add_argument("--sem-prepare", action="store_true")
    ap.add_argument("--sem-verificacao", default=None, help="aceitar: motivo para aceitar uma entrega que nenhum comando verificou")
    ap.add_argument("--html", action="store_true")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--esperar-cota", action="store_true")
    # custo registrar
    ap.add_argument("--tokens", type=int, default=None, help="custo registrar: total de tokens (subagent_tokens)")
    ap.add_argument("--in", dest="tokens_in", type=int, default=None)
    ap.add_argument("--out", dest="tokens_out", type=int, default=None)
    ap.add_argument("--cache", dest="tokens_cache", type=int, default=None, help="tokens lidos do cache")
    ap.add_argument("--cache-write", dest="tokens_cache_write", type=int, default=None)
    ap.add_argument("--modelo", default="")
    ap.add_argument("--esforco", default="")
    ap.add_argument("--executor", default="")
    ap.add_argument("--braco", default="")
    ap.add_argument("--tentativa", type=int, default=0)
    ap.add_argument("--resultado", default="")
    ap.add_argument("--fonte", default="manual", choices=["manual", "estimado"])
    a = ap.parse_args()
    root = Path(a.root).resolve()
    cfg_p = root / ".harness" / "config.json"
    if not cfg_p.exists():  # a worktree whose config is not versioned uses the main checkout's
        cfg_p = main_root(root) / ".harness" / "config.json"
    if not cfg_p.exists():
        print("sem .harness/config.json (ver modules/setup.md)")
        return 1
    cfg = json.loads(cfg_p.read_text(encoding="utf-8"))
    familias_na_config(root, cfg)
    tasks = load_tasks(root, cfg)
    if a.cmd == "status":
        est = estados(tasks, read_events(root, cfg), cfg)
        for t in tasks.values():
            # the effective state (file + ledger) is shown when it says more than the file's status
            ef = est[t.id]["estado"]
            print(f"{t.id} [{t.status}]" + (f" estado={ef}" if ef != t.status else "") + f" deps={t.deps} files={t.files} tests={t.tests}")
    elif a.cmd == "plan":
        # file status + last ledger event, as `run` sees them; every executor's tasks are listed
        est = estados(tasks, read_events(root, cfg), cfg)
        r = ready(tasks, cfg, est, so_executor=False)
        print("prontas agora:", ", ".join(t.id for t in r) or "nenhuma")
        for t in r:
            c = conflicts(t, [o for o in r if o is not t])
            if c:
                print(f"  {t.id} conflita com {c}")
        for i, w in enumerate(waves(tasks, cfg, est), 1):
            print(f"onda {i}: " + ", ".join(t.id for t in w))
        esperam = [t.id for t in tasks.values() if est[t.id]["estado"] == INTEGRADA]
        if esperam:
            print("integradas, esperando aceite: " + ", ".join(esperam)
                  + ("" if INTEGRADA in liberam(cfg) else " (as dependentes só entram depois de `aceitar`)"))
    elif a.cmd == "hotspots":
        cnt: dict[str, list[str]] = {}
        est = estados(tasks, read_events(root, cfg), cfg)
        for t in tasks.values():
            if est[t.id]["estado"] != "aceita":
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
        tid = a.args[0].upper()
        return com_slot(root, cfg, tid, False, lambda c: cmd_integrar(root, c, tasks, tid))
    elif a.cmd in ("aceitar", "devolver"):
        if not a.args:
            print(f"uso: harness.py {a.cmd} T-NNNN " + ('["<nota>"]' if a.cmd == "aceitar" else '"<nota>"') + " [--sessao nome]")
            return 1
        resto = (root, cfg, tasks, a.args[0].upper(), " ".join(a.args[1:]), a.sessao)
        return cmd_aceitar(*resto, a.sem_verificacao) if a.cmd == "aceitar" else cmd_devolver(*resto)
    elif a.cmd == "custo":
        return cmd_custo(root, cfg, tasks, a)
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
            # an accept uses the task's own slot and refuses to run beside another process working on it
            return com_slot(root, cfg, tid, not a.aceitar or a.dry_run, lambda c: cmd_verificar(
                root, c, tasks, tid, a.aceitar, not a.sem_prepare and not a.dry_run, a.sessao, a.dry_run))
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
    elif a.cmd == "modelos":
        if a.args and a.args[0] != "verificar":
            print("uso: harness.py modelos [verificar]")
            return 1
        return cmd_modelos(root, cfg, bool(a.args))
    return 0


if __name__ == "__main__":
    sys.exit(main())
