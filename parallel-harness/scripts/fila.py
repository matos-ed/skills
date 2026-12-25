#!/usr/bin/env python3
"""Fila de comandos pesados, uma só para a máquina inteira: todas as sessões, projetos e subagents.

    python fila.py -- godot --headless --path . --script res://tests/x.gd
    python fila.py --exclusivo -- python medir_fps.py     # espera a fila esvaziar e roda sozinho
    python fila.py lote --curtos --itens a b c -- godot --headless --script res://tests/{}.gd   # uma vaga por teste
    python fila.py estado                                 # quem roda, quem espera, qual o limite e por quê

A saída e o código de saída são os do comando; os avisos da fila vão para o stderr com o prefixo "fila:".

Quantos rodam juntos: começa em `base` (3) e muda pela mediana. Para o mesmo comando, compara o tempo com n e com
n+1 juntos; a vaga a mais só fica se render de verdade. `minimo`, escolhido por quem usa a máquina, vale mais que a
mediana. Ninguém além do primeiro entra sem memória livre.
"""
import argparse
import contextlib
import ctypes
import hashlib
import json
import math
import os
import re
import shutil
import signal
import statistics
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

NT = os.name == "nt"
PADRAO = {"base": 3, "teto": max(3, min(6, (os.cpu_count() or 4) // 2)), "folga_mb": 300, "memoria_mb": 400,
          "minimo": 1, "longo_s": 180}
MIN_COMANDOS = 4        # comandos diferentes, vistos com n e com n+1, para a mediana valer
GANHO = 1.05            # a vaga a mais precisa render pelo menos 5%
VALIDADE = 14 * 86400   # o histórico vence: a máquina e os projetos mudam
AQUECENDO = 15          # segundos até um comando ocupar a memória dele
DENTRO = "FILA_PESADA_DENTRO"


def avisar(texto: str) -> None:
    print(f"fila: {texto}", file=sys.stderr, flush=True)


# --- máquina -----------------------------------------------------------------------------------------------------

def memoria_livre_mb() -> float | None:
    if NT:
        class Estado(ctypes.Structure):
            _fields_ = [("tamanho", ctypes.c_ulong), ("carga", ctypes.c_ulong)] + [
                (n, ctypes.c_ulonglong) for n in ("total", "livre", "a", "b", "c", "d", "e")]
        e = Estado(tamanho=ctypes.sizeof(Estado))
        return e.livre / 2**20 if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(e)) else None
    with contextlib.suppress(OSError, AttributeError):
        return int(re.search(r"MemAvailable:\s+(\d+)", Path("/proc/meminfo").read_text()).group(1)) / 1024
    return None


def _tempos_cpu() -> tuple[float, float] | None:
    """(ocioso, total) acumulados desde que a máquina ligou."""
    if NT:
        o, k, u = ctypes.c_ulonglong(), ctypes.c_ulonglong(), ctypes.c_ulonglong()
        if ctypes.windll.kernel32.GetSystemTimes(ctypes.byref(o), ctypes.byref(k), ctypes.byref(u)):
            return o.value, k.value + u.value  # o tempo de kernel já inclui o ocioso
        return None
    with contextlib.suppress(OSError, ValueError):
        v = [int(x) for x in Path("/proc/stat").read_text().split("\n")[0].split()[1:9]]
        return v[3] + v[4], sum(v)
    return None


def cpu_ocupada(segundos: float = 0.7) -> float | None:
    a = _tempos_cpu()
    time.sleep(segundos)
    b = _tempos_cpu()
    return 100 * (1 - (b[0] - a[0]) / (b[1] - a[1])) if a and b and b[1] > a[1] else None


class Grupo:
    """No Windows, põe este processo e o que ele abrir num job: se a fila for morta, o comando morre junto."""

    def __init__(self):
        self.job = None
        if not NT:
            return
        k = self.k = ctypes.WinDLL("kernel32", use_last_error=True)
        k.CreateJobObjectW.restype = k.GetCurrentProcess.restype = ctypes.c_void_p
        k.AssignProcessToJobObject.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
        k.SetInformationJobObject.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_void_p, ctypes.c_ulong]
        k.QueryInformationJobObject.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_void_p, ctypes.c_ulong, ctypes.c_void_p]
        job = k.CreateJobObjectW(None, None)
        if job and self._morrer_junto(job, True) and k.AssignProcessToJobObject(job, k.GetCurrentProcess()):
            self.job = job
        else:
            avisar("não consegui ligar o comando à fila: se ela for morta, ele pode continuar rodando")

    class _Limites(ctypes.Structure):  # JOBOBJECT_EXTENDED_LIMIT_INFORMATION
        _fields_ = [("t1", ctypes.c_longlong), ("t2", ctypes.c_longlong), ("flags", ctypes.c_ulong),
                    ("min_ws", ctypes.c_size_t), ("max_ws", ctypes.c_size_t), ("ativos", ctypes.c_ulong),
                    ("afinidade", ctypes.c_size_t), ("prioridade", ctypes.c_ulong), ("agenda", ctypes.c_ulong),
                    ("io", ctypes.c_ulonglong * 6), ("mem_proc", ctypes.c_size_t), ("mem_job", ctypes.c_size_t),
                    ("pico_proc", ctypes.c_size_t), ("pico_job", ctypes.c_size_t)]

    def _morrer_junto(self, job, sim: bool) -> bool:
        i = self._Limites(flags=0x2000 if sim else 0)  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        return bool(self.k.SetInformationJobObject(job, 9, ctypes.byref(i), ctypes.sizeof(i)))

    def pico_mb(self) -> float | None:
        if self.job:
            i = self._Limites()
            if self.k.QueryInformationJobObject(self.job, 9, ctypes.byref(i), ctypes.sizeof(i), None):
                return i.pico_job / 2**20
        elif not NT:
            import resource
            r = resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss
            return r / (2**20 if sys.platform == "darwin" else 1024)
        return None

    def soltar(self) -> None:
        """Fim normal: o que o comando deixou rodando de propósito (um daemon) continua, como sem a fila."""
        if self.job:
            self._morrer_junto(self.job, False)


