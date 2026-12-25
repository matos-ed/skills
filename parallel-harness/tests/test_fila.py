"""Queue of heavy commands: the rules as pure functions, and the queue itself with real processes in a temporary folder."""
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ / "scripts"))
import fila  # noqa: E402

CFG = {"base": 3, "teto": 6, "folga_mb": 300, "memoria_mb": 400}
EU = {"tipo": "godot", "exclusivo": False}


def regs(n, r, comandos=5, s=100.0):
    """`comandos` commands seen with n and n+1 together, the second taking r times as long."""
    return [{"comando": f"c{n}-{i}", "tipo": "godot", "s": s * f, "juntos": j, "mb": 500}
            for i in range(comandos) for j, f in ((n, 1), (n + 1, r))]


def estouros(n, comandos=5, vezes=3):
    return [{"comando": f"c{n}-{i}", "tipo": "godot", "s": 180, "juntos": n + 1, "rc": 124, "estourou": True}
            for i in range(comandos) for _ in range(vezes)]


def rodando(n, **extra):
    return [{"tipo": "godot", "exclusivo": False, "inicio": 0, "id": str(i), **extra} for i in range(n)]


class Regras(unittest.TestCase):
    def test_limite_sem_dados_e_a_base(self):
        self.assertEqual(fila.limite([], CFG), 3)
        self.assertEqual(fila.limite(regs(3, 1.0, comandos=3), CFG), 3)  # poucos comandos em comum

    def test_limite_sobe_enquanto_rende(self):
        self.assertEqual(fila.limite(regs(3, 1.1), CFG), 4)
        self.assertEqual(fila.limite(regs(3, 1.1) + regs(4, 1.05), CFG), 5)
        self.assertEqual(fila.limite(regs(3, 1.33), CFG), 3)
        self.assertEqual(fila.limite(regs(3, 1.0) + regs(4, 1.0) + regs(5, 1.0) + regs(6, 1.0), CFG), 6)

    def test_limite_desce_quando_nao_rende(self):
        self.assertEqual(fila.limite(regs(2, 1.6), CFG), 2)
        self.assertEqual(fila.limite(regs(2, 1.6) + regs(1, 2.1), CFG), 1)

    def test_minimo_vale_mais_que_a_mediana_e_nao_passa_do_teto(self):
        cinco = {**CFG, "base": 5, "teto": 5}
        self.assertEqual(fila.limite(regs(4, 1.6), cinco), 4)  # a mediana derruba
        self.assertEqual(fila.limite(regs(4, 1.6), {**cinco, "minimo": 5}), 5)
        self.assertEqual(fila.limite([], {**CFG, "minimo": 9}), 6)
        sem_memoria = fila.decidir(EU, [], rodando(1), regs(4, 1.6), {**cinco, "minimo": 5}, 100)
        self.assertFalse(sem_memoria[0])

    def test_separar_curtos_e_longos(self):
        t = {"a": 200, "b": 5, "c": 900, "d": 180}
        self.assertEqual(fila.separar(["a", "b", "c", "novo", "d", "b"], t, 180), (["novo", "b", "d"], ["a", "c"]))
        self.assertEqual(fila.separar(["b", "novo"], t, 180, ["novo", "fora"]), (["b"], ["novo"]))

    def test_duracao_ignora_falha_e_estouro(self):
        ok, quebrou, estouro = {"s": 300, "rc": 0}, {"s": 5, "rc": 1}, {"s": 60, "rc": 124, "estourou": True}
        self.assertEqual(fila.duracao([ok, quebrou, quebrou, estouro]), 300)
        self.assertEqual(fila.duracao([quebrou, estouro]), 60)
        self.assertIsNone(fila.duracao([]))

    def test_mediana_ignora_um_comando_fora_da_curva(self):
        r = regs(3, 1.1) + [{"comando": "x", "tipo": "g", "s": s, "juntos": j} for j, s in ((3, 10), (4, 900))]
        self.assertAlmostEqual(fila.razao(r, 3), 1.1)

    def test_estouro_nao_e_tempo_medido(self):
        sempre = [{**r, "juntos": j} for r in estouros(3) for j in (3, 4)]
        self.assertIsNone(fila.razao(sempre, 3))
        self.assertEqual(fila.limite(sempre, CFG), 3)

    def test_passar_a_estourar_com_mais_um_derruba_a_vaga(self):
        self.assertEqual(fila.limite(regs(3, 1.0), CFG), 4)
        self.assertEqual(fila.limite(regs(3, 1.0) + estouros(3), CFG), 3)
        self.assertEqual(fila.limite(regs(2, 1.0) + estouros(2), CFG), 2)

    def test_so_compara_o_mesmo_resultado(self):
        r = [{**x, "rc": 0 if x["juntos"] == 3 else 1} for x in regs(3, 0.1)]  # with 4 it fails early: not "faster"
        self.assertIsNone(fila.razao(r, 3))

    def test_media_no_tempo(self):
        self.assertEqual(fila.media_no_tempo([(t, 3) for t in range(20)] + [(20, 1)], 100), 1)
        self.assertEqual(fila.media_no_tempo([(0, 1), (10, 3)], 100), 3)
        self.assertEqual(fila.media_no_tempo([(5, 2)], 5), 2)

    def test_ordem_e_exclusivo(self):
        d = lambda eu, frente, rod, livre=9999: fila.decidir(eu, frente, rod, regs(3, 1.4), CFG, livre)[0]
        self.assertIs(d(EU, [], rodando(2)), True)
        self.assertIs(d(EU, [{}], []), False)
        self.assertIs(d(EU, [], rodando(3)), False)
        self.assertIs(d(EU, [], rodando(1, exclusivo=True)), False)
        self.assertIs(d({**EU, "exclusivo": True}, [], rodando(1)), False)
        self.assertIs(d({**EU, "exclusivo": True}, [], []), True)

    def test_memoria(self):
        d = lambda rod, livre: fila.decidir(EU, [], rod, regs(3, 1.4), CFG, livre)[0]
        self.assertIs(d([], 10), True)                 # o primeiro sempre entra: a fila nunca para
        self.assertIs(d(rodando(1), 700), False)       # precisa de 500 (mediana) + 300 de folga
        self.assertIs(d(rodando(1), 900), True)
        self.assertIs(d(rodando(1, inicio=time.time()), 900), False)  # o vizinho ainda vai ocupar a parte dele
        self.assertIs(d(rodando(1), None), True)       # sistema sem essa medida

    def test_vaga_de_teste_so_com_folga_e_sem_resposta(self):
        self.assertEqual(fila.decidir(EU, [], rodando(3), [], CFG, 9999)[0], "talvez")
        self.assertIs(fila.decidir(EU, [], rodando(3), [], CFG, 1000)[0], False)
        self.assertIs(fila.decidir(EU, [], rodando(3), regs(3, 1.4), CFG, 9999)[0], False)
        self.assertIs(fila.decidir(EU, [], rodando(4), [], CFG, 9999)[0], False)

    def test_assinatura(self):
        a = lambda *c: fila.assinatura("godot", ["godot", *c])
        self.assertEqual(a("--path", "C:/w/casa1", "res://t.gd"), a("--path", "D:/x/luz", "res://t.gd"))
        self.assertNotEqual(a("res://a.gd"), a("res://b.gd"))
        self.assertNotEqual(a("C:/w/a.py"), a("C:/w/b.py"))
        self.assertNotEqual(a("res://f3_mapa.gd"), a("res://f4_mapa.gd"))
        self.assertNotEqual(a("verificar", "T-0001"), a("verificar", "T-0002"))
        self.assertEqual(fila.tipo_de([r"C:\g\Godot_v4.exe"]), "godot_v4")


