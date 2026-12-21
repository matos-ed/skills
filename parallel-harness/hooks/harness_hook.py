#!/usr/bin/env python3
"""Claude Code hooks for the parallel harness (stdlib only).

Wire in .claude/settings.json (see modules/setup.md):
  SessionStart              -> harness_hook.py session-start
  PostToolUse  Write|Edit   -> harness_hook.py post-task
  PreToolUse   Write|Edit   -> harness_hook.py pre-edit
  Stop                      -> harness_hook.py stop

Every mode reads the hook JSON from stdin, finds the project by `cwd`, and exits 0 silently
when the project has no .harness/config.json. Nothing here ever blocks unless the config sets
"guard": "deny" (default "ask" = the user confirms edits to files owned by a running task).

A task's state is its file status plus its last ledger event (`harness.estados`), as `run` sees it: a
task a session took with `log pegar` is running even while its file still says `pronta`.
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import harness as H  # noqa: E402


def _load(inp: dict):
    root = Path(inp.get("cwd") or ".").resolve()
    for p in [root, *root.parents]:
        if (p / ".harness" / "config.json").exists():
            cfg = json.loads((p / ".harness" / "config.json").read_text(encoding="utf-8"))
            return p, cfg, H.load_tasks(p, cfg)
    return None, None, None


def _est(root, cfg, tasks) -> dict:
    return H.estados(tasks, H.read_events(root, cfg), cfg)


def _rodando(tasks, est) -> list:
    return [t for t in tasks.values() if est[t.id]["estado"] == "rodando" or (t.status == "em execução" and est[t.id]["estado"] != "aceita")]


def _rel(root: Path, f: str) -> str:
    try:
        return Path(f).resolve().relative_to(root).as_posix()
    except ValueError:
        return f.replace("\\", "/")


def _out(obj: dict) -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    print(json.dumps(obj, ensure_ascii=False))


def session_start(root, cfg, tasks) -> None:
    est = _est(root, cfg, tasks)
    by = lambda s: [t.id for t in tasks.values() if est[t.id]["estado"] == s]
    ready = [t.id for t in H.ready(tasks, cfg, est, so_executor=False)]
    running, delivered, integrated = [t.id for t in _rodando(tasks, est)], by("entregue"), by(H.INTEGRADA)
    blocked = sorted(set(by("bloqueada")) | {t.id for t in tasks.values() if t.status == "em execução" and re.search(r"## Bloqueios \(executor\)\s*\n(?!—)", t.path.read_text(encoding="utf-8"))})
    waves = H.waves(tasks, cfg, est)
    lines = [f"Harness ({cfg.get('tasks_dir')}): prontas {ready or '—'}; em execução {running or '—'}; com bloqueio {blocked or '—'}; entregues sem revisão {delivered or '—'}; integradas esperando aceite {integrated or '—'}."]
    if waves:
        lines.append("Ondas previstas: " + " | ".join(",".join(t.id for t in w) for w in waves[:5]))
    hot = {}
    for t in tasks.values():
        if est[t.id]["estado"] != "aceita":
            for f in t.files:
                hot.setdefault(f, []).append(t.id)
    top = [f"{f} ({len(i)})" for f, i in sorted(hot.items(), key=lambda x: -len(x[1]))[:3] if len(i) >= 3]
    if top:
        lines.append("Hotspots: " + ", ".join(top))
    _out({"hookSpecificOutput": {"hookEventName": "SessionStart", "additionalContext": "\n".join(lines)}})


def post_task(inp, root, cfg, tasks) -> None:
    f = _rel(root, (inp.get("tool_input") or {}).get("file_path", ""))
    tdir = cfg.get("tasks_dir", "docs/tarefas").rstrip("/") + "/"
    if not (f.startswith(tdir) and re.search(r"/T-\d+[^/]*\.md$", f)):
        return
    t = H.parse_task(root / f, cfg)
    text = (root / f).read_text(encoding="utf-8")
    warn = []
    m = re.search(r"\*\*Pode editar:\*\*(.*)", text)
    if not m:
        warn.append("falta a linha '**Pode editar:**'")
    elif not t.files:
        warn.append("'Pode editar' sem caminhos entre crases")
    elif any("/" not in x for x in t.files):
        warn.append(f"caminhos sem pasta em 'Pode editar': {[x for x in t.files if '/' not in x]} (escreva o caminho inteiro)")
    miss = [d for d in t.deps if d not in tasks]
    if miss:
        warn.append(f"dependências inexistentes: {miss}")
    if not t.tests and "Critérios de aceite" in text:
        warn.append("nenhum teste rodável nos critérios (padrão " + cfg.get("test_pattern", "") + ")")
    running = [o for o in _rodando(tasks, _est(root, cfg, tasks)) if o.id != t.id]
    cross = H.conflicts(t, running)
    if cross:
        warn.append(f"cruza arquivos com tarefa(s) em execução: {cross}")
    if warn:
        _out({"hookSpecificOutput": {"hookEventName": "PostToolUse", "additionalContext": f"Harness, {t.id}: " + "; ".join(warn)}})


def _modules(root: Path) -> list[tuple[str, list[str]]]:
    p = root / "docs" / "arquitetura" / "modulos.md"
    if not p.exists():
        return []
    out = []
    for line in p.read_text(encoding="utf-8").splitlines():
        cols = [c.strip() for c in line.split("|")]
        if len(cols) > 4 and cols[1] and not cols[1].startswith("---") and cols[1] != "módulo":
            paths = [x.rstrip("*") for x in re.findall(r"`([^`]+)`", cols[2]) if "/" in x]
            out.append((cols[1].strip("* "), [x for x in paths], cols[3]))
    return out


def pre_edit(inp, root, cfg, tasks) -> None:
    f = _rel(root, (inp.get("tool_input") or {}).get("file_path", ""))
    if not f or f.startswith(cfg.get("tasks_dir", "docs/tarefas")):
        return
    owners = [t.id for t in _rodando(tasks, _est(root, cfg, tasks)) if any(H.overlap(f, x) for x in t.files)]
    ctx = []
    for name, paths, owner in _modules(root):
        if any(H.overlap(f, p.rstrip("/")) or (p.endswith("/") and f.startswith(p)) for p in paths):
            ctx.append(f"{f} pertence ao módulo '{name}' (dono: {owner})")
            break
    if owners:
        mode = cfg.get("guard", "ask")
        _out({"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": mode,
                                     "permissionDecisionReason": f"{f} está no 'Pode editar' de tarefa em execução: {owners}. Editar agora pode conflitar com o executor."}})
    elif ctx:
        _out({"hookSpecificOutput": {"hookEventName": "PreToolUse", "additionalContext": "Harness: " + "; ".join(ctx) + ". Se não é o seu módulo, peça à master (protocolo entre sessões)."}})


def stop(root, cfg, tasks) -> None:
    est = _est(root, cfg, tasks)
    pend = [t.id for t in tasks.values() if est[t.id]["estado"] == "entregue"]
    integ = [t.id for t in tasks.values() if est[t.id]["estado"] == H.INTEGRADA]
    msgs = ([f"tarefas entregues e ainda sem revisão: {pend}"] if pend else []) + \
           ([f"tarefas integradas esperando aceite (aceitar | devolver): {integ}"] if integ else [])
    if msgs:
        _out({"systemMessage": "Harness: " + "; ".join(msgs)})


def main() -> int:
    mode = sys.argv[1] if len(sys.argv) > 1 else ""
    try:
        inp = json.loads(sys.stdin.read() or "{}")
    except json.JSONDecodeError:
        inp = {}
    root, cfg, tasks = _load(inp)
    if root is None:
        return 0
    try:
        if mode == "session-start":
            session_start(root, cfg, tasks)
        elif mode == "post-task":
            post_task(inp, root, cfg, tasks)
        elif mode == "pre-edit":
            pre_edit(inp, root, cfg, tasks)
        elif mode == "stop":
            stop(root, cfg, tasks)
    except Exception as e:  # a hook must never break the session
        print(f"harness hook ({mode}) ignorou um erro: {e}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
