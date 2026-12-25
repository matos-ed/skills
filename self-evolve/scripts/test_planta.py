"""Testes de planta.py, com o goal_guard de verdade no caso de ponta a ponta."""
import contextlib
import copy
import io
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

AQUI = Path(__file__).resolve().parent
sys.path.insert(0, str(AQUI))
import planta as modulo  # noqa: E402

GUARD = Path(os.environ.get("GOAL_GUARD", Path.home() / ".claude/skills/goal-loop/scripts/goal_guard.py"))
PY = f'"{Path(sys.executable).as_posix()}"'


def tem(arquivo):
    return f'{PY} -c "import os,sys; sys.exit(not os.path.exists(\'{arquivo}\'))"'


def codigo():
    return {
        "nome": "CSV", "objetivo": "baixar pedidos",
        "enderecos": {"lista": ["csv.py", "filtro.py", "rota.py"]},
        "indices": {"contrato": {"C1": "Pedido"}},
        "partes": [
            {"id": "rota", "endereco": "rota.py", "o_que": "rota", "motivo": "botão", "depende_de": ["csv", "filtro"],
             "check": tem("rota.py")},
            {"id": "csv", "endereco": "csv.py", "o_que": "linha", "motivo": "vírgula", "usa": ["contrato:C1"],
             "check": tem("csv.py")},
            {"id": "filtro", "endereco": "filtro.py", "o_que": "datas", "motivo": "caixa", "check": tem("filtro.py"),
             "aprovacao": "usuario", "olhar": "as datas da tela"},
        ],
    }


def casa():
    return {
        "nome": "Casa", "objetivo": "andar sem travar",
        "enderecos": {"grade": "A1:B2", "vazios": {"B2": "passagem"}},
        "indices": {"textura": {"T01": "barro"}},
        "partes": [
            {"id": "cama", "endereco": "A1:B1", "camada": "movel", "o_que": "cama", "motivo": "acorda", "usa": ["textura:T01"],
             "check": tem("cama")},
            {"id": "bau", "endereco": "A2", "camada": "movel", "o_que": "baú", "motivo": "carta", "check": tem("bau")},
        ],
    }


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)

    def gravar(self, planta):
        (self.dir / "p.json").write_text(json.dumps(planta, ensure_ascii=False), encoding="utf-8")

    def rodar(self, script, *args):
        r = subprocess.run([sys.executable, str(script), *args], cwd=self.dir, capture_output=True,
                           text=True, encoding="utf-8")
        return r.returncode, r.stdout + r.stderr

    def p(self, cmd, *args, planta="p.json"):
        # No mesmo processo: abrir um Python por comando deixava a suíte lenta no Windows.
        saida, antes = io.StringIO(), os.getcwd()
        os.chdir(self.dir)
        try:
            with mock.patch.object(sys, "argv", ["planta.py", cmd, planta, *args]), \
                    contextlib.redirect_stdout(saida), self.assertRaises(SystemExit) as fim:
                modulo.main()
        finally:
            os.chdir(antes)
        return fim.exception.code, saida.getvalue()

    def g(self, *args):
        return self.rodar(GUARD, *args)

    def passes(self):
        dados = json.loads((self.dir / ".goal/features.json").read_text(encoding="utf-8"))
        return {i["id"]: i["passes"] for i in dados["items"]}

    def marcar(self, *ids):
        f = self.dir / ".goal/features.json"
        dados = json.loads(f.read_text(encoding="utf-8"))
        for i in dados["items"]:
            if i["id"] in ids:
                i["passes"] = True
        f.write_text(json.dumps(dados), encoding="utf-8")


