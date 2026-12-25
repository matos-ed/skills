#!/usr/bin/env bash
# Second opinion from Codex Sol for the julgador skill.
#
# Usage: codex-julgar.sh [--cd DIR] [--prompt-file FILE] [--model MODEL]
#   The prompt (request + acceptance criteria + deliverable) comes from
#   --prompt-file or stdin. Codex runs read-only inside DIR (default: cwd).
#
# Exit 0: verdict JSON (scripts/veredito.schema.json) on stdout.
# Exit 2: bad arguments.
# Exit 3: Codex unavailable (not found, no quota, timeout, bad output, or a
#         verdict with an empty "checked": it judged without opening anything;
#         without a working Python the verdict is not validated);
#         the reason goes to stderr and the judge continues alone.
#
# Env: CODEX_JUDGE_MODEL (default gpt-6.2-sol), CODEX_JUDGE_TIMEOUT
#      (seconds, default 600), CODEX_BIN (explicit Codex binary).
set -u

HERE="$(cd "$(dirname "$0")" && pwd)"
MODEL="${CODEX_JUDGE_MODEL:-gpt-6.2-sol}"
TIMEOUT="${CODEX_JUDGE_TIMEOUT:-600}"
DIR="$PWD"
PROMPT_FILE=""

while [ $# -gt 0 ]; do
  case "$1" in
    --cd) DIR="$2"; shift 2 ;;
    --prompt-file) PROMPT_FILE="$2"; shift 2 ;;
    --model) MODEL="$2"; shift 2 ;;
    -h|--help) sed -n '2,17p' "$0"; exit 0 ;;
    *) echo "codex-julgar: argumento desconhecido: $1" >&2; exit 2 ;;
  esac
done

unavailable() { echo "codex-julgar: indisponível: $1" >&2; exit 3; }

find_codex() {
  if [ -n "${CODEX_BIN:-}" ] && [ -x "$CODEX_BIN" ]; then echo "$CODEX_BIN"; return 0; fi
  if command -v codex >/dev/null 2>&1; then command -v codex; return 0; fi
  # Windows (WinGet) installs the CLI without a `codex` alias on PATH.
  local lad="$HOME/AppData/Local"
  if [ -n "${LOCALAPPDATA:-}" ] && command -v cygpath >/dev/null 2>&1; then
    lad="$(cygpath -u "$LOCALAPPDATA")"
  fi
  for c in "$lad"/Microsoft/WinGet/Packages/OpenAI.Codex_*/codex-x86_64-pc-windows-msvc.exe; do
    [ -x "$c" ] && { echo "$c"; return 0; }
  done
  return 1
}

CODEX="$(find_codex)" || unavailable "Codex CLI não encontrado"

TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT

{
  cat "$HERE/codex-brief.md"
  echo
  echo "---"
  echo
  if [ -n "$PROMPT_FILE" ]; then
    [ -f "$PROMPT_FILE" ] || { echo "codex-julgar: arquivo não existe: $PROMPT_FILE" >&2; exit 2; }
    cat "$PROMPT_FILE"
  else
    cat
  fi
} > "$TMP/prompt.md"

RUN=()
command -v timeout >/dev/null 2>&1 && RUN=(timeout "$TIMEOUT")

${RUN[@]+"${RUN[@]}"} "$CODEX" exec \
  -m "$MODEL" \
  -s read-only \
  --ephemeral \
  --skip-git-repo-check \
  -C "$DIR" \
  --output-schema "$HERE/veredito.schema.json" \
  -o "$TMP/out.json" \
  - < "$TMP/prompt.md" > "$TMP/log" 2>&1
STATUS=$?

if [ "$STATUS" -eq 124 ]; then unavailable "tempo-limite de ${TIMEOUT}s"; fi
if [ "$STATUS" -ne 0 ]; then
  if grep -qiE 'quota|rate.?limit|usage limit|429' "$TMP/log"; then unavailable "sem cota no Codex"; fi
  if grep -qiE 'not logged in|unauthori[sz]ed|401|login' "$TMP/log"; then unavailable "Codex sem login"; fi
  unavailable "codex exec saiu com $STATUS: $(tail -n 3 "$TMP/log" | tr '\n' ' ')"
fi

[ -s "$TMP/out.json" ] || unavailable "Codex não devolveu resposta"

# Pick an interpreter that actually runs: on Windows `python3` may be the
# Microsoft Store stub, which is on PATH but only prints an error.
PY=""
for p in python3 python py; do
  if command -v "$p" >/dev/null 2>&1 && "$p" -c 'import sys' >/dev/null 2>&1; then PY="$p"; break; fi
done
if [ -n "$PY" ]; then
  "$PY" - "$TMP/out.json" <<'EOF' || unavailable "resposta do Codex não é um veredito válido"
import json, sys
with open(sys.argv[1], encoding="utf-8") as f:
    d = json.load(f)
assert d.get("verdict") in ("APROVADO", "APROVADO_COM_RESSALVAS", "REPROVADO")
for k in ("criteria", "issues", "checked"):
    assert isinstance(d.get(k), list), k
assert isinstance(d.get("summary"), str)
EOF
  "$PY" -c 'import json,sys; sys.exit(not any(isinstance(c, str) and c.strip() for c in json.load(open(sys.argv[1], encoding="utf-8"))["checked"]))' "$TMP/out.json" \
    || unavailable "respondeu sem conferir nenhum arquivo ou comando"
else
  echo "codex-julgar: aviso: sem Python funcional; JSON não validado (só --output-schema)" >&2
fi

cat "$TMP/out.json"