# --- estado em disco ---------------------------------------------------------------------------------------------

def _travar(f) -> bool:
    try:
        if NT:
            import msvcrt
            f.seek(0)
            msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return True
    except OSError:
        return False


class Fila:
    """Uma ficha por comando. O dono segura a trava de `<ficha>.vivo`; processo morto solta a trava, e a ficha sai."""

    def __init__(self, pasta: Path | None = None):
        self.pasta = Path(pasta or os.environ.get("FILA_PESADA_DIR") or Path.home() / ".parallel-harness" / "fila")
        self.fichas = self.pasta / "fichas"
        self.fichas.mkdir(parents=True, exist_ok=True)
        self.historico = self.pasta / "historico.jsonl"
        self.cfg = dict(PADRAO)
        with contextlib.suppress(OSError, ValueError):
            lido = json.loads((self.pasta / "config.json").read_text(encoding="utf-8"))
            self.cfg.update({k: v for k, v in lido.items() if k in PADRAO and isinstance(v, (int, float)) and v >= 0})
        self.cfg["base"] = max(1, int(self.cfg["base"]))
        self.cfg["teto"] = max(self.cfg["base"], int(self.cfg["teto"]))
        self.ficha = None
        self._vivo = None

    @contextlib.contextmanager
    def trava(self):
        with open(self.pasta / "trava", "a+b") as f:
            while not _travar(f):
                time.sleep(0.03)
            try:
                yield
            finally:
                if NT:
                    import msvcrt
                    f.seek(0)
                    msvcrt.locking(f.fileno(), msvcrt.LK_UNLCK, 1)

    def _viva(self, p: Path) -> bool:
        try:
            with open(p.with_suffix(".vivo"), "r+b") as f:
                return not _travar(f)
        except FileNotFoundError:
            return False
        except OSError:
            return True

    def ler(self) -> list[dict]:
        """Fichas vivas, em ordem de chegada. Chamar com a trava."""
        saida = []
        for p in sorted(self.fichas.glob("*.json")):
            if p != self.ficha and not self._viva(p):
                for x in (p, p.with_suffix(".vivo")):
                    with contextlib.suppress(OSError):
                        x.unlink()
                continue
            with contextlib.suppress(OSError, ValueError):
                saida.append({**json.loads(p.read_text(encoding="utf-8")), "id": p.stem})
        return saida

    def _gravar(self, dados: dict) -> None:
        self.dados = dados
        self.ficha.write_text(json.dumps(dados, ensure_ascii=False), encoding="utf-8")

    def entrar(self, dados: dict) -> None:
        with self.trava():
            ultimo = max((int(p.stem.split("-")[0]) for p in self.fichas.glob("*.json")), default=0)
            self.ficha = self.fichas / f"{max(ultimo + 1, time.time_ns()):020d}-{os.getpid()}.json"
            self._vivo = open(self.ficha.with_suffix(".vivo"), "w+b")
            _travar(self._vivo)
            self._gravar({**dados, "rodando": False, "desde": time.time()})

    def sair(self, registro: dict | None = None) -> None:
        if not self.ficha:
            return
        with self.trava():
            self._vivo.close()
            for x in (self.ficha, self.ficha.with_suffix(".vivo")):
                with contextlib.suppress(OSError):
                    x.unlink()
            try:
                if registro:
                    self._anotar(registro)
            except OSError as e:  # perder uma medida não pode mudar o resultado do comando
                avisar(f"não gravei a medida deste comando: {e.strerror or e}")
        self.ficha = None

    def _anotar(self, registro: dict) -> None:
        with open(self.historico, "a", encoding="utf-8") as f:
            f.write(json.dumps(registro, ensure_ascii=False) + "\n")
        if self.historico.stat().st_size > 600_000:
            linhas = self.historico.read_text(encoding="utf-8").splitlines()[-2000:]
            self.historico.write_text("\n".join(linhas) + "\n", encoding="utf-8")

    def registros(self) -> list[dict]:
        saida, corte = [], time.time() - VALIDADE
        with contextlib.suppress(OSError):
            for l in self.historico.read_text(encoding="utf-8").splitlines():
                with contextlib.suppress(ValueError, TypeError, AttributeError):
                    r = json.loads(l)
                    if r.get("fim", 0) >= corte:
                        saida.append(r)
        return saida

    # --- quem entra ----------------------------------------------------------------------------------------------

    def tentar(self) -> tuple[bool, str]:
        """Entra se for a vez. Devolve (entrou, motivo da espera)."""
        with self.trava():
            fichas = self.ler()
            rodando = [f for f in fichas if f["rodando"]]
            frente = [f for f in fichas if not f["rodando"] and f["id"] < self.ficha.stem]
            pode, motivo = decidir(self.dados, frente, rodando, self.registros(), self.cfg, memoria_livre_mb())
            if pode == "talvez":  # vaga de teste, acima do limite: só com a máquina folgada
                cpu = cpu_ocupada(0.4)
                pode = cpu is not None and cpu < 60
            if pode:
                self._gravar({**self.dados, "rodando": True, "inicio": time.time()})
            return bool(pode), motivo


