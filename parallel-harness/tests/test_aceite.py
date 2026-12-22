"""Warnings for whoever accepts, and the accept path of sessions. Run: python -m unittest discover -s parallel-harness/tests"""
import unittest

from apoio import DOBRO, ENTREGA, NOVO, PY, SOMA, Repo, em_paralelo, teste


class Avisos(unittest.TestCase):
    def test_teste_antigo_apagado_e_alterado_aparecem_no_aceite(self):
        p = Repo(self, {"T-0001": {"editar": "`calc.py`, `tests/`", "entrega": {**ENTREGA, "tests/test_antigo.py": None, "tests/test_outro.py": teste("1")}}},
                 arquivos={"tests/test_outro.py": teste("True")})
        rc, out = p.h("run")
        self.assertEqual(rc, 0, out)
        aceite = p.h("aceitar", "T-0001")[1]
        for texto in ("aviso: altera teste que já existia na base: ['tests/test_outro.py']", "aviso: apaga teste que já existia na base: ['tests/test_antigo.py']"):
            self.assertIn(texto, out)
            self.assertIn(texto, p.notas("nota"))
            self.assertIn(texto, aceite)

    def test_vermelho_de_assercao_nao_avisa(self):
        p = Repo(self, {"T-0001": {"entrega": {"calc.py": DOBRO, "tests/test_novo.py": teste("hasattr(calc, 'dobro')")}}})
        out = p.h("run")[1]
        self.assertIn("INTEGRADA", out)
        self.assertNotIn("aviso:", out + p.h("aceitar", "T-0001")[1])

    def test_vermelho_de_import_aparece_no_aceite(self):
        p = Repo(self, {"T-0001": {"editar": "`novo.py` (novo), `tests/test_novo.py` (novo)",
                                   "entrega": {"novo.py": "X = 1\n", "tests/test_novo.py": teste("novo.X == 1", "import novo")}}})
        p.h("run")
        self.assertIn("aviso: o vermelho do teste novo veio só de erro de import", p.h("aceitar", "T-0001")[1])


