"""Slots: what keeps tasks that run at the same time apart. Run: python -m unittest discover -s parallel-harness/tests"""
import time
import unittest

from apoio import ENTREGA, NOVO, PY, Repo, em_paralelo, teste

# appends who ran and with which environment
ANOTA = ("import os, sys, pathlib\nwith (pathlib.Path(os.environ['TMP_CASO']) / 'env.txt').open('a') as f:\n"
         "    f.write(' '.join([sys.argv[1], pathlib.Path.cwd().name] + [os.environ.get(k, '-') for k in ('HARNESS_TASK', 'HARNESS_SLOT', 'HARNESS_PORT', 'DATABASE_URL')]) + '\\n')\n")
CFG = {"env": {"DATABASE_URL": "postgres://localhost/app_{slot}"}}


class Slots(unittest.TestCase):
    def espera(self, caminho):
        fim = time.time() + 60
        while not caminho.exists():
            self.assertLess(time.time(), fim, f"{caminho} não apareceu")
            time.sleep(0.05)

    def linhas(self, p) -> list[list[str]]:
        return [l.split() for l in (p.tmp / "env.txt").read_text().splitlines()]

    def test_as_variaveis_chegam_a_todos_os_comandos(self):
        corpo = teste("calc.dobro(calc.soma(1, 2)) == 6").replace("import calc\n", "import calc, subprocess\nsubprocess.run([sys.executable, '-B', 'anota.py', 'criterio'], check=True)\n")
        p = Repo(self, {"T-0001": {"entrega": {**ENTREGA, "tests/test_novo.py": corpo}, "comandos": [f"{PY} anota.py executor"]}},
                 {**CFG, "prepare": [f"{PY} anota.py prepare"], "gate_cmd": f"{PY} anota.py gate"}, {"anota.py": ANOTA})
        rc, out = p.h("run", DATABASE_URL="postgres://producao", HARNESS_SLOT="99")
        self.assertEqual(rc, 0, out)
        ls = self.linhas(p)
        self.assertEqual({tuple(l[2:]) for l in ls}, {("T-0001", "1", "21010", "postgres://localhost/app_1")}, ls)
        self.assertEqual({(l[0], l[1]) for l in ls}, {("prepare", "T-0001"), ("executor", "T-0001"), ("criterio", "T-0001"),
                                                      ("prepare", "T-0001-base"), ("criterio", "T-0001-base"), ("gate", "T-0001")})

    def test_dois_run_simultaneos_nao_dividem_slot_nem_tarefa(self):
        # T-0001 holds the first `run` until the second one has finished T-0002
        trava = ("import os, pathlib, time\nd = pathlib.Path(os.environ['TMP_CASO'])\n(d / 'rodando').write_text('')\n"
                 "fim = time.time() + 240\nwhile not (d / 'solta').exists() and time.time() < fim: time.sleep(0.05)\n")
        outra = {"editar": "`b.py` (novo), `tests/test_b.py` (novo)", "criterios": "- [ ] `tests/test_b.py`",
                 "entrega": {"b.py": "X = 1\n", "tests/test_b.py": teste("b.X == 1", "import b")}, "comandos": [f"{PY} anota.py executor"]}
        p = Repo(self, {"T-0001": {"comandos": [f"{PY} anota.py executor", f"{PY} trava.py"]}, "T-0002": outra},
                 {**CFG, "piloto": {"dono_ttl_horas": 0}}, {"anota.py": ANOTA, "trava.py": trava})
        um = p.abre("run", "--only", "T-0001")
        try:
            self.espera(p.tmp / "rodando")
            # the owner is already past dono_ttl_horas, so the ledger alone would hand T-0001 out again
            rc, out = p.h("run")
            self.assertEqual((rc, len(p.notas("pegar"))), (0, 1), out)
            self.assertIn("T-0001: não despachada", out)
            rc, out = p.h("integrar", "T-0001")
            self.assertEqual(rc, 1, out)
            self.assertIn("outro processo", out)
        finally:
            (p.tmp / "solta").write_text("")
            out = um.communicate(timeout=120)[0]
        self.assertEqual((um.returncode, p.commits()), (0, 3), out)
        self.assertEqual({l[2]: l[3] for l in self.linhas(p)}, {"T-0001": "1", "T-0002": "2"})

    def test_integrar_avulso_usa_o_slot_do_despacho(self):
        ab = {n: {"editar": f"`{n}.py` (novo), `tests/test_{n}.py` (novo)", "criterios": f"- [ ] `tests/test_{n}.py`", "comandos": [f"{PY} anota.py executor"],
                  "entrega": {f"{n}.py": "X = 1\n", f"tests/test_{n}.py": teste(f"{n}.X == 1", f"import {n}")}} for n in "ab"}
        p = Repo(self, {"T-0001": ab["a"], "T-0002": ab["b"]}, {**CFG, "gate_cmd": f"{PY} -c \"raise SystemExit(1)\""}, {"anota.py": ANOTA})
        p.h("run")
        p.config(gate_cmd=f"{PY} anota.py gate")
        self.assertEqual(p.h("integrar", "T-0002")[0], 0)
        self.assertEqual({(l[2], l[3]) for l in self.linhas(p)}, {("T-0001", "1"), ("T-0002", "2")})
        # T-0001's worktree is still there, so a new task does not get its slot
        p.ficha("T-0003", editar="`c.py` (novo)", criterios=f"- [ ] `{PY} anota.py avulso` → espera: `x`")
        p.h("verificar", "T-0003", "--dry-run")
        self.assertEqual(self.linhas(p)[-1][2:4], ["T-0003", "2"])

    def test_verificar_dentro_do_executor_usa_o_mesmo_slot(self):
        p = Repo(self, {"T-0001": {"criterios": NOVO + f"\n- [ ] `{PY} anota.py dentro` → espera: `x`"}}, CFG, {"anota.py": ANOTA + "print('x')\n"})
        p.executor(arquivos=ENTREGA, comandos=[f'{PY} "{p.skill / "scripts" / "harness.py"}" verificar T-0001 --dry-run'])
        rc, out = p.h("run")
        self.assertEqual(rc, 0, out)
        self.assertEqual({l[3] for l in self.linhas(p)}, {"1"})


load_tests = em_paralelo
if __name__ == "__main__":
    unittest.main()