def razao(registros: list[dict], n: int) -> float | None:
    """Mediana de quanto o mesmo comando demora com n+1 juntos em relação a n. None: poucos comandos nos dois níveis.

    Só compara execuções com o mesmo código de saída: teste que falha cedo acaba antes. Execução encerrada por tempo não
    é medida; mas o comando que terminava com n e passou a estourar com n+1 conta como infinitamente mais lento.
    """
    tempos: dict[str, dict[int, dict[int, list[float]]]] = {}
    estouros: dict[str, dict[int, int]] = {}
    for r in registros:
        if r.get("juntos") not in (n, n + 1) or r.get("s", 0) < 2:
            continue
        if r.get("estourou"):
            c = estouros.setdefault(r["comando"], {})
            c[r["juntos"]] = c.get(r["juntos"], 0) + 1
        else:
            tempos.setdefault(r["comando"], {}).setdefault(r.get("rc", 0), {}).setdefault(r["juntos"], []).append(r["s"])
    pares = []
    for comando, por_rc in tempos.items():
        terminou = {j: sum(len(t.get(j, ())) for t in por_rc.values()) for j in (n, n + 1)}
        estourou = {j: estouros.get(comando, {}).get(j, 0) for j in (n, n + 1)}
        if terminou[n] > estourou[n] and estourou[n + 1] > terminou[n + 1]:
            pares.append(math.inf)
        elif iguais := [statistics.median(t[n + 1]) / statistics.median(t[n]) for t in por_rc.values() if len(t) == 2]:
            pares.append(statistics.median(iguais))
    return statistics.median(pares) if len(pares) >= MIN_COMANDOS else None


