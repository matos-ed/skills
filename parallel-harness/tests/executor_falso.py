"""Fake executor (cwd = the task's worktree). Usage: executor_falso.py <folder with the plans> <id> <task_path>

<folder>/<id>.json says what to do: "arquivos" {path: text, or null to delete}, "comandos" [shell command],
"imprime" text for the log (quota message), "dorme" seconds, "status" to declare ("" leaves the task file alone).
"""
import json
import re
import subprocess
import sys
import time
from pathlib import Path

pasta, tid, ficha = sys.argv[1:4]
plano = json.loads((Path(pasta) / f"{tid}.json").read_text(encoding="utf-8"))
for nome, texto in plano.get("arquivos", {}).items():
    p = Path(nome)
    if texto is None:
        p.unlink()
    else:
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(texto, encoding="utf-8")
for c in plano.get("comandos", []):
    subprocess.run(c, shell=True, check=True)
time.sleep(plano.get("dorme", 0))
print(plano.get("imprime", ""))
if plano.get("status", "entregue"):
    f = Path(ficha)
    s = re.sub(r"(?m)^status: .*$", "status: " + plano.get("status", "entregue"), f.read_text(encoding="utf-8"), count=1)
    f.write_text(s.replace("## Relatório do executor\n", "## Relatório do executor\nTodos os testes passam.\n"), encoding="utf-8")
