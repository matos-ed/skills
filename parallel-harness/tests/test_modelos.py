"""Model choice by family. Run: python -m unittest discover -s parallel-harness/tests"""
import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

RAIZ = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("harness", RAIZ / "scripts" / "harness.py")
h = importlib.util.module_from_spec(spec)
sys.modules["harness"] = h
spec.loader.exec_module(h)


def entrada(modelo, familia, index=50, executor="claude-code", esforco="high", preco_out=20):
    return {"modelo": modelo, "familia": familia, "executor": executor, "esforco": esforco, "index": index,
            "index_metodologia": "v1", "preco_in": 4, "preco_out": preco_out, "tokens_medios": 1000,
            "coletado_em": "2026-12-22", "status": "medido"}


class Base(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.cfg = {"models_path": "m.json", "routing_path": "r.json"}
        self.entradas = [entrada("claude-opus-5-6", "opus", 61), entrada("claude-opus-5-5", "opus", 48),
                         entrada("gpt-6.2-sol", "sol", 51, "codex")]

    def grava(self, modelo="opus", piso=None):
        (self.root / "m.json").write_text(json.dumps({"entradas": self.entradas}), encoding="utf-8")
        rota = {"piso_index": piso, "preferencia": "custo",
                "planos": [{"executor": "claude-code", "modelo": modelo, "esforco": "high"}]}
        (self.root / "r.json").write_text(json.dumps({"index_metodologia": "v1", "classes": {"revisao": rota}}), encoding="utf-8")

    def escolhe(self):
        return h.resolver(self.root, self.cfg, h.Task(id="-", path=self.root, classe="revisao"), [])


class Familia(Base):
    def test_familia_vira_a_versao_mais_nova(self):
        self.grava()
        self.assertEqual(self.escolhe()["modelo"], "claude-opus-5-6")

    def test_modelo_novo_na_tabela_basta(self):
        self.entradas.append(entrada("claude-opus-5-10", "opus", 70))
        self.grava()
        esc = self.escolhe()
        self.assertEqual((esc["modelo"], esc["index"]), ("claude-opus-5-10", 70))

    def test_id_exato_fixa_a_versao(self):
        self.grava("claude-opus-5-5")
        self.assertEqual(self.escolhe()["modelo"], "claude-opus-5-5")

    def test_config_aceita_familia_e_id_exato(self):
        self.grava()
        cfg = {**self.cfg, "modelo_padrao": "sol", "modelos": {"a": {"modelo": "opus"}, "b": {"modelo": "claude-opus-5-5"}, "c": {"classe": "x"}}}
        h.familias_na_config(self.root, cfg)
        self.assertEqual(cfg["modelo_padrao"], "gpt-6.2-sol")
        self.assertEqual([cfg["modelos"][k].get("modelo") for k in "abc"], ["claude-opus-5-6", "claude-opus-5-5", None])

    def test_tabela_do_projeto_ausente_ou_quebrada_usa_a_da_skill(self):
        (self.root / "ruim.json").write_text("{,", encoding="utf-8")
        for arq in ("nao-existe.json", "ruim.json"):
            cfg = {"models_path": arq, "modelo_padrao": "sol"}
            h.familias_na_config(self.root, cfg)
            self.assertRegex(cfg["modelo_padrao"], r"^gpt-[\d.]+-sol$")
            planos = h.dados_modelos(self.root, cfg)[1]["classes"]["implementacao"]["planos"]
            self.assertTrue(all(any(c.isdigit() for c in p["modelo"]) for p in planos), planos)
            self.assertFalse(h.familia_sem_versao(self.root, cfg, cfg["modelo_padrao"]))

    def test_sem_nenhuma_tabela_a_familia_e_recusada(self):
        with mock.patch.object(h, "DATA_DIR", self.root / "vazio"):
            self.assertTrue(h.familia_sem_versao(self.root, {}, "sol"))
            self.assertFalse(h.familia_sem_versao(self.root, {}, "gpt-6.2-sol"))
            self.assertFalse(h.familia_sem_versao(self.root, {}, ""))
            # the project's table is readable and does not have the name either: still nobody knows what 'haiku' is
            self.grava()
            self.assertTrue(h.familia_sem_versao(self.root, self.cfg, "haiku"))
            self.assertFalse(h.familia_sem_versao(self.root, self.cfg, "opus"))

    def test_modelo_proprio_sem_digitos_passa_com_a_tabela_da_skill(self):
        self.assertFalse(h.familia_sem_versao(self.root, {}, "llama-local"))

    def test_a_cli_resolve_a_config(self):
        self.grava()
        (self.root / ".harness").mkdir()
        (self.root / ".harness" / "config.json").write_text(json.dumps({**self.cfg, "tasks_dir": "t", "modelo_padrao": "sol"}), encoding="utf-8")
        subprocess.run(["git", "init", "-q", str(self.root)], check=True)
        visto = {}
        antes = os.getcwd()
        self.addCleanup(os.chdir, antes)
        os.chdir(self.root)
        with mock.patch.object(h, "cmd_modelos", lambda root, cfg, v: visto.update(cfg) or 0), mock.patch.object(sys, "argv", ["harness.py", "modelos"]):
            h.main()
        os.chdir(antes)
        self.assertEqual(visto["modelo_padrao"], "gpt-6.2-sol")

    def test_piso_ignora_versao_superada(self):
        self.entradas[1]["preco_out"] = 1  # the old version is cheaper and reaches the floor
        self.grava(piso=40)
        self.assertNotEqual(self.escolhe()["modelo"], "claude-opus-5-5")

    def test_data_no_id_nao_e_versao(self):
        self.assertEqual(h._versao("claude-haiku-5-5-20261001"), (5, 5))
        self.assertEqual(h._versao("gpt-6.2-sol-2026-12-01"), (6, 2))
        self.assertGreater(h._versao("gpt-6.10-sol"), h._versao("gpt-6.2-sol"))


class ForaDaTabela(Base):
    def test_acusa_so_o_que_e_mais_novo(self):
        p = self.root / "claude" / "projects" / "x"
        p.mkdir(parents=True)
        ids = ["claude-opus-5-7", "claude-opus-5-4", "claude-opus-5-6", "claude-opus-5-6-20261221", "claude-opus-5-6-2026-12-21", "claude-mythos-9"]
        linhas = [json.dumps({"message": {"model": m}}) for m in ids]
        linhas.append(json.dumps({"texto": '"model": "claude-opus-9-9"'}))  # quoted inside a text: not a run
        linhas.append(json.dumps({"toolUseResult": {"model": "claude-opus-9-9"}}))  # tool data: not a run either
        linhas.append(json.dumps({"payload": {"model": "gpt-6.3-sol"}}))  # Codex
        (p / "s.jsonl").write_text("\n".join(linhas), encoding="utf-8")
        env = {"CLAUDE_CONFIG_DIR": str(self.root / "claude"), "CODEX_HOME": str(self.root / "nada")}
        with mock.patch.dict(os.environ, env):
            avisos = h._fora_da_tabela({"entradas": self.entradas})
        self.assertEqual([a.split(":")[0] for a in avisos], ["claude-mythos-9", "claude-opus-5-7", "gpt-6.3-sol"])


class DadosDaSkill(unittest.TestCase):
    def test_todo_plano_resolve_para_uma_entrada(self):
        models, routing = h.dados_modelos(RAIZ, {})
        for classe, rota in routing["classes"].items():
            for p in rota["planos"]:
                self.assertTrue(h._entrada(models, p["modelo"], p["esforco"]), f"{classe}: {p}")


if __name__ == "__main__":
    unittest.main()