def rende(n: int, r: float) -> bool:
    return (n + 1) / n / r >= GANHO


def limite(registros: list[dict], cfg: dict) -> int:
    n = cfg["base"]
    while n < cfg["teto"] and (r := razao(registros, n)) is not None and rende(n, r):
        n += 1
    if n == cfg["base"]:
        while n > 1 and (r := razao(registros, n - 1)) is not None and not rende(n - 1, r):
            n -= 1
    return max(n, min(int(cfg.get("minimo", 1)), cfg["teto"]))


def memoria_do_tipo(registros: list[dict], tipo: str, cfg: dict) -> float:
    v = [r["mb"] for r in registros if r.get("tipo") == tipo and r.get("mb")][-50:]
    return statistics.median(v) if v else cfg["memoria_mb"]


def decidir(eu: dict, frente: list, rodando: list, registros: list, cfg: dict, livre: float | None):
    """(True | False | "talvez", motivo). Ordem de chegada; o exclusivo segura quem vem atrás e nunca é ultrapassado."""
    if frente:
        return False, f"{len(frente)} na frente"
    if any(f.get("exclusivo") for f in rodando):
        return False, "um comando exclusivo está rodando"
    if not rodando:
        return True, ""
    if eu.get("exclusivo"):
        return False, f"exclusivo: esperando {len(rodando)} terminar"
    n = limite(registros, cfg)
    if len(rodando) > n:
        return False, f"{len(rodando)} rodando, limite {n}"
    preciso = memoria_do_tipo(registros, eu["tipo"], cfg)
    if livre is not None:
        agora = time.time()
        livre -= sum(memoria_do_tipo(registros, f["tipo"], cfg) for f in rodando if agora - f.get("inicio", 0) < AQUECENDO)
        if livre < preciso + cfg["folga_mb"]:
            return False, f"memória livre {max(0, livre):.0f} MB, preciso de {preciso + cfg['folga_mb']:.0f}"
    if len(rodando) < n:
        return True, ""
    folgada = livre is not None and livre >= 2 * preciso + cfg["folga_mb"]
    if n < cfg["teto"] and razao(registros, n) is None and folgada:
        return "talvez", f"{n} rodando, limite {n}"
    return False, f"{n} rodando, limite {n}"


# --- comando -----------------------------------------------------------------------------------------------------

def tipo_de(cmd: list[str]) -> str:
    nome = re.split(r"[\\/]", cmd[0])[-1].lower()
    return re.sub(r"\.(exe|cmd|bat)$", "", nome)


def assinatura(tipo: str, cmd: list[str]) -> str:
    """Igual para o mesmo comando em cópias diferentes do projeto. Vai como hash: o comando pode ter um segredo."""
    partes = [tipo]
    for a in cmd[1:]:
        if re.match(r"([A-Za-z]:)?[\\/]", a):
            nome = re.split(r"[\\/]", a.rstrip("\\/"))[-1]
            a = nome if "." in nome else "<pasta>"
        partes.append(a)  # com os números: T-0001 e T-0002 são comandos diferentes
    return hashlib.sha256("\0".join(partes).encode("utf-8", "replace")).hexdigest()[:16]


def matar(p: subprocess.Popen) -> None:
    if NT:  # só p.kill() deixaria vivo o que ele abriu
        subprocess.run(["taskkill", "/T", "/F", "/PID", str(p.pid)], capture_output=True)
    else:
        with contextlib.suppress(ProcessLookupError):
            os.killpg(p.pid, signal.SIGKILL)
    p.wait()


