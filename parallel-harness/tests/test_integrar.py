"""Tests after the rebase, the gate, exit codes, and work that is never lost. Run: python -m unittest discover -s parallel-harness/tests"""
import importlib.util
import os
import sys
import unittest

from apoio import DOBRO, ENTREGA, PY, RAIZ, TESTE_NOVO, Repo, em_paralelo, teste

spec = importlib.util.spec_from_file_location("harness", RAIZ / "scripts" / "harness.py")
h = sys.modules.get("harness") or importlib.util.module_from_spec(spec)
if "harness" not in sys.modules:
    sys.modules["harness"] = h
    spec.loader.exec_module(h)

# a gate that commits to the base branch while it runs, N times
ANDA = ("import os, pathlib, subprocess\nd = pathlib.Path(os.environ['TMP_CASO'])\nf = d / 'gates'\nn = len(f.read_text()) if f.exists() else 0\n"
        "f.write_text('x' * (n + 1))\nif n < {n}:\n    subprocess.run(['git', 'commit', '-q', '--allow-empty', '-m', 'andou'], cwd=d / 'repo', check=True)\n")


# the red check has its own tests: these skip it to be quick
SO_GATE = {"exigir_vermelho": False}


class Gate(unittest.TestCase):
    def test_lista_de_comandos_roda_no_commit_rebaseado(self):
        p = Repo(self, cfg={**SO_GATE, "gate_cmd": [f"{PY} tests/test_antigo.py", f"{PY} tests/test_novo.py", f"{PY} limpo.py"]},
                 arquivos={"limpo.py": "import subprocess\nassert not subprocess.run(['git', 'status', '--porcelain'], capture_output=True).stdout\n"
                                       "assert 'T-0001' in subprocess.run(['git', 'log', '-1', '--format=%s'], capture_output=True, text=True).stdout\n"})
        rc, out = p.h("run")
        self.assertEqual((rc, p.commits()), (0, 2), out)
        self.assertIn("gate ok", " ".join(p.notas("verificado")))

    def test_vermelho_nao_integra_guarda_tudo_e_diz_como_seguir(self):
        p = Repo(self, cfg={**SO_GATE, "gate_cmd": [f"{PY} -c \"print('defeito visto')\"", f"{PY} -c \"raise SystemExit(7)\""]})
        rc, out = p.h("run")
        self.assertEqual((rc, p.commits(), p.notas("integrada")), (3, 1, []), out)
        nota = p.notas("bloqueio")[-1]
        self.assertRegex(nota, r"gate_cmd falhou \(saída 7\)")
        log = next(p.r.glob(".harness/runs/*/T-0001.gate.log"))
        self.assertIn(log.name, nota)
        self.assertIn("defeito visto", log.read_text(encoding="utf-8"))
        self.assertIn("def dobro", (p.wt() / "calc.py").read_text(encoding="utf-8"))
        # the very commit the gate refused is kept, on a branch the note names
        (ramo,) = p.resgates()
        self.assertIn(ramo, nota)
        self.assertIn("def dobro", p.git("show", f"{ramo}:calc.py"))
        self.assertIn('H log T-0001 devolvida "', out)
        p.config(gate_cmd=f"{PY} tests/test_antigo.py")
        rc, out = p.h("integrar", "T-0001")
        self.assertEqual((rc, p.commits()), (0, 2), out)

    def test_linha_de_sucesso_nao_salva_o_gate(self):
        p = Repo(self, cfg={**SO_GATE, "gate_cmd": f"{PY} -c \"print('OK'); raise SystemExit(1)\"", "aceitar_queda_ao_sair": True})
        rc, out = p.h("run")
        self.assertEqual((rc, p.commits()), (3, 1), out)

    def test_tempo_esgotado(self):
        p = Repo(self, cfg={**SO_GATE, "gate_cmd": f"{PY} -c \"import time; time.sleep(60)\"", "gate_timeout": 1})
        rc, out = p.h("run")
        self.assertEqual((rc, p.commits()), (3, 1), out)
        self.assertIn("gate_cmd passou de 1 s", p.notas("bloqueio")[-1])

    def test_gate_que_altera_arquivo_versionado_nao_integra(self):
        p = Repo(self, cfg={**SO_GATE, "gate_cmd": f"{PY} -c \"open('calc.py', 'a').write('# formatado')\""})
        rc, out = p.h("run")
        self.assertEqual((rc, p.commits()), (3, 1), out)
        self.assertIn("alterou arquivos versionados: ['calc.py']", p.notas("bloqueio")[-1])
        self.assertNotIn("formatado", (p.wt() / "calc.py").read_text(encoding="utf-8"))  # back to the delivery

    def test_gate_que_commita_nao_integra(self):
        p = Repo(self, cfg={**SO_GATE, "gate_cmd": "git commit -q --allow-empty -m x"})
        rc, out = p.h("run")
        self.assertEqual((rc, p.commits()), (3, 1), out)
        rc, out = p.h("integrar", "T-0001")  # and the harness does not take that commit for a base
        self.assertEqual((rc, p.commits()), (1, 1), out)

    def test_base_que_anda_durante_o_gate_refaz_a_conferencia(self):
        p = Repo(self, cfg={**SO_GATE, "gate_cmd": f"{PY} anda.py"}, arquivos={"anda.py": ANDA.format(n=1)})
        rc, out = p.h("run")
        self.assertEqual((rc, p.commits()), (0, 3), out)
        self.assertEqual(len((p.tmp / "gates").read_text()), 2)
        self.assertTrue(any("depois do rebase" in n for n in p.notas("verificado")))  # the criteria too

    def test_base_que_nao_para_de_andar_para_com_motivo(self):
        p = Repo(self, cfg={**SO_GATE, "gate_cmd": f"{PY} anda.py"}, arquivos={"anda.py": ANDA.format(n=99)})
        rc, out = p.h("run")
        self.assertEqual((rc, p.notas("integrada")), (3, []), out)
        self.assertIn("main andou 3 vezes", p.notas("bloqueio")[-1])
        self.assertTrue(p.wt().exists())

    def test_ficha_editada_durante_o_gate_nao_e_perdida(self):
        edita = "import os, pathlib\nf = pathlib.Path(os.environ['TMP_CASO']) / 'repo/docs/tarefas/T-0001-x.md'\nf.write_text(f.read_text(encoding='utf-8') + 'nota do planejador', encoding='utf-8')\n"
        p = Repo(self, cfg={**SO_GATE, "gate_cmd": f"{PY} edita.py"}, arquivos={"edita.py": edita})
        rc, out = p.h("run")
        self.assertEqual((rc, p.commits()), (3, 1), out)
        self.assertIn("nota do planejador", p.texto_ficha())

    def test_checar_avisa_uma_vez_sem_gate(self):
        p = Repo(self, {"T-0001": {}, "T-0002": {}})
        rc, out = p.h("checar", "T-0001", "T-0002")
        self.assertEqual((rc, out.count("gate_cmd")), (0, 1), out)
        self.assertTrue(out.rstrip().endswith("checar: 0 problemas"), out)
        p.config(gate_cmd="x")
        self.assertNotIn("gate_cmd", p.h("checar", "T-0001")[1])


