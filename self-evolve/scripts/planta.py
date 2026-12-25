#!/usr/bin/env python3
"""planta: confere a planta de uma obra e liga cada parte ao goal-loop.

Rode na raiz do projeto. A planta (JSON) só tem definição; o estado de cada parte
fica em .goal/features.json, o mesmo arquivo que o goal-loop lê.

  planta.py conferir PLANTA [--linha-de-base]    acusa parte sem id, endereço, motivo ou checagem
  planta.py mapa PLANTA                          desenha a grade por camada, para o usuário aprovar
  planta.py itens PLANTA [--replanejar|--nova]   gera .goal/features.json (mantém o estado do que não mudou);
                                                 --nova guarda o goal já fechado e começa outro
  planta.py estado PLANTA [--completo]           estado por parte e a próxima; --completo é a entrada do juiz
  planta.py aprovar PLANTA --parte ID --frase "palavras do usuário"
  planta.py reprovar PLANTA --parte ID --quem checagem|juiz|usuario --motivo "..."
  planta.py pronto PLANTA                        done_check do goal-loop: tudo marcado, aprovado e medido de novo
  planta.py licoes PLANTA                        reprovações registradas, matéria-prima da evolução

Saída: 0 = certo, 1 = ainda não ou com problema, 3 = uso errado. Só biblioteca padrão, Python 3.8+.
"""
import argparse
import datetime
import glob
import hashlib
import json
import os
import re
import subprocess
import sys
from pathlib import Path

GOAL = Path(".goal")
ITENS = GOAL / "features.json"
CONGELADO = GOAL / "frozen.json"
TEMPO_LIMITE = 600
GUARDADOS = Path(".goal-feitos")
# Comandos que saem com 0 sem olhar o trabalho. A linha de base pega os que escaparem daqui.
COMANDO_VAZIO = re.compile(
    r"""^\s*@?(true|:|ver|cd|pwd|exit(\s+/b)?(\s+0)?|(echo|rem|printf)\b[^|]*|\S+\s+(--version|-V)|\S+\s+-c\s+["']?pass["']?)?\s*$""", re.I)
# Sinais de que a checagem falhou por não existir, e não porque a obra falta.
NAO_EXISTE = re.compile(r"No module named|can't open file|No such file|not recognized|command not found|"
                        r"reconhecido como um comando|Cannot find module|no tests ran|Ran 0 tests", re.I)
CAMPOS = {
    "planta": {"nome", "objetivo", "enderecos", "indices", "partes", "nota"},
    "enderecos": {"grade", "lista", "vazios", "nota"},
    "parte": {"id", "endereco", "camada", "o_que", "usa", "motivo", "depende_de", "check", "aprovacao", "olhar", "resultado", "nota"},
}


def agora():
    return datetime.datetime.now().isoformat(timespec="seconds")


def erro_de_uso(msg):
    print(f"ERRO: {msg}")
    sys.exit(3)


def ler_json(caminho):
    try:
        return json.loads(Path(caminho).read_text(encoding="utf-8-sig"))
    except FileNotFoundError:
        erro_de_uso(f"{caminho} não existe.")
    except UnicodeDecodeError:
        erro_de_uso(f"{caminho} não está em UTF-8. Salve de novo em UTF-8.")
    except json.JSONDecodeError as exc:
        erro_de_uso(f"{caminho} não é JSON válido: {exc}")


def ler_planta(caminho):
    planta = ler_json(caminho)
    if not isinstance(planta, dict) or not isinstance(planta.get("partes"), list) or not planta["partes"]:
        erro_de_uso("a planta precisa de uma lista 'partes' com pelo menos uma parte.")
    if not all(isinstance(p, dict) for p in planta["partes"]):
        erro_de_uso("cada item de 'partes' precisa ser um objeto.")
    return planta


# ---------- endereços ----------

def coluna_num(letras):
    n = 0
    for c in letras.upper():
        n = n * 26 + ord(c) - 64
    return n


def coluna_nome(n):
    s = ""
    while n:
        n, r = divmod(n - 1, 26)
        s = chr(65 + r) + s
    return s