def executar(cmd: list[str], timeout: float = 0, ao_passar=lambda: None) -> tuple[int, bool]:
    """(código de saída, estourou o tempo)."""
    exe = shutil.which(cmd[0]) or cmd[0]
    try:
        p = subprocess.Popen([exe, *cmd[1:]], start_new_session=not NT)
    except OSError as e:
        avisar(f"não consegui abrir {cmd[0]}: {e.strerror or e}")
        return 127, False
    if not NT:
        def repassar(sinal, _):
            with contextlib.suppress(ProcessLookupError):
                os.killpg(p.pid, sinal)
        for s in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
            signal.signal(s, repassar)
    inicio = time.monotonic()
    while True:
        try:
            rc = p.wait(timeout=1)
            break
        except subprocess.TimeoutExpired:
            if timeout and time.monotonic() - inicio > timeout:
                matar(p)
                avisar(f"o comando passou de {timeout:g}s e foi encerrado")
                return 124, True
            ao_passar()
        except KeyboardInterrupt:  # o comando recebeu o mesmo Ctrl-C: quem decide como sair é ele
            pass
    if NT and rc > 0x7FFFFFFF:
        rc -= 1 << 32  # sys.exit só leva inteiro com sinal; os 32 bits que saem são os mesmos
    return (rc if NT or rc >= 0 else 128 - rc), False


def media_no_tempo(amostras: list[tuple[float, int]], fim: float) -> int:
    """Quantos rodavam juntos, em média, cada amostra valendo o tempo até a próxima."""
    ate = [t for t, _ in amostras[1:]] + [fim]
    total = sum(max(0, b - t) * n for (t, n), b in zip(amostras, ate))
    return max(1, round(total / (fim - amostras[0][0]))) if fim > amostras[0][0] else amostras[0][1]


def rodar(a, cmd: list[str]) -> int:
    fora = os.environ.get(DENTRO)
    if fora and a.exclusivo and fora != "exclusivo":
        avisar("este comando pede --exclusivo, mas já roda dentro de uma vaga comum, com vizinhos; não rodei."
               " Ponha o --exclusivo no fila.py de fora")
        return 2
    grupo = Grupo()
    if fora:  # já estou dentro de uma vaga: pedir outra travaria a fila nela mesma
        rc, estourou = executar(cmd, a.timeout)
        if not estourou:
            grupo.soltar()
        return rc
    os.environ[DENTRO] = "exclusivo" if a.exclusivo else "comum"
    fila, tipo, estourou = Fila(), (a.tipo or tipo_de(cmd)).lower(), False
    fila.entrar({"tipo": tipo, "exclusivo": a.exclusivo, "pasta": Path.cwd().name})
    registro = None
    try:
        chegada, dito = time.time(), 0.0
        while True:
            entrou, motivo = fila.tentar()
            esperei = time.time() - chegada
            if entrou:
                break
            if a.max_espera and esperei > a.max_espera * 60:
                avisar(f"desisti depois de {a.max_espera:g} min ({motivo}); o comando não rodou")
                return 75
            if not dito or time.time() - dito > 60:
                avisar(f"esperando há {esperei:.0f}s ({motivo})")
                dito = time.time()
            time.sleep(0.5 if esperei < 30 else 1.5)
        if dito:
            avisar(f"começou depois de {esperei:.0f}s")
        if a.exclusivo and (cpu := cpu_ocupada()) is not None and cpu > 30:
            avisar(f"atenção: {cpu:.0f}% do processador ocupado por programas fora da fila; uma medição agora pode sair errada")
        amostras: list[tuple[float, int]] = []  # (instante, quantos rodavam)

        def contar():
            if len(amostras) < 20 or time.time() - amostras[-1][0] >= 5:
                with fila.trava():
                    amostras.append((time.time(), sum(f["rodando"] for f in fila.ler())))
        contar()
        inicio = time.time()
        rc, estourou = executar(cmd, a.timeout, contar)
        fim = time.time()
        registro = {"comando": assinatura(tipo, cmd), "tipo": tipo, "rc": rc, "s": round(fim - inicio, 1),
                    "juntos": media_no_tempo(amostras, fim), "mb": round(grupo.pico_mb() or 0), "fim": round(fim)}
        if estourou:
            registro["estourou"] = True
        return rc
    finally:
        fila.sair(registro)
        if not estourou:  # no estouro o job continua valendo: ao sair daqui, o Windows encerra o que sobrou do comando
            grupo.soltar()


