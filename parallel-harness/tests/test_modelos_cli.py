"""Models and families through the CLI. Run: python -m unittest discover -s parallel-harness/tests"""
import json
import shutil
import tempfile
import unittest
from pathlib import Path

from apoio import RAIZ, Repo, em_paralelo


class PelaCli(unittest.TestCase):
    PLANO = {"index_metodologia": "v1", "classes": {"revisao": {"planos": [{"executor": "claude-code", "modelo": "opus", "esforco": "high"}]}}}

    def sem_tabela(self) -> Path:
        """A copy of the skill whose models.json cannot be read."""
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        skill = Path(tmp.name) / "skill"
        for pasta in ("scripts", "data"):
            shutil.copytree(RAIZ / pasta, skill / pasta, ignore=shutil.ignore_patterns("__pycache__"))
        (skill / "data" / "models.json").write_text("{,", encoding="utf-8")
        return skill

    def test_run_recusa_familia_sem_tabela(self):
        skill = self.sem_tabela()
        for cfg, fm, rc_esperado in (({"modelo_padrao": "sol"}, "", 3), ({}, "classe: implementacao\n", 3), ({"modelo_padrao": "gpt-6.2-sol"}, "", 0)):
            p = Repo(self, {"T-0001": {"fm": fm}}, cfg, skill=skill)
            rc, out = p.h("run")
            self.assertEqual((rc, len(p.notas("pegar"))), (rc_esperado, 0 if rc_esperado else 1), out)
            self.assertEqual("é uma família" in out, bool(rc_esperado), out)

    def test_brief_acha_a_familia_na_tabela_da_skill(self):
        for tabela in ("nao-existe.json", "ruim.json"):
            p = Repo(self, {"T-0001": {"fm": "classe: revisao\n"}}, {"models_path": tabela, "routing_path": "r.json"},
                     {"ruim.json": "{,", "r.json": json.dumps(self.PLANO)})
            out = p.h("brief", "T-0001")[1]
            self.assertIn("passe `model: opus`", out)

    def test_modelos_sem_a_tabela_do_projeto_diz_o_que_o_run_faz(self):
        p = Repo(self, cfg={"models_path": "nao-existe.json", "routing_path": "r.json"}, arquivos={"r.json": json.dumps(self.PLANO)})
        rc, out = p.h("modelos")
        self.assertEqual(rc, 0, out)
        self.assertIn("as famílias usam a tabela da skill", out)
        self.assertNotIn("modelo_padrao", out)
        self.assertRegex(out, r"revisao .*plano 1 .*claude-opus-\d")
        self.assertEqual(p.h("modelos", "verificar")[0], 1)


load_tests = em_paralelo
if __name__ == "__main__":
    unittest.main()