def expandir_celulas(texto):
    """'B2' -> {B2}; 'B2:C3' -> {B2,B3,C2,C3}. None se não for célula."""
    m = re.fullmatch(r"([A-Za-z]+)(\d+)(?::([A-Za-z]+)(\d+))?", str(texto).strip())
    if not m:
        return None
    c1, l1 = coluna_num(m[1]), int(m[2])
    c2, l2 = (coluna_num(m[3]), int(m[4])) if m[3] else (c1, l1)
    return {f"{coluna_nome(c)}{l}" for c in range(min(c1, c2), max(c1, c2) + 1)
            for l in range(min(l1, l2), max(l1, l2) + 1)}


def enderecos_da_planta(planta, problemas):
    """Todos os lugares que existem: a grade inteira ou a lista declarada."""
    e = planta.get("enderecos")
    if not isinstance(e, dict) or ("grade" in e) == ("lista" in e):
        problemas.append("planta: 'enderecos' precisa de 'grade' (ex.: \"A1:F8\") ou de 'lista', um dos dois")
        return None, False
    if "grade" in e:
        celulas = expandir_celulas(e["grade"])
        if not celulas:
            problemas.append(f"planta: grade inválida: {e['grade']!r} (use \"A1:F8\")")
        return celulas, True
    if not isinstance(e["lista"], list) or not e["lista"] or not all(isinstance(x, str) for x in e["lista"]):
        problemas.append("planta: 'enderecos.lista' precisa ser uma lista de textos com pelo menos um lugar")
        return None, False
    return set(e["lista"]), False


def enderecos_da_parte(parte, grade):
    """Devolve (lugares, inválidos)."""
    bruto = parte.get("endereco")
    bruto = bruto if isinstance(bruto, list) else [bruto]
    lugares, invalidos = set(), []
    for b in bruto:
        if not isinstance(b, str) or not b.strip():
            invalidos.append(b)
        elif grade:
            c = expandir_celulas(b)
            if c is None:
                invalidos.append(b)
            else:
                lugares |= c
        else:
            lugares.add(b)
    return lugares, invalidos


# ---------- conferência ----------

def so_usuario(parte):
    return parte.get("aprovacao") == "usuario" and not parte.get("check")


def checagem_vazia(comando):
    return all(COMANDO_VAZIO.match(pedaco) for pedaco in re.split(r"&&|\|\||[;&]", comando))


def lista_de_textos(valor):
    return isinstance(valor, list) and all(isinstance(x, str) for x in valor)


def conferir_formato(planta):
    """Tipos e nomes de campo. O resto da conferência só roda com o formato certo."""
    problemas = []

    def desconhecidos(nome, objeto, campos):
        for campo in objeto:
            if campo not in CAMPOS[campos]:
                problemas.append(f"{nome}: campo desconhecido {campo!r} (nome errado? comentário vai em 'nota')")
    desconhecidos("planta", planta, "planta")
    if isinstance(planta.get("enderecos"), dict):
        desconhecidos("planta.enderecos", planta["enderecos"], "enderecos")
    for n, p in enumerate(planta["partes"], 1):
        nome = p["id"] if isinstance(p.get("id"), str) and p["id"].strip() else f"parte nº {n}"
        desconhecidos(nome, p, "parte")
        for campo in ("usa", "depende_de", "resultado"):
            if campo in p and not lista_de_textos(p[campo]):
                problemas.append(f"{nome}: '{campo}' precisa ser uma lista de textos")
        for campo in ("camada", "check", "olhar"):
            if campo in p and not isinstance(p[campo], str):
                problemas.append(f"{nome}: '{campo}' precisa ser texto")
    return problemas