class Conferir(Base):
    def acusa(self, planta, trecho):
        self.gravar(planta)
        codigo_saida, saida = self.p("conferir")
        self.assertEqual(codigo_saida, 1, saida)
        self.assertIn(trecho, saida)
        self.assertEqual(self.p("itens")[0], 1, "planta ruim não pode virar plano")

    def test_plantas_boas(self):
        for planta in (codigo(), casa()):
            self.gravar(planta)
            self.assertEqual(self.p("conferir")[0], 0, self.p("conferir")[1])

    def test_exemplos_da_documentacao(self):
        texto = (AQUI.parent / "references/planta.md").read_text(encoding="utf-8")
        blocos = re.findall(r"```json\n(.*?)```", texto, re.S)
        self.assertEqual(len(blocos), 2)
        for b in blocos:
            self.gravar(json.loads(b))
            self.assertEqual(self.p("conferir")[0], 0, self.p("conferir")[1])

    def test_campo_obrigatorio_ausente(self):
        for campo in ("id", "endereco", "o_que", "motivo"):
            planta = casa()
            del planta["partes"][1][campo]
            with self.subTest(campo):
                self.acusa(planta, f"sem '{campo}'")

    def test_parte_sem_checagem(self):
        planta = casa()
        del planta["partes"][0]["check"]
        self.acusa(planta, "cama: sem checagem")

    def test_so_usuario_precisa_dizer_o_que_olhar(self):
        planta = casa()
        del planta["partes"][0]["check"]
        planta["partes"][0]["aprovacao"] = "usuario"
        self.acusa(copy.deepcopy(planta), "não diz o que ele deve 'olhar'")
        planta["partes"][0]["olhar"] = "parece velha"
        self.gravar(planta)
        self.assertEqual(self.p("conferir")[0], 0)

    def test_checagem_que_sempre_passa(self):
        for vazia in ("true", "echo ok", "exit 0", "REM nada", "exit /b 0", "@echo ok", "true && true",
                      'python -c "pass"', "python --version"):
            planta = casa()
            planta["partes"][0]["check"] = vazia
            with self.subTest(vazia):
                self.acusa(planta, "sempre passa")

    def test_checagem_com_pipe_nao_e_vazia(self):
        for boa in ("echo {} | python valida.py", 'printf "a" | grep b'):
            planta = casa()
            planta["partes"][0]["check"] = boa
            self.gravar(planta)
            with self.subTest(boa):
                self.assertEqual(self.p("conferir")[0], 0)

    @unittest.skipUnless(os.name == "nt", "mensagem do cmd.exe")
    def test_comando_inexistente_no_windows(self):
        planta = casa()
        planta["partes"][0]["check"] = "comando-que-nao-existe-aqui"
        self.gravar(planta)
        self.assertIn("cama: A CHECAGEM TALVEZ NÃO EXISTA", self.p("conferir", "--linha-de-base")[1])

    def test_indice_endereco_e_dependencia_inexistentes(self):
        planta = casa()
        planta["partes"][0]["usa"] = ["textura:T99"]
        self.acusa(planta, "textura:T99")
        planta = casa()
        planta["partes"][1]["endereco"] = "C9"
        self.acusa(planta, "não existe na planta: C9")
        planta = casa()
        planta["partes"][1]["depende_de"] = ["porta"]
        self.acusa(planta, "depende de 'porta'")

    def test_lugar_esquecido(self):
        planta = casa()
        planta["enderecos"]["vazios"] = {}
        self.acusa(planta, "lugares sem parte nem motivo em 'vazios': B2")

    def test_duas_partes_no_mesmo_lugar(self):
        planta = casa()
        planta["partes"][1]["endereco"] = ["A2", "B1"]
        self.acusa(planta, "ocupa B1 na camada 'movel', que já é de cama")
        planta["partes"][1]["camada"] = "parede"
        self.gravar(planta)
        self.assertEqual(self.p("conferir")[0], 0)

    def test_id_repetido_e_ciclo(self):
        planta = casa()
        planta["partes"][1]["id"] = "cama"
        self.acusa(planta, "repetido")
        planta = casa()
        planta["partes"][0]["depende_de"] = ["bau"]
        planta["partes"][1]["depende_de"] = ["cama"]
        self.acusa(planta, "ciclo")

    def test_linha_de_base_mostra_checagem_que_ja_passa(self):
        self.gravar(casa())
        (self.dir / "bau").touch()
        saida = self.p("conferir", "--linha-de-base")[1]
        self.assertIn("bau: JÁ PASSA", saida)
        self.assertIn("cama: falha hoje", saida)

    def test_linha_de_base_desconfia_de_checagem_que_nao_existe(self):
        planta = casa()
        planta["partes"][0]["check"] = f"{PY} -m unittest tests.test_cama"
        self.gravar(planta)
        self.assertIn("cama: A CHECAGEM TALVEZ NÃO EXISTA", self.p("conferir", "--linha-de-base")[1])

    def test_campo_com_nome_errado(self):
        planta = casa()
        planta["partes"][0]["aprovacão"] = "usuario"
        self.acusa(planta, "campo desconhecido 'aprovacão'")
        planta = casa()
        planta["partes"][0]["olhar"] = "parece velha"
        self.acusa(copy.deepcopy(planta), "tem 'olhar' mas não tem 'aprovacao'")
        planta["partes"][0]["aprovacao"] = None
        self.acusa(planta, "tem 'olhar' mas não tem 'aprovacao'")

    def test_formato_errado_nao_derruba(self):
        for campo, valor in (("usa", 5), ("camada", ["x"]), ("depende_de", [["a"]]), ("check", 1), ("endereco", {})):
            planta = casa()
            planta["partes"][0][campo] = valor
            with self.subTest(campo):
                self.acusa(planta, f"'{campo}'")
        for codificacao, esperado in (("utf-16", 3), ("cp1252", 3), ("utf-8-sig", 0)):
            (self.dir / "p.json").write_text(json.dumps(casa(), ensure_ascii=False), encoding=codificacao)
            with self.subTest(codificacao):
                self.assertEqual(self.p("conferir")[0], esperado)

    def test_vazio_fora_da_grade_e_indice_sem_descricao(self):
        planta = casa()
        planta["enderecos"]["vazios"]["Z9"] = "nada"
        self.acusa(planta, "Z9 não existe")
        planta = casa()
        planta["enderecos"]["vazios"]["B2"] = 5
        self.acusa(planta, "B2 sem motivo")
        planta = casa()
        planta["indices"]["textura"]["T01"] = ""
        self.acusa(planta, "textura:T01 sem descrição")

    def test_mapa_desenha_a_grade(self):
        self.gravar(casa())
        saida = self.p("mapa")[1]
        self.assertIn("     A  B\n  1 01 01\n  2 02 --\n", saida)
        self.assertIn("01 cama: cama (textura:T01)", saida)
        self.gravar(codigo())
        self.assertIn("rota.py: rota", self.p("mapa")[1])