class NadaSePerde(unittest.TestCase):
    VERMELHA = {"calc.py": DOBRO.replace("x * 2", "x * 3"), "tests/test_novo.py": TESTE_NOVO}

    def test_criterio_vermelho_bloqueia_mesmo_com_o_dono_vencido(self):
        p = Repo(self, {"T-0001": {"entrega": self.VERMELHA}}, {"piloto": {"dono_ttl_horas": 0}})
        rc, out = p.h("run")
        self.assertEqual(rc, 3, out)
        self.assertIn("critérios falharam ['test_novo']", p.notas("bloqueio")[-1])
        self.assertIn('H log T-0001 devolvida "', out)
        rc, out = p.h("run")
        self.assertEqual((rc, len(p.notas("pegar"))), (0, 1), out)
        self.assertIn("x * 3", (p.wt() / "calc.py").read_text(encoding="utf-8"))
        self.assertIn('H log T-0001 devolvida "', p.h("proxima")[1])

    def test_devolvida_redespacha_e_guarda_o_trabalho_anterior(self):
        p = Repo(self, {"T-0001": {"entrega": self.VERMELHA}})
        p.h("run")
        (p.wt() / "novo com espaço.txt").write_text("rascunho", encoding="utf-8")
        p.git("add", "calc.py", cwd=p.wt())
        self.assertEqual(p.h("log", "T-0001", "devolvida", "corrija o fator")[0], 0)
        p.executor(arquivos=ENTREGA)
        rc, out = p.h("run")
        self.assertEqual((rc, p.commits()), (0, 2), out)
        (ramo,) = p.resgates()
        self.assertRegex(ramo, r"^resgate/T-0001-\d{8}-\d{6}")
        self.assertIn("x * 3", p.git("show", f"{ramo}:calc.py"))
        self.assertEqual(p.git("show", f"{ramo}:novo com espaço.txt"), "rascunho")
        self.assertIn(ramo, out)
        self.assertTrue(any(ramo in n for n in p.notas("nota")))

    def test_commits_do_executor_vao_para_o_resgate(self):
        p = Repo(self, {"T-0001": {"comandos": ["git add -A", "git commit -q -m meu", "git checkout -q --detach", "git commit -q --allow-empty -m solto"]}})
        p.h("run")
        p.h("log", "T-0001", "devolvida", "não commite")
        p.executor(arquivos=ENTREGA)
        rc, out = p.h("run")
        self.assertEqual((rc, p.commits()), (0, 2), out)
        assuntos = p.git("log", "--format=%s", p.resgates()[0]).split("\n")
        self.assertIn("meu", assuntos)
        self.assertIn("solto", assuntos)

    def test_branch_sem_worktree_com_commits(self):
        p = Repo(self)
        p.git("branch", "harness/T-0001", p.git("commit-tree", "HEAD^{tree}", "-p", "HEAD", "-m", "perdido"))
        rc, out = p.h("run")
        self.assertEqual(rc, 0, out)
        self.assertIn("perdido", p.git("log", "--format=%s", p.resgates()[0]))

    def test_cota_guarda_o_trabalho_parcial(self):
        p = Repo(self, {"T-0001": {"entrega": {"calc.py": "# metade\n"}, "status": "", "imprime": "You've hit your usage limit"}})
        rc, out = p.h("run")
        self.assertEqual(rc, 4, out)
        self.assertFalse(p.wt().exists())
        self.assertIn("# metade", p.git("show", f"{p.resgates()[0]}:calc.py"))

    def test_o_que_nao_da_para_guardar_nao_e_apagado(self):
        # a repository inside the worktree would enter the rescue commit as an empty link
        p = Repo(self, {"T-0001": {"comandos": ["git init -q dentro", "git -C dentro commit -q --allow-empty -m x"], "status": "bloqueada"}})
        p.h("run")
        (p.wt() / "dentro" / "obra.txt").write_text("única cópia", encoding="utf-8")
        ficha = p.texto_ficha().replace("status: bloqueada", "status: pronta")
        p.escreve("docs/tarefas/T-0001-x.md", ficha)
        p.h("log", "T-0001", "devolvida", "de novo")
        rc, out = p.h("run")
        self.assertEqual(rc, 3, out)
        self.assertEqual((p.wt() / "dentro" / "obra.txt").read_text(encoding="utf-8"), "única cópia")
        self.assertIn("não foi possível guardar", p.notas("bloqueio")[-1])

    def test_pasta_que_nao_e_worktree_nao_e_apagada(self):
        p = Repo(self)
        p.wt().mkdir(parents=True)
        (p.wt() / "obra.txt").write_text("x", encoding="utf-8")
        rc, out = p.h("run")
        self.assertEqual((rc, p.commits(), (p.wt() / "obra.txt").exists()), (3, 1, True), out)
        self.assertEqual(p.git("status", "--porcelain"), "")

    def test_ruido_declarado_nao_cria_resgate_na_integracao(self):
        p = Repo(self, {"T-0001": {"entrega": {**ENTREGA, "motor.uid": "x", "ação.uid": "y", "a.import": "novo"}}},
                 {"scope_ignore": ["*.uid", "*.import"]}, {"a.import": "velho"})
        rc, out = p.h("run")
        self.assertEqual((rc, p.commits(), p.resgates()), (0, 2, []), out)
        self.assertIn("motor.uid", out)
        (nota,) = [n for n in p.notas("nota") if "descartado" in n]
        for f in ("motor.uid", "ação.uid", "a.import"):
            self.assertIn(f, nota)
        self.assertEqual([f.read_text(encoding="utf-8") for f in p.sobras("a.import")], ["novo"])

    def test_nota_de_sobras_e_curta_e_a_lista_completa_fica_junto_das_copias(self):
        ruido = {f"pasta/com/nome/comprido/arquivo-{i:03}.import": "novo" for i in range(60)}
        p = Repo(self, {"T-0001": {"entrega": {**ENTREGA, **ruido, "velho.import": None}}}, {"scope_ignore": ["*.import"]}, {"velho.import": "v"})
        rc, out = p.h("run")
        self.assertEqual((rc, p.commits()), (0, 2), out)
        (nota,) = [n for n in p.notas("nota") if "descartado" in n]
        self.assertLess(len(nota), 700)
        self.assertIn("e mais 56", nota)
        (lista,) = (p.r / ".harness" / "runs" / "sobras").glob("T-0001-*.txt")
        linhas = lista.read_text(encoding="utf-8").splitlines()
        self.assertEqual(len(linhas), 61)
        self.assertIn("apagado\tvelho.import", linhas)
        self.assertIn("copiado\tpasta/com/nome/comprido/arquivo-059.import", linhas)

    def test_pasta_movida_a_mao_guarda_o_commit_e_nao_mexe_em_outro_worktree(self):
        p = Repo(self, {"T-0001": {"status": "bloqueada"}})
        p.h("run")
        p.git("checkout", "-q", "--detach", cwd=p.wt())
        p.git("add", "-A", cwd=p.wt())
        p.git("commit", "-q", "-m", "solto", cwd=p.wt())
        solto = p.git("rev-parse", "HEAD", cwd=p.wt())
        outro = p.tmp / "outro"
        p.git("worktree", "add", "-q", "--detach", str(outro))
        outro.rename(p.tmp / "disco-fora")
        p.wt().rename(p.tmp / "movida")
        p.executor(arquivos=ENTREGA)
        p.libera()
        rc, out = p.h("run")
        self.assertEqual(rc, 0, out)
        (r,) = p.resgates()
        p.git("merge-base", "--is-ancestor", solto, r)
        self.assertIn("/outro", p.git("worktree", "list"))

    def test_nome_com_acento_em_pode_editar(self):
        p = Repo(self, {"T-0001": {"editar": "`calc.py`, `ação nova.py` (novo), `tests/test_novo.py` (novo)", "entrega": {**ENTREGA, "ação nova.py": "X = 1\n"}}})
        rc, out = p.h("run")
        self.assertEqual((rc, p.commits()), (0, 2), out)
        self.assertEqual(p.le("ação nova.py"), "X = 1\n")

    GERADO = {"cfg": {"restore_generated": ["gerado.txt"]}, "arquivos": {"gerado.txt": "v1\n"}}
    COM_GERADO = "`calc.py`, `gerado.txt`, `tests/test_novo.py` (novo)"

    def test_gerado_que_o_executor_editou_vai_para_o_resgate(self):
        p = Repo(self, {"T-0001": {"editar": self.COM_GERADO, "entrega": {"gerado.txt": "trabalho\n"}, "status": "bloqueada"}}, **self.GERADO)
        p.h("run")
        p.libera()
        p.executor(arquivos=ENTREGA)
        rc, out = p.h("run")
        self.assertEqual((rc, p.commits()), (0, 2), out)
        self.assertEqual(p.git("show", f"{p.resgates()[0]}:gerado.txt"), "trabalho")

    def test_gerado_volta_ao_worktree_quando_a_integracao_para(self):
        p = Repo(self, {"T-0001": {"editar": self.COM_GERADO, "entrega": {**self.VERMELHA, "gerado.txt": "trabalho\n"}}}, **self.GERADO)
        rc, out = p.h("run")
        self.assertEqual(rc, 3, out)
        self.assertEqual((p.wt() / "gerado.txt").read_text(encoding="utf-8"), "trabalho\n")
        self.assertIn("gerado.txt", out)
        (p.wt() / "calc.py").write_text(DOBRO, encoding="utf-8")
        rc, out = p.h("integrar", "T-0001")
        self.assertEqual((rc, p.commits(), p.le("gerado.txt")), (0, 2, "v1\n"), out)
        self.assertTrue(any("descartado" in n and "gerado.txt" in n for n in p.notas("nota")), out)

    def test_sobra_ignorada_continua_no_worktree_quando_o_gate_falha(self):
        p = Repo(self, {"T-0001": {"entrega": {**ENTREGA, "dado.uid": "única cópia", "a.import": "novo", "b.import": None}}},
                 {**SO_GATE, "scope_ignore": ["*.uid", "*.import"], "gate_cmd": f"{PY} -c \"raise SystemExit(1)\""}, {"a.import": "velho", "b.import": "b"})
        rc, out = p.h("run")
        self.assertEqual((rc, p.commits()), (3, 1), out)
        self.assertIn("gate_cmd falhou", p.notas("bloqueio")[-1])
        self.assertTrue((p.wt() / "dado.uid").exists(), out)
        self.assertEqual((p.wt() / "dado.uid").read_text(encoding="utf-8"), "única cópia")
        self.assertEqual((p.wt() / "a.import").read_text(encoding="utf-8"), "novo")
        self.assertFalse((p.wt() / "b.import").exists())
        self.assertRegex(out, r"de volta ao worktree.*dado\.uid")
        p.config(gate_cmd="git --version")
        rc, out = p.h("integrar", "T-0001")
        self.assertEqual((rc, p.commits()), (0, 2), out)

    def test_criterio_que_depende_de_sobra_nao_integra(self):
        # without gate_cmd and with the base standing still nothing else would run the criteria on the commit alone
        usa = teste("calc.dobro(2) == 4", fim="open('dado.uid').close()\n")
        p = Repo(self, {"T-0001": {"entrega": {"calc.py": DOBRO, "tests/test_novo.py": usa, "dado.uid": "x"}}}, {"scope_ignore": ["*.uid"]})
        for args, esperado in ((("run",), 3), (("integrar", "T-0001"), 1)):
            rc, out = p.h(*args)
            self.assertEqual((rc, p.commits()), (esperado, 1), out)
            self.assertRegex(p.notas("bloqueio")[-1], r"passavam com .*dado\.uid")
            self.assertTrue((p.wt() / "dado.uid").exists())

    def test_gate_roda_no_worktree_limpo(self):
        limpo = "import subprocess\nassert not subprocess.run(['git', 'status', '--porcelain'], capture_output=True).stdout\n"
        p = Repo(self, {"T-0001": {"entrega": {**ENTREGA, "motor.uid": "x", "a.import": "novo"}}},
                 {**SO_GATE, "scope_ignore": ["*.uid", "*.import"], "gate_cmd": f"{PY} limpo.py"}, {"limpo.py": limpo, "a.import": "velho"})
        rc, out = p.h("run")
        self.assertEqual((rc, p.commits()), (0, 2), out)

    def test_o_que_aparece_depois_das_conferencias_vai_para_o_resgate(self):
        # a hook writes a file no config declares, right after the harness commits
        p = Repo(self, cfg=SO_GATE)
        gancho = p.r / ".git" / "hooks" / "post-commit"
        gancho.parent.mkdir(exist_ok=True)
        gancho.write_text("#!/bin/sh\necho achado > sobra.txt\n", encoding="utf-8", newline="\n")
        gancho.chmod(0o755)
        rc, out = p.h("run")
        self.assertEqual((rc, p.commits()), (0, 2), out)
        self.assertEqual(p.git("show", f"{p.resgates()[0]}:sobra.txt"), "achado")
        self.assertIn(p.resgates()[0], out)

    REPO_DENTRO = ["git init -q dentro", "git -C dentro commit -q --allow-empty -m x"]  # what a rescue cannot keep

    def test_worktree_movido_a_mao_redespacha(self):
        p = Repo(self, {"T-0001": {"comandos": self.REPO_DENTRO, "status": "bloqueada"}})
        p.h("run")
        p.libera()
        self.assertEqual(p.h("run")[0], 3)
        p.wt().rename(p.tmp / "guardado")  # what the message tells the user to do
        p.libera(nota="movido")
        p.executor(arquivos=ENTREGA)
        rc, out = p.h("run")
        self.assertEqual((rc, p.commits()), (0, 2), out)

    def test_cota_sem_como_guardar_bloqueia(self):
        p = Repo(self, {"T-0001": {"comandos": self.REPO_DENTRO, "status": "", "imprime": "You've hit your usage limit"}})
        rc, out = p.h("run")
        self.assertEqual((rc, p.notas("devolvida"), p.wt().exists()), (3, [], True), out)
        self.assertIn("não foi possível guardar", p.notas("bloqueio")[-1])
        self.assertIn('H log T-0001 devolvida "', out)
        self.assertIn("cota Codex até", p.h("proxima")[1])  # the quota is still known

    def test_harness_morto_no_gate(self):
        preso = ("import os, pathlib, time\nd = pathlib.Path(os.environ['TMP_CASO'])\n(d / 'no_gate').write_text('')\nfim = time.time() + 200\n"
                 "while not (d / 'solta').exists() and time.time() < fim: time.sleep(0.05)\n(d / 'saiu').write_text('')\n")
        p = Repo(self, {"T-0001": {"entrega": {**ENTREGA, "dado.uid": "única cópia"}}},
                 {**SO_GATE, "scope_ignore": ["*.uid"], "gate_cmd": f"{PY} preso.py"}, {"preso.py": preso})
        morto = p.abre("run")
        try:
            p.espera("no_gate")
        finally:
            morto.kill()
            morto.wait()
            morto.stdout.close()
        try:
            rc, out = p.h("integrar", "T-0001")  # its gate still runs: the slot's lock died with the harness alone
        finally:
            (p.tmp / "solta").write_text("")
            p.espera("saiu")
        self.assertEqual((rc, p.commits()), (1, 1), out)
        self.assertNotIn("outro processo", out)
        self.assertIn('H log T-0001 devolvida "', out)
        self.assertEqual([f.read_text(encoding="utf-8") for f in p.sobras("dado.uid")], ["única cópia"])
        p.libera()
        p.config(gate_cmd="git --version")
        rc, out = p.h("run")
        self.assertEqual((rc, p.commits()), (0, 2), out)
        self.assertIn("def dobro", p.git("show", f"{p.resgates()[0]}:calc.py"))


