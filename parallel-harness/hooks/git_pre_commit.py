#!/usr/bin/env python3
"""Optional git pre-commit hook: refuse a commit on the base branch that touches a file owned by a
running task (file status "em execução", or a ledger owner: `log pegar` / `progresso`). Install: copy or call from .git/hooks/pre-commit:
    python ~/.claude/skills/parallel-harness/hooks/git_pre_commit.py
Bypass for a deliberate fix: HARNESS_ALLOW=1 git commit ...
"""
import json
import os
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import harness as H  # noqa: E402


def main() -> int:
    if os.environ.get("HARNESS_ALLOW") == "1":
        return 0
    root = Path(subprocess.run(["git", "rev-parse", "--show-toplevel"], capture_output=True, text=True).stdout.strip())
    cfg_p = root / ".harness" / "config.json"
    if not cfg_p.exists():
        return 0
    cfg = json.loads(cfg_p.read_text(encoding="utf-8"))
    branch = subprocess.run(["git", "rev-parse", "--abbrev-ref", "HEAD"], cwd=root, capture_output=True, text=True).stdout.strip()
    if branch != cfg.get("base_branch", "main"):
        return 0
    staged = subprocess.run(["git", "diff", "--cached", "--name-only"], cwd=root, capture_output=True, text=True).stdout.split()
    tasks = H.load_tasks(root, cfg)
    est = H.estados(tasks, H.read_events(root, cfg), cfg)  # file status + last ledger event, as `run` sees it
    hits = []
    for t in tasks.values():
        if est[t.id]["estado"] == "rodando" or (t.status == "em execução" and est[t.id]["estado"] != "aceita"):
            for f in staged:
                if any(H.overlap(f, x) for x in t.files):
                    hits.append(f"{f} ({t.id})")
    if hits:
        print("harness: commit recusado; arquivos de tarefa em execução: " + ", ".join(hits) + ". Use HARNESS_ALLOW=1 se for de propósito.")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