class Vez(unittest.TestCase):
    def test_quem_chegou_depois_nao_passa_na_frente(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as pasta:
            a, b = fila.Fila(Path(pasta)), fila.Fila(Path(pasta))
            for f in (a, b):
                f.entrar({"tipo": "g", "exclusivo": False, "pasta": "p"})
            self.assertEqual(b.tentar(), (False, "1 na frente"))  # b asks first and still waits
            self.assertEqual(a.tentar(), (True, ""))
            a.sair()
            self.assertEqual(b.tentar(), (True, ""))
            b.sair()


class Real(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)
        self.config(base=2, teto=2)
        self.log = self.dir / "log"
        self.log.mkdir()
        self.env = {k: v for k, v in os.environ.items() if k != fila.DENTRO}
        self.env.update(FILA_PESADA_DIR=str(self.dir), PYTHONIOENCODING="utf-8")

    def config(self, **c):
        (self.dir / "config.json").write_text(json.dumps({"folga_mb": 0, "memoria_mb": 0, **c}), encoding="utf-8")

    def abrir(self, codigo, *op, args=()):
        p = subprocess.Popen([sys.executable, "-B", str(RAIZ / "scripts/fila.py"), *op, "--", sys.executable, "-c", codigo, *args],
                                env=self.env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding="utf-8")
        self.addCleanup(lambda: (p.poll() is None and p.kill(), p.wait(90), p.stdout.close(), p.stderr.close()))
        return p

    def marca(self, nome, s):
        """A command that writes when it began and ended."""
        return self.abrir("import sys,time,pathlib;a=time.time();time.sleep(float(sys.argv[2]));"
                          "pathlib.Path(sys.argv[1]).write_text(f'{a} {time.time()}')",
                          *(["--exclusivo"] if nome.startswith("x") else []), args=(str(self.log / nome), str(s)))

    def presa(self, nome, solta):
        """A command that holds its slot until the file `solta` exists: order by events, not by the clock."""
        return self.abrir("import sys,time,pathlib;a=time.time();s=pathlib.Path(sys.argv[2])\nwhile not s.exists(): time.sleep(.05)\n"
                          "pathlib.Path(sys.argv[1]).write_text(f'{a} {time.time()}')", args=(str(self.log / nome), str(self.dir / solta)))

    def parou(self, vivo):
        """True when the process that keeps rewriting `vivo` is gone."""
        fim = time.time() + 30
        while time.time() < fim:
            antes = vivo.read_text()
            time.sleep(2)
            if vivo.read_text() == antes:
                return True
        return False

    def fichas(self, n, limite=60):
        fim = time.time() + limite
        while len(list((self.dir / "fichas").glob("*.json"))) != n:
            self.assertLess(time.time(), fim, f"never saw {n} tickets")
            time.sleep(0.05)

    def esperar_arquivo(self, p, limite=60):
        fim = time.time() + limite
        while not (p.exists() and p.read_text()):
            self.assertLess(time.time(), fim, f"{p.name} never written")
            time.sleep(0.05)
        return p.read_text()

    def tempos(self):
        return {p.name: tuple(map(float, p.read_text().split())) for p in self.log.iterdir()}

    def test_saida_codigo_e_historico(self):
        p = self.abrir("import sys;print('oi ç');print('e',file=sys.stderr);sys.exit(7)")
        out, err = p.communicate(timeout=90)
        self.assertEqual((p.returncode, out.strip(), err.strip()), (7, "oi ç", "e"))
        r = json.loads((self.dir / "historico.jsonl").read_text(encoding="utf-8"))
        self.assertEqual(r["juntos"], 1)
        self.assertNotIn("sys.exit", json.dumps(r))
        self.fichas(0)

    def test_programa_que_nao_existe(self):
        p = subprocess.run([sys.executable, "-B", str(RAIZ / "scripts/fila.py"), "--", "nao-existe-xyz"], env=self.env, capture_output=True, timeout=90)
        self.assertEqual(p.returncode, 127)
        self.fichas(0)

    def test_enche_as_vagas_e_nunca_passa_do_limite(self):
        ps = [self.presa(f"n{i}", "solta") for i in range(4)]
        self.fichas(4)
        self.assertEqual(self.esperar_rodando(2), 2)
        time.sleep(3)
        self.assertEqual(self.esperar_rodando(2), 2)  # still two, with two more waiting
        (self.dir / "solta").touch()
        for p in ps:
            self.assertEqual(p.wait(120), 0, p.stderr.read())
        t = self.tempos()
        self.assertEqual(len(t), 4)
        for a, _ in t.values():
            self.assertLessEqual(sum(x <= a < y for x, y in t.values()), 2, t)

    def test_ordem_de_chegada(self):
        self.config(base=1, teto=1)
        ps = [self.presa("n0", "solta")]
        for i in range(1, 4):
            self.fichas(i)
            ps.append(self.marca(f"n{i}", 0.1))
        self.fichas(4)
        (self.dir / "solta").touch()
        for p in ps:
            self.assertEqual(p.wait(120), 0, p.stderr.read())
        t = self.tempos()
        self.assertEqual(sorted(t, key=t.get), ["n0", "n1", "n2", "n3"], t)

    def test_exclusivo_roda_sozinho_e_nao_e_ultrapassado(self):
        a = self.presa("a", "solta")
        self.fichas(1)
        x = self.marca("x", 1.5)
        self.fichas(2)
        b = self.marca("b", 0.2)
        self.fichas(3)
        (self.dir / "solta").touch()
        for p in (a, x, b):
            self.assertEqual(p.wait(120), 0, p.stderr.read())
        t = self.tempos()
        self.assertGreaterEqual(t["x"][0], t["a"][1])
        self.assertGreaterEqual(t["b"][0], t["x"][1])

    def test_fila_morta_solta_a_vaga_e_mata_o_comando(self):
        self.config(base=1, teto=1)
        vivo = self.log / "vivo"
        preso = self.abrir("import sys,time,pathlib\nwhile 1: pathlib.Path(sys.argv[1]).write_text(str(time.time()));time.sleep(.1)", args=(str(vivo),))
        self.esperar_arquivo(vivo)
        outro = self.marca("n", 0.1)
        self.fichas(2)
        preso.kill() if os.name == "nt" else preso.terminate()
        self.assertEqual(outro.wait(90), 0)
        self.assertTrue(self.parou(vivo), "the command outlived its queue")

    def dentro(self, *op):
        """`fila.py <op>` called by a command that already holds a slot."""
        return ("import subprocess,sys;sys.exit(subprocess.call([sys.executable,sys.argv[1],*sys.argv[2:],'--',sys.executable,'-c','print(42)']))",
                (str(RAIZ / "scripts/fila.py"), *op))

    def test_dentro_de_uma_vaga(self):
        self.config(base=1, teto=1)
        for fora, op, esperado in (([], [], (0, "42")), (["--exclusivo"], ["--exclusivo"], (0, "42")), ([], ["--exclusivo"], (2, ""))):
            codigo, args = self.dentro(*op)
            p = self.abrir(codigo, *fora, args=args)
            out, err = p.communicate(timeout=90)
            self.assertEqual((p.returncode, out.strip()), esperado, (fora, op, err))

    NETO = ("import subprocess,sys,time,pathlib\n"  # opens a grandchild through a process that leaves at once
            "bate='import sys,time,pathlib\\nwhile 1: pathlib.Path(sys.argv[1]).write_text(str(time.time()));time.sleep(.1)'\n"
            "subprocess.run([sys.executable,'-c','import subprocess,sys;subprocess.Popen([sys.executable,\"-c\",*sys.argv[1:]])',bate,sys.argv[1]])\n"
            "while not pathlib.Path(sys.argv[1]).exists(): time.sleep(.05)\n"
            "time.sleep(300)")

    def test_timeout_mata_tambem_o_neto_solto(self):
        for nome, dentro in (("direto", False), ("aninhado", True)):
            vivo = self.log / nome
            if dentro:
                p = self.abrir("import subprocess,sys;sys.exit(subprocess.call([sys.executable,sys.argv[1],'--timeout','15','--',sys.executable,'-c',*sys.argv[2:]]))",
                               args=(str(RAIZ / "scripts/fila.py"), self.NETO, str(vivo)))
            else:
                p = self.abrir(self.NETO, "--timeout", "15", args=(str(vivo),))
            self.assertEqual(p.wait(90), 124)
            self.assertTrue(vivo.exists(), "the grandchild never started: the test proves nothing")
            self.assertTrue(self.parou(vivo), f"{nome}: the grandchild outlived the timeout")

    def test_espera_na_fila_nao_conta_no_timeout(self):
        self.config(base=1, teto=1)
        a = self.presa("a", "solta")
        self.fichas(1)
        b = self.abrir("print('fim')", "--timeout", "20")
        self.fichas(2)
        time.sleep(22)
        self.assertIsNone(b.poll())
        (self.dir / "solta").touch()
        out, err = b.communicate(timeout=90)
        self.assertEqual((b.returncode, out.strip()), (0, "fim"), err)
        self.assertEqual(a.wait(90), 0)

    def test_desiste_sem_rodar(self):
        self.config(base=1, teto=1)
        self.presa("a", "solta")
        self.esperar_rodando(1)
        b = self.abrir("print('rodou')", "--max-espera", "0.02")
        out, err = b.communicate(timeout=90)
        (self.dir / "solta").touch()
        self.assertEqual((b.returncode, out), (75, ""), err)

    def lote(self, codigo, *op):
        return subprocess.run([sys.executable, "-B", str(RAIZ / "scripts/fila.py"), "lote", "--saida", str(self.dir / "logs"), *op, "--",
                               sys.executable, "-c", codigo, "{}", str(self.log)], env=self.env, capture_output=True, text=True, encoding="utf-8", timeout=150)

    ITEM = "import sys,pathlib;i=sys.argv[1];(pathlib.Path(sys.argv[2])/i).touch();print('disse',i);sys.exit(i.startswith('ruim'))"

    def test_lote_longos_so_na_entrega_e_nunca_calados(self):
        r = self.lote(self.ITEM, "--curtos", "--longos", "lento", "--itens", "lento", "a", "b")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual({p.name for p in self.log.iterdir()}, {"a", "b"})
        self.assertRegex(r.stdout, r"NAO RODOU lento .*entrega")
        self.assertIn("lote: 2 ok, 0 com falha, 1 sem rodar", r.stdout)
        self.assertIn("disse a", (self.dir / "logs" / "01-a.log").read_text(encoding="utf-8"))
        r = self.lote(self.ITEM, "--longos", "lento", "--itens", "lento", "a")
        self.assertIn("lote: 2 ok, 0 com falha, 0 sem rodar", r.stdout)
        self.assertEqual(len((self.dir / "historico.jsonl").read_text().splitlines()), 4)  # one ticket and one measure per item

    def test_lote_reconhece_o_longo_pelo_historico_mesmo_com_falhas_rapidas(self):
        cmd = [sys.executable, "-c", self.ITEM, "lento", str(self.log)]
        quem = {"comando": fila.assinatura(fila.tipo_de(cmd), cmd), "tipo": fila.tipo_de(cmd), "juntos": 1, "mb": 1, "fim": round(time.time())}
        (self.dir / "historico.jsonl").write_text("".join(json.dumps({**quem, "s": s, "rc": rc}) + "\n" for s, rc in ((300, 0), (5, 1), (5, 1))))
        r = self.lote(self.ITEM, "--curtos", "--itens", "lento")
        self.assertEqual(r.returncode, 75)  # nothing ran: not a pass
        self.assertRegex(r.stdout, r"NAO RODOU lento  ~300s")
        self.assertEqual(list(self.log.iterdir()), [])

    def test_lote_curto_com_falha_segura_os_longos(self):
        r = self.lote(self.ITEM, "--longos", "lento", "--itens", "ruim", "lento", "a")
        self.assertEqual(r.returncode, 1)
        self.assertEqual({p.name for p in self.log.iterdir()}, {"ruim", "a"})
        self.assertRegex(r.stdout, r"NAO RODOU lento .*curto falhou")
        r = self.lote(self.ITEM, "--tudo", "--falha", "disse a", "--longos", "lento", "--itens", "a", "lento")
        self.assertEqual(r.returncode, 1)  # exit code 0, but the output matches --falha
        self.assertTrue((self.log / "lento").exists())

    def test_lote_devolve_a_vaga_entre_um_item_e_outro(self):
        self.config(base=1, teto=1)
        ordem = "import sys,time,pathlib;i=sys.argv[1];a=time.time()\n" \
                "while i=='p1' and len(list(pathlib.Path(sys.argv[2]).parent.glob('fichas/*.json')))<2 and time.time()-a<60: time.sleep(.05)\n" \
                "(pathlib.Path(sys.argv[2])/i).write_text(f'{a} {time.time()}')"
        p = subprocess.Popen([sys.executable, "-B", str(RAIZ / "scripts/fila.py"), "lote", "--itens", "p1", "p2", "--",
                              sys.executable, "-c", ordem, "{}", str(self.log)], env=self.env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.addCleanup(lambda: (p.poll() is None and p.kill(), p.wait(90)))
        self.assertEqual(self.esperar_rodando(1), 1)
        outro = self.marca("outro", 0)
        self.assertEqual((outro.wait(90), p.wait(90)), (0, 0))
        t = self.tempos()
        self.assertLess(t["outro"][1], t["p2"][0], t)

    def test_historico_que_nao_grava_nao_muda_o_resultado(self):
        (self.dir / "historico.jsonl").mkdir()
        p = self.abrir("print('ok')")
        out, err = p.communicate(timeout=90)
        self.assertEqual((p.returncode, out.strip()), (0, "ok"), err)
        self.assertNotIn("Traceback", err)
        self.fichas(0)

    def esperar_rodando(self, n):
        fim = time.time() + 60
        while True:
            r = subprocess.run([sys.executable, "-B", str(RAIZ / "scripts/fila.py"), "estado", "--json"], env=self.env, capture_output=True, text=True, encoding="utf-8")
            agora = sum(f["rodando"] for f in json.loads(r.stdout)["fichas"])
            if agora >= n:
                return agora
            self.assertLess(time.time(), fim)


if __name__ == "__main__":
    unittest.main()
