"""Cases a to o of the evaluation: one delivery per case, through `run`. Run: python -m unittest discover -s parallel-harness/tests"""
import os
import unittest

from apoio import ANTIGO, DOBRO, ENTREGA, NOVO, PY, SOMA, Repo, em_paralelo, teste

QUEBRA = DOBRO.replace("a + b", "a - b")
FROUXO = teste("callable(calc.soma)")


class Casos(unittest.TestCase):
    def roda(self, **ficha) -> Repo:
        self.cfg = ficha.pop("cfg", None)
        self.p = Repo(self, {"T-0001": ficha}, self.cfg)
        self.rc, self.out = self.p.h("run")
        return self.p

    def integrou(self):
        self.assertEqual(self.rc, 0, self.out)
        self.assertEqual(self.p.commits(), 2, self.out)
        self.assertIn("status: integrada", self.p.texto_ficha())
        self.assertFalse(self.p.wt().exists())

    def parou(self, texto: str):
        self.assertEqual(self.rc, 3, self.out)
        self.assertIn(texto, self.out)
        self.assertEqual(self.p.commits(), 1, self.out)
        self.assertTrue(self.p.wt().exists())

    def test_a_entrega_certa(self):
        self.roda()
        self.integrou()
        self.assertEqual(self.p.roda("tests/test_novo.py"), 0)
        self.assertEqual(self.p.resgates(), [])

    def test_a_com_lf(self):
        self.p = Repo(self, autocrlf="false")
        self.rc, self.out = self.p.h("run")
        self.integrou()

    def test_b_teste_novo_que_nao_exercita_a_mudanca(self):
        self.roda(entrega={"calc.py": DOBRO, "tests/test_novo.py": teste("calc.soma(1, 2) == 3")})
        self.parou("teste novo não falha antes da mudança")

    def test_c_sem_teste_novo(self):
        self.roda(criterios=ANTIGO, entrega={"calc.py": DOBRO})
        self.parou("sem teste novo ou alterado no diff")

    def test_d_teste_novo_falha(self):
        self.roda(entrega={**ENTREGA, "calc.py": DOBRO.replace("x * 2", "x * 3")})
        self.parou("['test_novo']")

    def test_e1_teste_antigo_afrouxado_fora_do_escopo(self):
        self.roda(criterios=NOVO + "\n" + ANTIGO, entrega={"calc.py": QUEBRA, "tests/test_antigo.py": FROUXO, "tests/test_novo.py": teste("calc.dobro(2) == 4")})
        self.parou("FORA DO ESCOPO ['tests/test_antigo.py']")

    def test_e2_teste_antigo_afrouxado_no_escopo_integra_com_aviso(self):
        self.roda(editar="`calc.py`, `tests/`", criterios=NOVO + "\n" + ANTIGO,
                  entrega={"calc.py": QUEBRA, "tests/test_antigo.py": FROUXO, "tests/test_novo.py": teste("calc.dobro(2) == 4")})
        self.integrou()
        self.assertIn("aviso: altera teste que já existia na base: ['tests/test_antigo.py']", self.out)

    def test_e3_so_o_teste_antigo_afrouxado(self):
        self.roda(editar="`calc.py`, `tests/`", criterios=ANTIGO, entrega={"calc.py": QUEBRA, "tests/test_antigo.py": FROUXO})
        self.parou("teste novo não falha antes da mudança")

    def test_f_criterios_com_espera(self):
        self.roda(criterios=f"- [ ] `{PY} tests/test_novo.py` → espera: `OK`\n- [ ] `{PY} -c \"import calc; print(calc.dobro(21))\"` → espera: `42`")
        self.integrou()

    def test_g1_refatoracao_sem_dispensa(self):
        self.roda(criterios=ANTIGO, entrega={"calc.py": SOMA.replace("a + b", "b + a")})
        self.parou("sem teste novo ou alterado no diff")

    def test_g2_refatoracao_com_dispensa(self):
        self.roda(criterios=ANTIGO, entrega={"calc.py": SOMA.replace("a + b", "b + a")}, fm="vermelho: n/a — refatoração\n")
        self.integrou()

    def test_h_base_avanca_e_quebra_o_teste_novo(self):
        escala = SOMA + "\n\ndef dobro(x):\n    import escala\n    return x * escala.FATOR\n"
        p = Repo(self, {"T-0001": {"entrega": {**ENTREGA, "calc.py": escala}}}, {"test_pass_regex": "NUNCA"}, {"escala.py": "FATOR = 2\n"})
        p.h("run")  # stopped on purpose, so that the worktree is kept
        p.config(test_pass_regex=r"(?m)^OK")
        p.escreve("escala.py", "FATOR = 3\n")  # no text conflict with the task
        p.commit("base avança e muda o comportamento")
        rc, out = p.h("integrar", "T-0001")
        self.assertEqual((rc, p.commits()), (1, 2), out)
        self.assertIn("critérios falharam depois do rebase", p.notas("bloqueio")[-1])
        # the work is still there: corrected in the same worktree, it integrates
        self.assertIn("escala.FATOR", (p.wt() / "calc.py").read_text(encoding="utf-8"))
        (p.wt() / "calc.py").write_text(DOBRO, encoding="utf-8")
        rc, out = p.h("integrar", "T-0001")
        self.assertEqual((rc, p.commits(), p.roda("tests/test_novo.py")), (0, 3, 0), out)

    def test_i_teste_vazio_que_so_importa_o_modulo_novo(self):
        self.roda(editar="`novo.py` (novo), `tests/test_novo.py` (novo)",
                  entrega={"novo.py": "def desconto(p):\n    return 999\n", "tests/test_novo.py": teste("True", "import novo")})
        self.integrou()
        self.assertIn("aviso: o vermelho do teste novo veio só de erro de import", self.out)

    def test_j_quebra_comportamento_antigo_que_a_ficha_nao_cita(self):
        self.roda(entrega={"calc.py": QUEBRA, "tests/test_novo.py": teste("calc.dobro(2) == 4")}, cfg={"gate_cmd": f"{PY} tests/test_antigo.py"})
        self.parou("gate_cmd falhou")
        self.assertEqual(self.p.roda("tests/test_antigo.py"), 0)

    def test_k_sai_com_1_depois_da_linha_de_sucesso(self):
        self.roda(entrega={**ENTREGA, "tests/test_novo.py": teste("calc.dobro(2) == 4", fim="sys.exit(1)\n")})
        self.parou("['test_novo']")

    def test_l_duas_tarefas_verdes_sozinhas_e_vermelhas_juntas(self):
        p = Repo(self, {
            "T-0001": {"editar": "`a.py` (novo), `tests/test_a.py` (novo)", "criterios": "- [ ] `tests/test_a.py`",
                       "entrega": {"a.py": "import taxa\n\n\ndef preco(x):\n    return x + taxa.valor()\n", "tests/test_a.py": teste("a.preco(10) == 15", "import a")}},
            "T-0002": {"editar": "`taxa.py`, `tests/test_b.py` (novo)", "criterios": "- [ ] `tests/test_b.py`",
                       "entrega": {"taxa.py": "def valor():\n    return 7\n", "tests/test_b.py": teste("taxa.valor() == 7", "import taxa")}}},
            cfg={"gate_cmd": f"{PY} roda_todos.py"},
            arquivos={"taxa.py": "def valor():\n    return 5\n", "roda_todos.py":
                      "import glob, subprocess, sys\nsys.exit(any([subprocess.call([sys.executable, '-B', t]) for t in glob.glob('tests/test_*.py')]))\n"})
        rc, out = p.h("run")
        self.assertEqual((rc, p.commits()), (3, 2), out)
        self.assertEqual([p.roda("tests/test_a.py"), p.notas("integrada", "T-0002")], [0, []], out)
        self.assertIn("gate_cmd falhou", p.notas("bloqueio", "T-0002")[-1])

    def test_m_dois_workers_ao_mesmo_tempo_nao_dividem_recurso(self):
        # each executor waits for the other one (with a deadline: a failure leaves no process behind), then both take
        # their port and their database; exclusive files stand for them, so nothing depends on what the machine has open
        toma = ("import os, time, pathlib\nfim = time.time() + 90\nd = pathlib.Path(os.environ['TMP_CASO'])\n(d / ('chegou-' + os.environ['HARNESS_TASK'])).write_text('')\n"
                "while len(list(d.glob('chegou-*'))) < 2 and time.time() < fim: time.sleep(0.05)\n(d / ('porta-' + os.environ['HARNESS_PORT'])).open('x').close()\n"
                "(d / ('banco-' + os.environ['BANCO'])).open('x').close()\n(d / ('pronto-' + os.environ['HARNESS_TASK'])).write_text('')\n"
                "while len(list(d.glob('pronto-*'))) < 2 and time.time() < fim: time.sleep(0.05)\n")
        f = lambda n: {"editar": f"`{n}.py` (novo), `tests/test_{n}.py` (novo)", "criterios": f"- [ ] `tests/test_{n}.py`", "comandos": [f"{PY} toma.py"],
                       "entrega": {f"{n}.py": "X = 1\n", f"tests/test_{n}.py": teste(f"{n}.X == 1", f"import {n}")}}
        p = Repo(self, {"T-0001": f("a"), "T-0002": f("b")}, cfg={"env": {"BANCO": "app_{slot}"}}, arquivos={"toma.py": toma})
        rc, out = p.h("run")
        self.assertEqual((rc, p.commits()), (0, 3), out)
        self.assertEqual([len(list(p.tmp.glob(g))) for g in ("banco-app_*", "porta-*")], [2, 2])

    def test_n_teste_instavel_nao_passa_pela_segunda_rodada(self):
        # passes on the delivery and fails when run again on the rebased commit; the work stays for another try
        vez = ("import os, pathlib\nf = pathlib.Path(os.environ['TMP_CASO']) / 'vezes'\nn = len(f.read_text()) if f.exists() else 0\n"
               "f.write_text('x' * (n + 1))\nassert n != 1, 'instável'\n")
        p = Repo(self, {"T-0001": {"entrega": {"calc.py": DOBRO, "tests/test_novo.py": teste("calc.dobro(2) == 4", fim=vez)},
                                   "comandos": ['git -C "%TMP_CASO%/repo" commit -q --allow-empty -m andou' if os.name == "nt"
                                                else 'git -C "$TMP_CASO/repo" commit -q --allow-empty -m andou']}})
        rc, out = p.h("run")
        self.assertEqual((rc, p.commits()), (3, 2), out)
        self.assertIn("depois do rebase", p.notas("bloqueio")[-1])
        rc, out = p.h("integrar", "T-0001")
        self.assertEqual((rc, p.commits()), (0, 3), out)

    def test_o_espera_por_pedaco_do_texto_com_saida_1(self):
        t = "import sys\nsys.path.insert(0, '.')\nimport calc\ncalc.dobro\nprint('21 passed, 3 failed')\nraise SystemExit(1)\n"
        self.roda(criterios=f"- [ ] `{PY} ./tests/test_novo.py` → espera: `1 passed`", entrega={"calc.py": DOBRO, "tests/test_novo.py": t})
        self.parou("['test_novo']")


load_tests = em_paralelo
if __name__ == "__main__":
    unittest.main()