class Estado(Base):
    def setUp(self):
        super().setUp()
        self.gravar(codigo())
        self.p("itens")

    def test_ordem_respeita_dependencia(self):
        self.assertEqual(list(self.passes()), ["csv", "filtro", "rota"])
        self.assertIn("PRÓXIMA: csv", self.p("estado")[1])

    def test_reprovar_so_reabre_a_parte(self):
        self.marcar("csv", "filtro", "rota")
        self.assertEqual(self.p("reprovar", "--parte", "csv", "--quem", "juiz", "--motivo", "aspas")[0], 0)
        self.assertEqual(self.passes(), {"csv": False, "filtro": True, "rota": True})

    def test_aprovacao_so_depois_da_medida_e_cai_na_reprovacao(self):
        self.assertEqual(self.p("aprovar", "--parte", "filtro", "--frase", "ok")[0], 3)
        self.marcar("filtro")
        self.assertIn("ESPERANDO O USUÁRIO: filtro", self.p("estado")[1])
        self.assertEqual(self.p("aprovar", "--parte", "filtro", "--frase", " ")[0], 3)
        self.assertEqual(self.p("aprovar", "--parte", "filtro", "--frase", "ficou bom")[0], 0)
        self.assertEqual(self.p("aprovado", "--parte", "filtro")[0], 0)
        self.p("reprovar", "--parte", "filtro", "--quem", "usuario", "--motivo", "falta o dia 31")
        self.assertEqual(self.p("aprovado", "--parte", "filtro")[0], 1)
        self.assertIn("A CHECAGEM NÃO PEGOU", self.p("licoes")[1])

    def test_aprovacao_vence_quando_o_resultado_muda(self):
        for com_check in (True, False):
            with self.subTest(com_check=com_check):
                planta = codigo()
                planta["partes"][2]["resultado"] = ["modelos/*.glb"]
                if not com_check:
                    del planta["partes"][2]["check"]
                self.gravar(planta)
                self.p("itens", "--replanejar")
                if com_check:
                    self.marcar("filtro")
                (self.dir / "modelos").mkdir(exist_ok=True)
                for velho in (self.dir / "modelos").iterdir():
                    velho.unlink()
                self.assertEqual(self.p("aprovar", "--parte", "filtro", "--frase", "bom")[0], 3, "nada para ver ainda")
                (self.dir / "modelos/a.glb").write_bytes(b"1")
                self.assertEqual(self.p("aprovar", "--parte", "filtro", "--frase", "bom")[0], 0)
                self.marcar("csv", "rota")
                self.assertNotIn("esperando o usuário", self.p("pronto")[1])
                (self.dir / "modelos/a.glb").write_bytes(b"2")
                self.assertIn("esperando o usuário: filtro", self.p("pronto")[1])
                self.assertEqual(self.p("aprovado", "--parte", "filtro")[0], 1)
                saida = self.p("estado")[1]
                self.assertIn("aprovação vencida", saida)
                self.assertIn("ESPERANDO O USUÁRIO: filtro", saida)
                self.p("aprovar", "--parte", "filtro", "--frase", "bom de novo")
                (self.dir / "modelos/b.glb").write_bytes(b"3")  # arquivo novo também muda o que se vê
                self.assertEqual(self.p("aprovado", "--parte", "filtro")[0], 1)

    def test_resultado_com_colchetes_no_nome(self):
        planta = codigo()
        planta["partes"][2]["resultado"] = ["app/[id]/page.tsx"]
        self.gravar(planta)
        self.p("itens", "--replanejar")
        self.marcar("filtro")
        arquivo = self.dir / "app/[id]/page.tsx"
        arquivo.parent.mkdir(parents=True)
        arquivo.write_text("1")
        self.assertEqual(self.p("aprovar", "--parte", "filtro", "--frase", "bom")[0], 0)
        arquivo.write_text("2")
        self.assertEqual(self.p("aprovado", "--parte", "filtro")[0], 1)

    def test_aprovacao_antiga_diz_que_e_antiga(self):
        self.marcar("filtro")
        self.p("aprovar", "--parte", "filtro", "--frase", "bom")
        itens = self.dir / ".goal/features.json"
        dados = json.loads(itens.read_text(encoding="utf-8"))
        del dados["aprovacoes"]["filtro"]["resultado"]
        itens.write_text(json.dumps(dados), encoding="utf-8")
        codigo_saida, saida = self.p("aprovado", "--parte", "filtro")
        self.assertEqual(codigo_saida, 1)
        self.assertIn("é antiga", saida)

    def test_avisa_resultado_sem_aprovacao(self):
        planta = casa()
        planta["partes"][0]["resultado"] = ["a.glb"]
        planta["partes"][0].pop("aprovacao", None)
        planta["partes"][0].pop("olhar", None)
        self.gravar(planta)
        self.assertIn("só tem efeito", self.p("conferir")[1])

    def test_avisa_aprovacao_sem_resultado(self):
        self.assertIn("aviso: filtro: sem 'resultado'", self.p("conferir")[1])

    def test_parte_sem_aprovacao_do_usuario_nao_aceita_aprovar(self):
        self.marcar("csv")
        self.assertEqual(self.p("aprovar", "--parte", "csv", "--frase", "ok")[0], 3)

    def test_planta_editada_depois_e_acusada_e_replanejar_mantem_o_resto(self):
        self.marcar("csv", "filtro")
        planta = codigo()
        planta["partes"][1]["o_que"] = "linha com BOM"
        self.gravar(planta)
        self.assertEqual(self.p("estado")[0], 1)
        self.assertEqual(self.p("pronto")[0], 1)
        self.assertEqual(self.p("itens", "--replanejar")[0], 0)
        self.assertEqual(self.passes(), {"csv": False, "filtro": True, "rota": False})

    def test_nao_atropela_goal_de_outro_objetivo(self):
        alheio = '{"items": [{"id": "x", "description": "y", "passes": false}]}'
        (self.dir / ".goal/features.json").write_text(alheio, encoding="utf-8")
        for modo in ((), ("--replanejar",)):
            self.assertEqual(self.p("itens", *modo)[0], 3)
        self.assertEqual((self.dir / ".goal/features.json").read_text(encoding="utf-8"), alheio)

    def test_trocar_o_significado_do_codigo_reabre_so_quem_usa(self):
        self.marcar("csv", "filtro")
        planta = codigo()
        planta["indices"]["contrato"]["C1"] = "Pedido com imposto"
        self.gravar(planta)
        self.assertEqual(self.p("estado")[0], 1)
        self.p("itens", "--replanejar")
        self.assertEqual(self.passes(), {"csv": False, "filtro": True, "rota": False})

    def test_aprovacao_nao_passa_para_outra_planta(self):
        self.marcar("filtro")
        self.p("aprovar", "--parte", "filtro", "--frase", "gostei")
        (self.dir / "p.json").rename(self.dir / "outra.json")
        for args in (("estado",), ("itens",), ("itens", "--replanejar"), ("aprovado", "--parte", "filtro")):
            with self.subTest(args):
                self.assertEqual(self.p(args[0], *args[1:], planta="outra.json")[0], 3)
        self.assertEqual(self.p("itens", "--nova", planta="outra.json")[0], 0)
        self.assertFalse(any(self.passes().values()))
        self.assertEqual(self.p("aprovado", "--parte", "filtro", planta="outra.json")[0], 1)
        self.assertEqual(len(list((self.dir / ".goal-feitos").iterdir())), 1)

    def test_parte_so_do_usuario_mostra_e_libera_quem_depende(self):
        planta = codigo()
        del planta["partes"][2]["check"]
        self.gravar(planta)
        self.p("itens", "--replanejar")
        self.marcar("csv")
        saida = self.p("estado")[1]
        self.assertIn("ESPERANDO O USUÁRIO: filtro", saida)
        self.assertIn("BLOQUEADA: rota, espera filtro", saida)
        self.assertNotIn("Nada pendente", saida)
        self.p("aprovar", "--parte", "filtro", "--frase", "ok")
        self.assertIn("PRÓXIMA: rota", self.p("estado")[1])


