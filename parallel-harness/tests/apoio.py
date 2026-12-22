"""Support for the harness suite: temporary repositories driven through the real CLI, and tests run in parallel.

Nothing here reads the user's machine: git gets its own config file, HARNESS_* and GIT_* are dropped, and the
executor is `executor_falso.py`. Checkouts use CRLF (core.autocrlf=true), as Git for Windows does.
"""
import json
import os
import re
import subprocess
import sys
import tempfile
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

AQUI = Path(__file__).resolve().parent
RAIZ = AQUI.parent
PY = f'"{sys.executable}" -B'

FICHA = """---
id: {id}
titulo: tarefa {id}
status: pronta
{fm}---
## Objetivo
x

- **Pode editar:** {editar}

## Critérios de aceite
{criterios}

## Bloqueios (executor)

## Relatório do executor

## Revisão (planejador)
- Resultado: aceita | devolvida
"""
NOVO = "- [ ] `tests/test_novo.py` passa"
ANTIGO = "- [ ] `tests/test_antigo.py` passa"
EDITAR = "`calc.py`, `tests/test_novo.py` (novo)"
SOMA = "def soma(a, b):\n    return a + b\n"
DOBRO = SOMA + "\n\ndef dobro(x):\n    return x * 2\n"


def teste(condicao: str, imp: str = "import calc", fim: str = "") -> str:
    """A test file of the temporary project: a plain script that prints OK or dies with a traceback."""
    return f"import sys\nsys.path.insert(0, '.')\n{imp}\nassert {condicao}\nprint('OK')\n{fim}"


TESTE_NOVO = teste("calc.dobro(calc.soma(1, 2)) == 6")
ENTREGA = {"calc.py": DOBRO, "tests/test_novo.py": TESTE_NOVO}