class AceiteDeSessao(unittest.TestCase):
    """Sessions that work in the main checkout: `verificar --aceitar` and `aceitar` of a delivered task."""

    def repo(self, criterios=NOVO, fm="", cfg=None, **mais) -> Repo:
        return Repo(self, {"T-0001": {"criterios": criterios, "fm": fm}}, cfg, **mais)

    def entrega(self, p, arquivos=ENTREGA):
        for nome, texto in arquivos.items():
            p.escreve(nome, texto)

    def aceita(self, p, *args, **kw):
        rc, out = p.h("verificar", "T-0001", "--aceitar", *args, **kw)
        return rc, "status: aceita" in p.texto_ficha() and bool(p.notas("aceita")), out

    def test_trabalho_nao_commitado_com_vermelho(self):
        p = self.repo()
        self.entrega(p)
        rc, aceita, out = self.aceita(p)
        self.assertEqual((rc, aceita), (0, True), out)
        self.assertTrue(any(n.startswith("vermelho ok") for n in p.notas("nota")))
        self.assertEqual(len(p.git("worktree", "list").splitlines()), 1)

    def test_teste_que_ja_passava_antes(self):
        p = self.repo()
        self.entrega(p, {"calc.py": DOBRO, "tests/test_novo.py": teste("calc.soma(1, 1) == 2")})
        rc, aceita, out = self.aceita(p)
        self.assertEqual((rc, aceita), (1, False), out)
        self.assertIn("teste novo não falha antes da mudança", out)
        self.assertEqual(p.h("verificar", "T-0001")[0], 0)  # without --aceitar nothing changed

    def test_commitado_desde_o_pegar(self):
        p = self.repo()
        p.h("log", "T-0001", "pegar", "começo", "--sessao", "s")
        self.entrega(p)
        p.commit("sessão commitou")
        p.h("log", "T-0001", "pegar", "retomo", "--sessao", "s")
        rc, aceita, out = self.aceita(p)
        self.assertEqual((rc, aceita), (0, True), out)

    def test_vermelho_nao_calculavel_vai_para_o_ledger(self):
        p = self.repo()
        self.entrega(p)
        p.commit("sessão commitou sem pegar")
        rc, aceita, out = self.aceita(p)
        self.assertEqual((rc, aceita), (1, False), out)
        self.assertTrue(any("vermelho não calculável" in n for n in p.notas("nota")), p.eventos())

    def test_em_branch_a_base_e_o_ponto_de_partida(self):
        p = self.repo()
        p.git("checkout", "-q", "-b", "sessao")
        self.entrega(p)
        p.commit("no branch")
        rc, aceita, out = self.aceita(p)
        self.assertEqual((rc, aceita), (0, True), out)

    def test_sem_criterio_executavel(self):
        p = self.repo("- [ ] ficou bonito")
        self.entrega(p, {"calc.py": SOMA + "# arte\n"})
        rc, aceita, out = self.aceita(p)
        self.assertEqual((rc, aceita), (1, False), out)
        self.assertIn("nenhum critério executável", out)

    def test_dispensa_com_motivo_aceita_arte(self):
        p = self.repo("- [ ] ficou bonito", "vermelho: n/a — é arte, o usuário olhou\n")
        self.entrega(p, {"calc.py": SOMA + "# arte\n"})
        rc, aceita, out = self.aceita(p)
        self.assertEqual((rc, aceita), (0, True), out)
        self.assertTrue(any("é arte, o usuário olhou" in n for n in p.notas("nota")))

    def test_dispensa_sem_motivo_nao_vale(self):
        p = self.repo("- [ ] ficou bonito", "vermelho: n/a\n")
        rc, aceita, out = self.aceita(p)
        self.assertEqual((rc, aceita), (1, False), out)

    def test_gate_vale_no_aceite(self):
        p = self.repo(cfg={"gate_cmd": f"{PY} tests/test_antigo.py"})
        self.entrega(p, {**ENTREGA, "calc.py": DOBRO.replace("a + b", "b * a + a"), "tests/test_novo.py": teste("calc.dobro(2) == 4")})
        rc, aceita, out = self.aceita(p)
        self.assertEqual((rc, aceita), (1, False), out)
        self.assertIn("gate_cmd falhou", out)
        self.entrega(p, {"calc.py": DOBRO})
        rc, aceita, out = self.aceita(p)
        self.assertEqual((rc, aceita), (0, True), out)

    def test_aceitar_entregue_sem_verificacao_pede_motivo(self):
        p = self.repo()
        self.entrega(p)
        p.h("log", "T-0001", "entregue", "pronto", "--sessao", "s")
        rc, out = p.h("aceitar", "T-0001", "confio")
        self.assertEqual((rc, p.notas("aceita")), (1, []), out)
        self.assertIn("--sem-verificacao", out)
        self.assertEqual(p.h("aceitar", "T-0001", "--sem-verificacao", " ")[0], 1)
        rc, out = p.h("aceitar", "T-0001", "--sem-verificacao", "só texto, revisado à mão")
        self.assertEqual(rc, 0, out)
        self.assertIn("sem verificação: só texto, revisado à mão", p.notas("aceita")[-1])

    def test_aceitar_entregue_verificada(self):
        p = self.repo()
        self.entrega(p)
        self.assertEqual(p.h("verificar", "T-0001")[0], 0)
        p.h("log", "T-0001", "entregue", "pronto", "--sessao", "s")
        rc, out = p.h("aceitar", "T-0001")
        self.assertEqual(rc, 0, out)
        self.assertIn("vermelho e gate não conferidos", p.notas("aceita")[-1])

    def test_log_aceita_sem_verificacao_fica_no_ledger(self):
        p = self.repo()
        self.assertEqual(p.h("log", "T-0001", "aceita", "olhei")[0], 0)
        self.assertTrue(any("sem verificação" in n for n in p.notas("nota")), p.eventos())
        p = self.repo()
        self.entrega(p)
        p.h("verificar", "T-0001")
        self.assertEqual(p.h("log", "T-0001", "aceita", "olhei")[0], 0)
        self.assertFalse(any("sem verificação" in n for n in p.notas("nota")), p.eventos())

    def test_verificar_guarda_o_gerado_que_reverte(self):
        p = self.repo(cfg={"restore_generated": ["gerado.txt"]}, arquivos={"gerado.txt": "v1\n"})
        self.entrega(p)
        for args in ((), ("--dry-run",)):
            p.escreve("gerado.txt", f"trabalho {args}\n")
            rc, out = p.h("verificar", "T-0001", *args)
            self.assertEqual((rc, p.le("gerado.txt")), (0, "v1\n"), out)
            self.assertIn("sobras", out)
            self.assertIn(f"trabalho {args}\n", [f.read_text(encoding="utf-8") for f in p.sobras("gerado.txt")])

    def test_zero_testes_nao_conta_como_verificada(self):
        p = self.repo("- [ ] ficou bonito")
        p.h("verificar", "T-0001")
        p.h("log", "T-0001", "entregue", "pronto", "--sessao", "s")
        self.assertEqual(p.h("aceitar", "T-0001")[0], 1)

    def test_verificacao_anterior_a_devolucao_nao_conta(self):
        p = self.repo()
        self.entrega(p)
        p.h("verificar", "T-0001")
        p.h("log", "T-0001", "devolvida", "refaça", "--sessao", "m")
        p.h("log", "T-0001", "entregue", "refeito", "--sessao", "s")
        self.assertEqual(p.h("aceitar", "T-0001")[0], 1)


load_tests = em_paralelo
if __name__ == "__main__":
    unittest.main()