def conferir(planta):
    problemas, avisos = conferir_formato(planta), []
    if problemas:
        return problemas, avisos
    validos, grade = enderecos_da_planta(planta, problemas)
    indices = planta.get("indices") or {}
    if not isinstance(indices, dict) or not all(isinstance(t, dict) for t in indices.values()):
        problemas.append("planta: 'indices' precisa ser {tabela: {codigo: descrição}}")
        indices = {}
    for tabela, codigos in indices.items():
        for codigo, descricao in codigos.items():
            if not descricao:
                problemas.append(f"planta: índice {tabela}:{codigo} sem descrição")
    ids, usados, cobertos, camadas = set(), set(), set(), {}
    todos_ids = {p.get("id") for p in planta["partes"] if isinstance(p.get("id"), str)}

    for n, p in enumerate(planta["partes"], 1):
        pid = p.get("id")
        nome = pid if isinstance(pid, str) and pid.strip() else f"parte nº {n}"
        if nome != pid:
            problemas.append(f"{nome}: sem 'id'")
        elif not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*", pid):
            problemas.append(f"{nome}: 'id' só com letras sem acento, números, ponto, hífen e sublinhado")
        elif pid in ids:
            problemas.append(f"{nome}: 'id' repetido")
        ids.add(pid if isinstance(pid, str) else None)
        for campo in ("o_que", "motivo"):
            if not isinstance(p.get(campo), str) or not p[campo].strip():
                problemas.append(f"{nome}: sem '{campo}'")

        lugares, invalidos = enderecos_da_parte(p, grade)
        if invalidos:
            problemas.append(f"{nome}: sem 'endereco' válido ({invalidos})")
        if validos is not None:
            fora = sorted(lugares - validos)
            if fora:
                problemas.append(f"{nome}: endereço que não existe na planta: {', '.join(fora[:5])}")
        cobertos |= lugares
        if p.get("camada"):
            for lugar in sorted(lugares):
                outro = camadas.setdefault((p["camada"], lugar), nome)
                if outro != nome:
                    problemas.append(f"{nome}: ocupa {lugar} na camada '{p['camada']}', que já é de {outro}")

        check = p.get("check")
        if check and check.strip() and checagem_vazia(check):
            problemas.append(f"{nome}: checagem que sempre passa: {check!r}")
        elif not (check or "").strip():
            if p.get("aprovacao") != "usuario":
                problemas.append(f"{nome}: sem checagem ('check', ou 'aprovacao': \"usuario\" com 'olhar')")
            elif not str(p.get("olhar") or "").strip():
                problemas.append(f"{nome}: depende só do usuário e não diz o que ele deve 'olhar'")
        if p.get("aprovacao") not in (None, "usuario"):
            problemas.append(f"{nome}: 'aprovacao' só aceita \"usuario\"")
        if p.get("olhar") and p.get("aprovacao") != "usuario":
            problemas.append(f"{nome}: tem 'olhar' mas não tem 'aprovacao': \"usuario\"")
        if p.get("aprovacao") == "usuario" and not p.get("resultado"):
            avisos.append(f"{nome}: sem 'resultado', a aprovação do usuário não vence se o arquivo dela mudar")
        if p.get("resultado") and p.get("aprovacao") != "usuario":
            avisos.append(f"{nome}: 'resultado' só tem efeito com 'aprovacao': \"usuario\"")

        for ref in p.get("usa") or []:
            tabela, _, codigo = str(ref).partition(":")
            if codigo not in indices.get(tabela, {}):
                problemas.append(f"{nome}: usa {ref!r}, que não está em 'indices'")
            usados.add((tabela, codigo))
        for dep in p.get("depende_de") or []:
            if dep not in todos_ids or dep == pid:
                problemas.append(f"{nome}: depende de {dep!r}, que não é outra parte da planta")

    if validos:
        vazios = planta["enderecos"].get("vazios") or {}
        if not isinstance(vazios, dict):
            problemas.append("planta: 'enderecos.vazios' precisa ser {endereço: motivo}")
            vazios = {}
        liberados = set()
        for lugar, motivo in vazios.items():
            este = (expandir_celulas(lugar) or {lugar}) if grade else {lugar}
            liberados |= este
            if este - validos:
                problemas.append(f"planta: endereço vazio {lugar} não existe na planta")
            if not isinstance(motivo, str) or not motivo.strip():
                problemas.append(f"planta: endereço vazio {lugar} sem motivo")
        faltam = sorted(validos - cobertos - liberados)
        if faltam:
            resto = f" e mais {len(faltam) - 8}" if len(faltam) > 8 else ""
            problemas.append(f"planta: lugares sem parte nem motivo em 'vazios': {', '.join(faltam[:8])}{resto}")
    for tabela, codigos in indices.items():
        for codigo in codigos:
            if (tabela, codigo) not in usados:
                avisos.append(f"índice {tabela}:{codigo} não é usado por nenhuma parte")
    if not problemas and ordenar(planta["partes"]) is None:
        problemas.append("planta: 'depende_de' forma um ciclo")
    return problemas, avisos