class Repo:
    """One temporary project: base commit, config, task files and what the fake executor does in each task."""

    def __init__(self, caso: unittest.TestCase, fichas=None, cfg=None, arquivos=None, autocrlf="true", skill=RAIZ):
        tmp = tempfile.TemporaryDirectory(prefix="harness-", ignore_cleanup_errors=True)
        caso.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()
        self.r, self.skill, self.nl = self.tmp / "repo", skill, "\r\n" if autocrlf == "true" else "\n"
        self.planos = self.tmp / "planos"
        self.planos.mkdir()
        (self.tmp / "gitconfig").write_text(
            f"[user]\n\tname = t\n\temail = a@b.c\n[init]\n\tdefaultBranch = main\n[core]\n\tautocrlf = {autocrlf}\n\tsafecrlf = false\n"
            "[gc]\n\tauto = 0\n[maintenance]\n\tauto = false\n", encoding="utf-8")
        self.env = {k: v for k, v in os.environ.items() if not k.startswith(("HARNESS_", "GIT_"))}
        self.env |= {"GIT_CONFIG_GLOBAL": str(self.tmp / "gitconfig"), "GIT_CONFIG_NOSYSTEM": "1", "PYTHONIOENCODING": "utf-8",
                     "PYTHONDONTWRITEBYTECODE": "1", "TMP_CASO": self.tmp.as_posix()}
        self.escreve("calc.py", SOMA)
        self.escreve("tests/test_antigo.py", teste("calc.soma(2, 3) == 5"))
        self.escreve(".gitignore", ".harness/runs/\n.harness/worktrees/\n.harness/*.jsonl\n__pycache__/\n")
        for nome, texto in (arquivos or {}).items():
            self.escreve(nome, texto)
        self.cfg = {"executor": f'{PY} "{(AQUI / "executor_falso.py").as_posix()}" "{self.planos.as_posix()}" {{id}} {{task_path}}',
                    "executor_name": "falso", "test_pattern": r"tests/([A-Za-z0-9_]+)\.py", "test_command": f"{PY} tests/{{test}}.py",
                    "test_pass_regex": r"(?m)^OK", "test_fail_regex": r"FAILED|Traceback", "harness_cmd": "H", **(cfg or {})}
        self.config()
        for tid, f in (fichas or {"T-0001": {}}).items():
            self.ficha(tid, **f)
        self.git("init", "-q")
        self.commit("base")

    def escreve(self, nome: str, texto: str) -> None:
        p = self.r / nome
        p.parent.mkdir(parents=True, exist_ok=True)
        with p.open("w", encoding="utf-8", newline=self.nl) as f:
            f.write(texto)

    def config(self, **mais) -> None:
        self.cfg.update(mais)
        self.escreve(".harness/config.json", json.dumps(self.cfg, ensure_ascii=False))

    def ficha(self, tid="T-0001", editar=EDITAR, criterios=NOVO, fm="", entrega=ENTREGA, **plano) -> None:
        self.escreve(f"docs/tarefas/{tid}-x.md", FICHA.format(id=tid, editar=editar, criterios=criterios, fm=fm))
        self.executor(tid, arquivos=entrega, **plano)

    def executor(self, tid="T-0001", **plano) -> None:
        (self.planos / f"{tid}.json").write_text(json.dumps(plano), encoding="utf-8")

    def le(self, nome: str) -> str:
        return (self.r / nome).read_text(encoding="utf-8")

    def texto_ficha(self, tid="T-0001") -> str:
        return self.le(f"docs/tarefas/{tid}-x.md")

    def git(self, *args, cwd=None, ok=True) -> str:
        r = subprocess.run(["git", *args], cwd=cwd or self.r, env=self.env, capture_output=True, text=True, encoding="utf-8", errors="replace")
        if ok and r.returncode:
            raise AssertionError(f"git {args}: {r.stderr}")
        return r.stdout.strip()

    def commit(self, msg: str) -> str:
        self.git("add", "-A")
        self.git("commit", "-q", "-m", msg)
        return self.git("rev-parse", "HEAD")

    def abre(self, *args, cwd=None, **env) -> subprocess.Popen:
        return subprocess.Popen([sys.executable, "-B", str(self.skill / "scripts" / "harness.py"), *args], cwd=cwd or self.r,
                                env={**self.env, **env}, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace")

    def h(self, *args, cwd=None, **env) -> tuple[int, str]:
        """The harness CLI: (exit code, output)."""
        p = self.abre(*args, cwd=cwd, **env)
        try:
            out = p.communicate(timeout=300)[0]  # generous: a loaded machine is slow, not broken
        except subprocess.TimeoutExpired:
            p.kill()
            raise
        return p.returncode, out

    def roda(self, arquivo: str) -> int:
        """Exit code of a test file of the project, in the main checkout."""
        return subprocess.run([sys.executable, "-B", arquivo], cwd=self.r, env=self.env, capture_output=True).returncode

    def eventos(self, tid="T-0001") -> list[dict]:
        p = self.r / ".harness" / "ledger-vivo.jsonl"
        evs = [json.loads(l) for l in p.read_text(encoding="utf-8").splitlines()] if p.exists() else []
        return [e for e in evs if e["task"] == tid]

    def notas(self, evento: str, tid="T-0001") -> list[str]:
        return [e["nota"] for e in self.eventos(tid) if e["evento"] == evento]

    def wt(self, tid="T-0001") -> Path:
        return self.r / ".harness" / "worktrees" / tid

    def sobras(self, nome: str) -> list[Path]:
        """The copies the harness kept of a file it reverted or dropped."""
        return sorted((self.r / ".harness" / "runs" / "sobras").glob(f"*/{nome}"))

    def espera(self, nome: str) -> None:
        """Wait for a file a process of this project writes in the case's folder."""
        fim = time.time() + 120
        while not (self.tmp / nome).exists():
            if time.time() > fim:
                raise AssertionError(f"{nome} não apareceu")
            time.sleep(0.05)

    def commits(self) -> int:
        return int(self.git("rev-list", "--count", "main"))

    def libera(self, tid="T-0001", nota="de novo") -> None:
        """What the planner does to have a stopped task dispatched again."""
        f = next((self.r / "docs" / "tarefas").glob(f"{tid}-*.md"))
        s = re.sub(r"(?m)^status: .*$", "status: pronta", f.read_text(encoding="utf-8"), count=1)
        self.escreve(f"docs/tarefas/{f.name}", s)
        self.h("log", tid, "devolvida", nota)

    def resgates(self, tid="T-0001") -> list[str]:
        return self.git("for-each-ref", "--format=%(refname:short)", f"refs/heads/resgate/{tid}-*").split()


class _Um(unittest.TestResult):
    """Keeps one test's outcome with the raw exc_info, to replay it in the real result."""

    def __init__(self):
        super().__init__()
        self.lances = []

    def addSuccess(self, t):
        self.lances.append(("addSuccess", (t,)))

    def addFailure(self, t, e):
        self.lances.append(("addFailure", (t, e)))

    def addError(self, t, e):
        self.lances.append(("addError", (t, e)))

    def addSkip(self, t, m):
        self.lances.append(("addSkip", (t, m)))

    def addDuration(self, t, s):
        self.lances.append(("addDuration", (t, s)))


class EmParalelo(unittest.TestSuite):
    """Runs its test cases in threads: each one spends its time waiting for processes in its own repository."""

    def run(self, result, debug=False):
        def um(caso):
            r = _Um()
            caso.run(r)
            return caso, r.lances

        with ThreadPoolExecutor(int(os.environ.get("HARNESS_TESTES", 0)) or min(16, (os.cpu_count() or 4))) as ex:
            for caso, lances in ex.map(um, list(self)):
                result.startTest(caso)
                for nome, args in lances:
                    if hasattr(result, nome):  # addDuration is 3.12+
                        getattr(result, nome)(*args)
                result.stopTest(caso)
        return result


def em_paralelo(loader, tests, pattern):
    """`load_tests` of a module whose cases are independent."""
    def casos(s):
        for x in s:
            yield from casos(x) if isinstance(x, unittest.TestSuite) else (x,)
    return EmParalelo(casos(tests))