QUEDA = "import ctypes, os, signal\n" + ("os._exit(-1073741819)" if os.name == "nt" else "signal.signal(signal.SIGSEGV, signal.SIG_DFL)\nos.kill(os.getpid(), signal.SIGSEGV)") + "\n"


class CodigoDeSaida(unittest.TestCase):
    def verifica(self, criterios, corpo, cfg=None):
        self.p = getattr(self, "p", None) or Repo(self)
        self.p.cfg.pop("aceitar_queda_ao_sair", None)  # absent, as in every config written before the key existed
        self.p.config(**(cfg or {}))
        self.p.ficha(criterios=criterios)
        self.p.escreve("tests/test_x.py", corpo)
        return self.p.h("verificar", "T-0001", "--dry-run")

    T, E = "- [ ] `tests/test_x.py`", f"- [ ] `{PY} ./tests/test_x.py` → espera: `OK`"

    def test_saida_1_reprova_nos_dois_caminhos(self):
        for crit in (self.T, self.E):
            self.assertEqual(self.verifica(crit, "print('OK', flush=True)\nraise SystemExit(1)\n")[0], 1, crit)
            self.assertEqual(self.verifica(crit, "print('OK')\n")[0], 0, crit)

    def test_queda_ao_sair_so_com_a_chave_ligada(self):
        for crit in (self.T, self.E):
            corpo = "print('OK', flush=True)\n" + QUEDA
            self.assertEqual(self.verifica(crit, corpo)[0], 1, crit)
            self.assertEqual(self.verifica(crit, corpo, {"aceitar_queda_ao_sair": True})[0], 0, crit)

    def test_a_chave_nao_aceita_saida_1_nem_linha_de_falha_nem_queda_sem_sucesso(self):
        liga = {"aceitar_queda_ao_sair": True}
        for crit in (self.T, self.E):
            for corpo in ("print('OK', flush=True)\nraise SystemExit(1)\n", "print('OK\\nFAILED', flush=True)\n" + QUEDA, "print('oi', flush=True)\n" + QUEDA):
                self.assertEqual(self.verifica(crit, corpo, liga)[0], 1, (crit, corpo))

    def test_saida_esperada_escrita_na_ficha(self):
        crit, corpo = self.E + " (saída 3)", "print('OK', flush=True)\nraise SystemExit({})\n"
        self.assertEqual(self.verifica(crit, corpo.format(3))[0], 0)
        self.assertEqual(self.verifica(crit, corpo.format(0))[0], 1)
        self.assertEqual(self.verifica(crit, corpo.format(1))[0], 1)

    def test_tempo_esgotado_nunca_passa(self):
        lento = "print('OK', flush=True)\nimport time\ntime.sleep(60)\n"
        for crit in (self.T, self.E, self.E.replace("`OK`", "`TIMEOUT`")):
            self.assertEqual(self.verifica(crit, lento, {"test_timeout": 1, "test_pass_regex": "TIMEOUT|OK", "aceitar_queda_ao_sair": True})[0], 1, crit)

    def test_numero_da_espera_nao_casa_no_meio_de_outro(self):
        self.assertFalse(h.passou("21 passed", 0, {}, "1 passed"))
        self.assertTrue(h.passou("x: 1 passed", 0, {}, "1 passed"))
        self.assertFalse(h.passou("falhas: 10", 0, {}, "falhas: 1"))

    def test_queda_na_base_nao_vale_como_vermelho(self):
        p = Repo(self, {"T-0001": {"entrega": {"calc.py": DOBRO, "tests/test_novo.py":
                                               teste("True", fim="sys.stdout.flush()\nif not hasattr(calc, 'dobro'):\n    " + QUEDA.replace("\n", "\n    ").rstrip() + "\n")}}})
        rc, out = p.h("run")
        self.assertEqual((rc, p.commits()), (3, 1), out)
        self.assertIn("teste novo não falha antes da mudança", out)


load_tests = em_paralelo
if __name__ == "__main__":
    unittest.main()