# --- lote --------------------------------------------------------------------------------------------------------

def duracao(registros: list[dict]) -> float | None:
    """Mediana das execuções que passaram: teste que quebra no começo acaba antes e pareceria curto. Se nenhuma passou,
    a mais demorada, que é o mínimo que ele leva."""
    certas = [r.get("s", 0) for r in registros if r.get("rc") == 0]
    return statistics.median(certas) if certas else max((r.get("s", 0) for r in registros), default=None)


def separar(itens: list[str], tempo: dict[str, float], longo_s: float, ditos=()) -> tuple[list[str], list[str]]:
    """(curtos, longos), cada um do mais rápido para o mais lento. Longo é o que a medida ou `ditos` diz; o item sem
    nenhum dos dois conta como curto e vem antes: é teste novo."""
    ordem = sorted(dict.fromkeys(itens), key=lambda i: tempo.get(i, 0))
    longos = [i for i in ordem if i in ditos or tempo.get(i, 0) > longo_s]
    return [i for i in ordem if i not in longos], longos


def lote(argv: list[str]) -> int:
    """Um comando por item, cada um com a sua vez na fila: entre um e outro, a vaga atende quem espera."""
    corte = argv.index("--") if "--" in argv else len(argv)
    p = argparse.ArgumentParser(prog="fila.py lote", description=lote.__doc__)
    p.add_argument("--itens", nargs="+", required=True, help="cada item troca o {} do comando")
    p.add_argument("--longos", nargs="+", default=[], help="itens longos que a fila ainda não mediu; nome fora de --itens é ignorado")
    p.add_argument("--curtos", action="store_true", help="só os curtos; os longos são listados e ficam para a entrega")
    p.add_argument("--tudo", action="store_true", help="roda os longos mesmo se um curto falhar")
    p.add_argument("--juntos", type=int, default=1, help="quantos do lote disputam a fila ao mesmo tempo (padrão 1)")
    p.add_argument("--falha", metavar="REGEX", help="texto na saída que também conta como falha")
    p.add_argument("--saida", metavar="PASTA", help="pasta dos logs (padrão: uma nova, temporária)")
    p.add_argument("--tipo")
    p.add_argument("--timeout", type=float, default=0, metavar="S", help="limite de cada item; a espera na fila não conta")
    a = p.parse_args(argv[:corte])
    cmd = argv[corte + 1:]
    if not any("{}" in c for c in cmd):
        p.error("falta o comando depois de --, com {} no lugar do item")
    if a.curtos and a.tudo:
        p.error("--curtos e --tudo se contradizem")
    falha = re.compile(a.falha) if a.falha else None
    if os.environ.get(DENTRO):
        avisar("este lote já roda dentro de uma vaga e vai segurá-la até o fim; chame o lote direto, sem outro fila.py por fora")
    fila, tipo = Fila(), (a.tipo or tipo_de(cmd)).lower()
    montar = {i: [c.replace("{}", i) for c in cmd] for i in a.itens}
    medidas: dict[str, list[dict]] = {}
    for r in fila.registros():
        medidas.setdefault(r.get("comando"), []).append(r)
    tempo = {i: d for i, c in montar.items() if (d := duracao(medidas.get(assinatura(tipo, c), []))) is not None}
    curtos, longos = separar(a.itens, tempo, fila.cfg["longo_s"], a.longos)
    ordem = {i: n for n, i in enumerate(curtos + longos, 1)}
    pasta = Path(a.saida or tempfile.mkdtemp(prefix="fila-lote-"))
    pasta.mkdir(parents=True, exist_ok=True)

    def um(item: str) -> bool:
        nome = re.sub(r"[^\w.-]+", "_", item)
        log = pasta / f"{ordem[item]:02d}-{nome}.log"
        chamada = [sys.executable, str(Path(__file__).resolve()), "--tipo", tipo, "--timeout", str(a.timeout), "--", *montar[item]]
        inicio = time.time()
        with open(log, "wb") as f:
            rc = subprocess.run(chamada, stdout=f, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL).returncode
        achou = falha and falha.search(log.read_text(encoding="utf-8", errors="replace"))
        ok = rc == 0 and not achou
        print(f"{'OK   ' if ok else 'FALHA'} {item}  saida={rc}  {time.time() - inicio:.0f}s com a espera  {log}"
              + (f"  | {achou.group(0)}" if achou else ""), flush=True)
        return ok

    grupo = Grupo()
    with ThreadPoolExecutor(max(1, a.juntos)) as ex:
        certos = list(ex.map(um, curtos))
        faltou = []
        if longos and a.curtos:
            faltou, motivo = longos, "longo, fica para a entrega (rode sem --curtos)"
        elif longos and not all(certos) and not a.tudo:
            faltou, motivo = longos, "longo, não rodou porque um curto falhou"
        else:
            certos += ex.map(um, longos)
    grupo.soltar()
    for i in faltou:
        print(f"NAO RODOU {i}  {f'~{tempo[i]:.0f}s' if i in tempo else 'sem medida'}  {motivo}")
    print(f"lote: {sum(certos)} ok, {len(certos) - sum(certos)} com falha, {len(faltou)} sem rodar")
    if not certos:
        return 75  # nada rodou: não é um lote aprovado
    return 0 if all(certos) else 1