def ordenar(partes):
    """Ordem da planta, com dependências antes. None se houver ciclo."""
    feitas, ordem, restam = set(), [], list(partes)
    while restam:
        pronta = next((p for p in restam if set(p.get("depende_de") or []) <= feitas), None)
        if pronta is None:
            return None
        restam.remove(pronta)
        feitas.add(pronta["id"])
        ordem.append(pronta)
    return ordem


def exigir_planta_boa(planta):
    problemas, _ = conferir(planta)
    if problemas:
        print("PLANTA COM PROBLEMA:")
        for p in problemas:
            print(f"  - {p}")
        sys.exit(1)


# ---------- ponte com o goal-loop ----------

def assinatura(parte, planta):
    """Muda quando muda a parte ou o que um código usado por ela significa (T02 deixou de ser madeira)."""
    significado = {}
    for ref in parte.get("usa") or []:
        tabela, _, codigo = ref.partition(":")
        significado[ref] = planta["indices"][tabela][codigo]
    texto = json.dumps([parte, significado], sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(texto.encode()).hexdigest()[:16]


def digital(parte):
    """(impressão digital dos arquivos que fazem o que o usuário vê, padrões que não acham arquivo)."""
    soma, faltam = hashlib.sha256(), []
    for padrao in parte.get("resultado") or []:
        # Nome exato primeiro: em app/[id]/page.tsx os colchetes não são padrão.
        achados = [padrao] if os.path.isfile(padrao) else glob.glob(padrao, recursive=True)
        arquivos = sorted(a for a in achados if os.path.isfile(a))
        if not arquivos:
            faltam.append(padrao)
        for arquivo in arquivos:
            soma.update(Path(arquivo).as_posix().encode() + b"\0" + hashlib.sha256(Path(arquivo).read_bytes()).digest())
    return soma.hexdigest()[:16], faltam


def aprovada(parte, dados):
    registro = dados.get("aprovacoes", {}).get(parte["id"])
    return bool(registro) and registro.get("resultado") == digital(parte)[0]


def motivo_vencida(registro):
    return "o resultado mudou" if "resultado" in registro else "é antiga, sem impressão digital do resultado"


def nome_da_planta(caminho):
    return Path(os.path.normcase(os.path.relpath(caminho))).as_posix()


def status_do_goal():
    arquivo = GOAL / "goal.json"
    return ler_json(arquivo).get("status") if arquivo.exists() else None


def avisar_goal_fechado():
    status = status_do_goal()
    if status not in (None, "active"):
        print(f"ATENÇÃO: o goal já foi fechado como {status}, e o goal-loop não registra mais nada nele. "
              "Para continuar: 'itens --nova' (mantém o estado das partes), goal.json novo e 'goal_guard.py init'.")


def texto_endereco(parte):
    e = parte["endereco"]
    return ", ".join(e) if isinstance(e, list) else e


def comando_aprovado(caminho, pid):
    return f'"{Path(sys.executable).as_posix()}" "{Path(__file__).resolve().as_posix()}" aprovado "{Path(caminho).as_posix()}" --parte {pid}'


def montar_item(parte, caminho, planta):
    return {
        "id": parte["id"],
        "description": f"[{texto_endereco(parte)}] {parte['o_que']}",
        "check": comando_aprovado(caminho, parte["id"]) if so_usuario(parte) else parte["check"],
        "planta": assinatura(parte, planta),
        "passes": False,
    }


def ler_estado(planta, caminho):
    exigir_planta_boa(planta)
    dados = ler_json(ITENS)
    if not isinstance(dados, dict) or dados.get("planta") != nome_da_planta(caminho):
        erro_de_uso(f"{ITENS.as_posix()} não foi gerado por esta planta: rode 'itens'.")
    por_id = {i.get("id"): i for i in dados["items"]}
    if (set(por_id) != {p["id"] for p in planta["partes"]}
            or any(por_id[p["id"]].get("planta") != assinatura(p, planta) for p in planta["partes"])):
        print("PLANTA E ESTADO DIFERENTES: a planta mudou depois de 'itens'.")
        print("Mudar a planta no meio da obra precisa do ok do usuário; depois, 'itens --replanejar'.")
        sys.exit(1)
    return dados, por_id


def gravar_estado(dados):
    ITENS.write_text(json.dumps(dados, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def achar_parte(planta, pid):
    parte = next((p for p in planta["partes"] if p.get("id") == pid), None)
    if parte is None:
        erro_de_uso(f"a planta não tem a parte {pid!r}.")
    return parte


def situacao(parte, item, dados):
    if parte["id"] in dados.get("aprovacoes", {}):
        return "aprovada" if aprovada(parte, dados) else f"aprovação vencida: {motivo_vencida(dados['aprovacoes'][parte['id']])}"
    if item["passes"]:
        return "medida, falta o usuário" if parte.get("aprovacao") == "usuario" else "medida"
    if so_usuario(parte):
        return "planejada, só o usuário aprova"
    return "planejada"


def rodar(comando):
    try:
        r = subprocess.run(comando, shell=True, capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=TEMPO_LIMITE)
    except subprocess.TimeoutExpired:
        return None, f"passou de {TEMPO_LIMITE}s", ""
    saida = ((r.stdout or "") + (r.stderr or "")).strip()
    return r.returncode, saida.splitlines()[-1].strip() if saida else "", saida


# ---------- comandos ----------

def cmd_conferir(a):
    planta = ler_planta(a.planta)
    problemas, avisos = conferir(planta)
    for p in problemas:
        print(f"  - {p}")
    for v in avisos:
        print(f"  aviso: {v}")
    if problemas:
        print(f"RESULTADO: PLANTA COM {len(problemas)} PROBLEMA(S)")
        return 1
    if a.linha_de_base:
        for p in planta["partes"]:
            if not p.get("check"):
                continue
            codigo, fim, saida = rodar(p["check"])
            if codigo == 0:
                print(f"  {p['id']}: JÁ PASSA antes da obra: parte pronta ou checagem fraca")
            elif NAO_EXISTE.search(saida):
                motivo = next(linha for linha in saida.splitlines() if NAO_EXISTE.search(linha)).strip()
                print(f"  {p['id']}: A CHECAGEM TALVEZ NÃO EXISTA AINDA ({motivo[:160]})")
            else:
                print(f"  {p['id']}: falha hoje (saída {codigo}: {fim[:120]})")
    print(f"RESULTADO: PLANTA BOA ({len(planta['partes'])} partes)")
    return 0


def cmd_mapa(a):
    planta = ler_planta(a.planta)
    exigir_planta_boa(planta)
    e, partes = planta["enderecos"], planta["partes"]
    numero = {p["id"]: f"{n:02d}" for n, p in enumerate(partes, 1)}
    lugares = {p["id"]: enderecos_da_parte(p, "grade" in e)[0] for p in partes}
    vazios = e.get("vazios") or {}
    if "grade" not in e:
        for lugar in e["lista"]:
            aqui = [p["id"] for p in partes if lugar in lugares[p["id"]]]
            print(f"{lugar}: {', '.join(aqui) or 'vazio, ' + vazios.get(lugar, '')}")
        return 0
    celulas = enderecos_da_planta(planta, [])[0]
    livres = set().union(*(expandir_celulas(v) or set() for v in vazios))
    pares = [re.fullmatch(r"([A-Z]+)(\d+)", c) for c in celulas]
    colunas = sorted({coluna_num(m[1]) for m in pares})
    linhas = sorted({int(m[2]) for m in pares})
    largura = max(2, len(coluna_nome(colunas[-1])))
    for camada in dict.fromkeys(p.get("camada") or "sem camada" for p in partes):
        print(f"Camada: {camada}")
        print("    " + " ".join(coluna_nome(c).rjust(largura) for c in colunas))
        for linha in linhas:
            fila = []
            for c in colunas:
                lugar = f"{coluna_nome(c)}{linha}"
                dono = [numero[p["id"]] for p in partes
                        if (p.get("camada") or "sem camada") == camada and lugar in lugares[p["id"]]]
                fila.append(("++" if len(dono) > 1 else dono[0] if dono else "--" if lugar in livres else ".").rjust(largura))
            print(f"{linha:>3} " + " ".join(fila))
        print()
    for p in partes:
        usa = f" ({', '.join(p['usa'])})" if p.get("usa") else ""
        print(f"{numero[p['id']]} {p['id']}: {p['o_que']}{usa}")
    print(".  nada nesta camada    --  vazio de propósito    ++  mais de uma parte")
    return 0


def cmd_itens(a):
    planta = ler_planta(a.planta)
    exigir_planta_boa(planta)
    antigos, dados = {}, {}
    if ITENS.exists():
        dados = ler_json(ITENS)
        de_quem = dados.get("planta") if isinstance(dados, dict) else None
        mesma = de_quem == nome_da_planta(a.planta)
        if a.nova:
            if status_do_goal() == "active":
                erro_de_uso("o goal atual ainda está ativo. Feche-o com 'goal_guard.py close' antes de começar outro.")
            destino = GUARDADOS / f"{Path(de_quem or 'goal').stem}-{datetime.datetime.now():%Y%m%d-%H%M%S-%f}"
            destino.parent.mkdir(exist_ok=True)
            GOAL.rename(destino)
            print(f"Goal anterior guardado em {destino.as_posix()}.")
        elif not mesma:
            erro_de_uso(f"{ITENS.as_posix()} é de outra obra ({de_quem or 'sem planta'}). "
                        "Feche esse goal e use 'itens --nova', que o guarda.")
        # Estado e aprovação só passam adiante dentro da mesma planta.
        if mesma:
            antigos = {i["id"]: i for i in dados["items"]}
        else:
            dados = {}
    if CONGELADO.exists() and not a.replanejar:
        erro_de_uso("o goal-loop já congelou este plano. Mudar a planta no meio precisa do ok do usuário; "
                    "com ele, 'itens --replanejar' e depois 'goal_guard.py init --force'.")
    itens, mantidas = [], set()
    for parte in ordenar(planta["partes"]):
        item = montar_item(parte, a.planta, planta)
        velho = antigos.get(parte["id"])
        if velho and velho["planta"] == item["planta"]:
            item["passes"] = velho["passes"]
            mantidas.add(parte["id"])
        itens.append(item)
    dados["planta"] = nome_da_planta(a.planta)
    dados["items"] = itens
    dados["aprovacoes"] = {k: v for k, v in dados.get("aprovacoes", {}).items() if k in mantidas}
    dados.setdefault("reprovacoes", [])
    GOAL.mkdir(exist_ok=True)
    gravar_estado(dados)
    print(f"{ITENS.as_posix()}: {len(itens)} partes, {sum(i['passes'] for i in itens)} já medidas.")
    print("No goal.json:")
    print(f'  "done_check": {json.dumps(comando_pronto(a.planta))}')
    print(f'  "protected": ["{Path(a.planta).as_posix()}", ...os testes e scripts que as checagens usam]')
    print("Crie esses testes antes do 'init': arquivo que nasce depois não fica congelado.")
    return 0


def comando_pronto(caminho):
    return f'"{Path(sys.executable).as_posix()}" "{Path(__file__).resolve().as_posix()}" pronto "{Path(caminho).as_posix()}"'


def cmd_estado(a):
    planta = ler_planta(a.planta)
    dados, por_id = ler_estado(planta, a.planta)
    ordem = ordenar(planta["partes"])
    if a.completo:
        print(f"# Planta: {planta.get('nome', a.planta)}\n\nObjetivo: {planta.get('objetivo', '')}\n")
        for tabela, codigos in (planta.get("indices") or {}).items():
            print(f"Índice {tabela}:")
            for codigo, descricao in codigos.items():
                print(f"  {codigo}: {descricao if isinstance(descricao, str) else json.dumps(descricao, ensure_ascii=False)}")
        print()
    for p in ordem:
        print(f"[{situacao(p, por_id[p['id']], dados)}] {p['id']} @ {texto_endereco(p)}: {p['o_que']}")
        if a.completo:
            print(f"    motivo: {p['motivo']}")
            if p.get("usa"):
                print(f"    usa: {', '.join(p['usa'])}")
            print(f"    checagem: {p.get('check') or 'o usuário olha: ' + p['olhar']}")
            if p.get("check") and p.get("olhar"):
                print(f"    o usuário olha: {p['olhar']}")
    if a.completo:
        return 0
    prontas = {p["id"] for p in ordem if por_id[p["id"]]["passes"] and (not so_usuario(p) or aprovada(p, dados))}
    livres = [p for p in ordem if p["id"] not in prontas and set(p.get("depende_de") or []) <= prontas]
    obra = next((p for p in livres if not so_usuario(p)), None)
    usuario = [p["id"] for p in ordem if p.get("aprovacao") == "usuario" and not aprovada(p, dados)
               and (p["id"] in prontas or p in livres)]
    if obra:
        print(f"PRÓXIMA: {obra['id']} @ {texto_endereco(obra)}")
    if usuario:
        print(f"ESPERANDO O USUÁRIO: {', '.join(usuario)}")
    for p in ordem:
        espera = [d for d in p.get("depende_de") or [] if d not in prontas]
        if p["id"] not in prontas and espera:
            print(f"BLOQUEADA: {p['id']}, espera {', '.join(espera)}")
    avisar_goal_fechado()
    if len(prontas) == len(ordem) and not usuario:
        print("Nada pendente: rode 'pronto'.")
    return 0


def cmd_aprovado(a):
    planta = ler_planta(a.planta)
    dados, _ = ler_estado(planta, a.planta)
    parte = achar_parte(planta, a.parte)
    registro = dados.get("aprovacoes", {}).get(a.parte)
    vale = aprovada(parte, dados)
    print(f"{a.parte}: aprovada pelo usuário em {registro['quando']}" if vale
          else f"{a.parte}: a aprovação venceu: {motivo_vencida(registro)}" if registro
          else f"{a.parte}: o usuário ainda não aprovou")
    return 0 if vale else 1


def cmd_aprovar(a):
    planta = ler_planta(a.planta)
    dados, por_id = ler_estado(planta, a.planta)
    parte = achar_parte(planta, a.parte)
    if parte.get("aprovacao") != "usuario":
        erro_de_uso(f"{a.parte} não pede aprovação do usuário; quem decide é a checagem.")
    if not a.frase.strip():
        erro_de_uso("--frase precisa ter as palavras do usuário.")
    if parte.get("check") and not por_id[a.parte]["passes"]:
        erro_de_uso(f"{a.parte} ainda não foi medida: a checagem vem antes da aprovação.")
    impressao, faltam = digital(parte)
    if faltam:
        erro_de_uso(f"{a.parte}: 'resultado' não acha arquivo em {', '.join(faltam)}. O usuário não pode ter visto isso.")
    dados.setdefault("aprovacoes", {})[a.parte] = {
        "quando": agora(), "frase": a.frase.strip(), "resultado": impressao}
    if so_usuario(parte):  # a aprovação é a própria medida desta parte
        por_id[a.parte]["passes"] = True
    gravar_estado(dados)
    print(f"{a.parte}: aprovação registrada.")
    avisar_goal_fechado()
    return 0


def cmd_reprovar(a):
    planta = ler_planta(a.planta)
    dados, por_id = ler_estado(planta, a.planta)
    parte = achar_parte(planta, a.parte)
    if not a.motivo.strip():
        erro_de_uso("--motivo precisa dizer o que não bate com a planta.")
    dados.setdefault("reprovacoes", []).append({
        "parte": a.parte, "endereco": texto_endereco(parte), "quem": a.quem, "motivo": a.motivo.strip(),
        "passava_na_checagem": por_id[a.parte]["passes"] and not so_usuario(parte), "quando": agora()})
    por_id[a.parte]["passes"] = False
    dados.get("aprovacoes", {}).pop(a.parte, None)
    gravar_estado(dados)
    print(f"{a.parte} volta para a obra. As outras partes ficam como estão.")
    vizinhas = [p["id"] for p in planta["partes"] if a.parte in (p.get("depende_de") or [])]
    if vizinhas:
        print(f"Dependem dela (o 'pronto' mede de novo no fim): {', '.join(vizinhas)}")
    avisar_goal_fechado()
    return 0


def cmd_pronto(a):
    planta = ler_planta(a.planta)
    dados, por_id = ler_estado(planta, a.planta)
    ordem = ordenar(planta["partes"])
    faltam = [p["id"] for p in ordem if not por_id[p["id"]]["passes"]]
    usuario = [p["id"] for p in ordem if p.get("aprovacao") == "usuario" and not aprovada(p, dados)]
    # Antes de tudo marcado, medir de novo custaria caro a cada volta do loop.
    if faltam or usuario:
        if usuario:
            print(f"esperando o usuário: {', '.join(usuario)}")
        print(f"faltam {len(faltam)} de {len(ordem)} partes: {', '.join(faltam) or 'só a aprovação do usuário'}")
        return 1
    quebradas = []
    for p in ordem:
        if p.get("check"):
            codigo, fim, _ = rodar(p["check"])
            if codigo != 0:
                quebradas.append(p["id"])
                print(f"{p['id']} @ {texto_endereco(p)}: quebrou depois de medida (saída {codigo}: {fim[:160]})")
    if quebradas:
        print(f"voltam para a obra (use 'reprovar --quem checagem'): {', '.join(quebradas)}")
        return 1
    print(f"{len(ordem)} de {len(ordem)} partes medidas de novo e aprovadas")
    return 0


def cmd_licoes(a):
    planta = ler_planta(a.planta)
    dados, _ = ler_estado(planta, a.planta)
    registros = dados.get("reprovacoes", [])
    if not registros:
        print("Nenhuma reprovação registrada.")
        return 0
    escaparam = [r for r in registros if r["passava_na_checagem"] and r["quem"] != "checagem"]
    print(f"{len(registros)} reprovação(ões); {len(escaparam)} passaram na checagem e foram pegas por gente ou juiz.")
    for r in registros:
        furo = " [A CHECAGEM NÃO PEGOU]" if r in escaparam else ""
        print(f"- {r['parte']} @ {r['endereco']} ({r['quem']}): {r['motivo']}{furo}")
    return 0


def main():
    for fluxo in (sys.stdout, sys.stderr):
        try:
            fluxo.reconfigure(encoding="utf-8", errors="replace")
        except AttributeError:
            pass
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)

    def novo(nome, func):
        p = sub.add_parser(nome)
        p.add_argument("planta")
        p.set_defaults(func=func)
        return p
    novo("conferir", cmd_conferir).add_argument("--linha-de-base", action="store_true")
    novo("mapa", cmd_mapa)
    modo = novo("itens", cmd_itens).add_mutually_exclusive_group()
    modo.add_argument("--replanejar", action="store_true")
    modo.add_argument("--nova", action="store_true")
    novo("estado", cmd_estado).add_argument("--completo", action="store_true")
    novo("aprovado", cmd_aprovado).add_argument("--parte", required=True)
    p = novo("aprovar", cmd_aprovar)
    p.add_argument("--parte", required=True)
    p.add_argument("--frase", required=True)
    p = novo("reprovar", cmd_reprovar)
    p.add_argument("--parte", required=True)
    p.add_argument("--quem", required=True, choices=["checagem", "juiz", "usuario"])
    p.add_argument("--motivo", required=True)
    novo("pronto", cmd_pronto)
    novo("licoes", cmd_licoes)
    a = ap.parse_args()
    sys.exit(a.func(a))


if __name__ == "__main__":
    main()