@unittest.skipUnless(GUARD.exists(), "goal-loop não instalado")
class PontaAPonta(Base):
    def volta(self, parte):
        self.assertIn("NOT YET", self.g("verify")[1])
        return self.g("log", "--item", parte, "--note", "feito", "--passes")

    def test_obra_de_codigo_do_plano_ao_goal_verified(self):
        self.gravar(codigo())
        saida = self.p("itens")[1]
        done = json.loads(re.search(r'"done_check": (".*")', saida)[1])
        (self.dir / ".goal/goal.json").write_text(json.dumps({
            "objective": "csv", "done_check": done, "protected": ["p.json"], "max_turns": 9, "status": "active"}),
            encoding="utf-8")
        self.assertEqual(self.g("init")[0], 0)
        self.assertEqual(self.p("itens")[0], 3, "plano congelado não se regenera sem --replanejar")

        self.assertIn("stays false", self.volta("csv")[1])  # sem o arquivo, a checagem da parte barra
        for nome in ("csv", "filtro", "rota"):
            (self.dir / f"{nome}.py").touch()
            self.volta(nome)
        self.assertEqual(self.passes(), {"csv": True, "filtro": True, "rota": True})
        self.assertIn("esperando o usuário: filtro", self.g("verify")[1])

        self.p("aprovar", "--parte", "filtro", "--frase", "pode ser")
        self.p("reprovar", "--parte", "csv", "--quem", "juiz", "--motivo", "aspas")
        self.assertEqual(self.passes(), {"csv": False, "filtro": True, "rota": True})
        self.volta("csv")

        # uma parte que quebra depois de medida é acusada pelo endereço
        (self.dir / "rota.py").unlink()
        self.assertIn("rota @ rota.py: quebrou", self.g("verify")[1])
        (self.dir / "rota.py").touch()

        saida = self.g("verify")[1]
        self.assertIn("RESULT: GOAL VERIFIED", saida)
        self.assertNotIn("INTEGRITY", saida)
        self.assertEqual(self.p("itens", "--nova")[0], 3, "goal ativo não se guarda")
        self.assertEqual(self.g("close", "--status", "done", "--reason", "ok")[0], 0)

        # reprovação depois de fechado: avisa, e --nova segue com o estado das outras partes
        self.assertIn("já foi fechado", self.p("reprovar", "--parte", "csv", "--quem", "usuario", "--motivo", "x")[1])
        self.assertEqual(self.p("itens", "--nova")[0], 0)
        self.assertEqual(self.passes(), {"csv": False, "filtro": True, "rota": True})


if __name__ == "__main__":
    unittest.main()