def estado(como_json: bool) -> int:
    fila = Fila()
    with fila.trava():
        fichas = fila.ler()
    regs, agora = fila.registros(), time.time()
    n = limite(regs, fila.cfg)
    medianas = {i: r for i in range(1, fila.cfg["teto"]) if (r := razao(regs, i)) is not None}
    livre = memoria_livre_mb()
    if como_json:
        print(json.dumps({"limite": n, "config": fila.cfg, "medianas":
                          {f"{i}->{i + 1}": round(r, 3) if math.isfinite(r) else "estoura" for i, r in medianas.items()},
                          "registros": len(regs),
                          "memoria_livre_mb": livre and round(livre), "fichas": fichas}, ensure_ascii=False))
        return 0
    print(f"limite {n} (base {fila.cfg['base']}, teto {fila.cfg['teto']}, mínimo {fila.cfg['minimo']:g}), {len(regs)} comandos medidos"
          + (f", memória livre {livre:.0f} MB" if livre is not None else ""))
    for i, r in medianas.items():
        quanto = f"tempo mediano x{r:.2f}" if math.isfinite(r) else "passa a estourar o tempo"
        print(f"  de {i} para {i + 1} juntos: {quanto} ({'rende' if rende(i, r) else 'não rende'})")
    if not medianas:
        print(f"  mediana ainda sem base: faltam comandos repetidos com números diferentes de vizinhos (mínimo {MIN_COMANDOS})")
    for f in fichas:
        print(f"  {'rodando ' if f['rodando'] else 'esperando'} {agora - f.get('inicio', f['desde']):5.0f}s  {f['tipo']}"
              f"  em {f['pasta']}{'  (exclusivo)' if f['exclusivo'] else ''}")
    return 0


def main() -> int:
    for s in (sys.stdout, sys.stderr):
        with contextlib.suppress(AttributeError, ValueError):
            s.reconfigure(encoding="utf-8", errors="replace")
    argv = sys.argv[1:]
    if argv[:1] == ["estado"]:
        return estado("--json" in argv)
    if argv[:1] == ["lote"]:
        return lote(argv[1:])
    corte = argv.index("--") if "--" in argv else len(argv)
    p = argparse.ArgumentParser(prog="fila.py", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--exclusivo", action="store_true", help="roda sozinho: medição de fps ou de tempo, captura de tela em tempo real")
    p.add_argument("--tipo", help="nome do grupo para a memória e o estado (padrão: o programa)")
    p.add_argument("--timeout", type=float, default=0, metavar="S", help="encerra o comando (código 124); a espera na fila não conta")
    p.add_argument("--max-espera", type=float, default=0, metavar="MIN", help="desiste com código 75 sem rodar o comando")
    a = p.parse_args(argv[:corte])
    cmd = argv[corte + 1:]
    if not cmd:
        p.error("falta o comando depois de --")
    return rodar(a, cmd)


if __name__ == "__main__":
    sys.exit(main())
