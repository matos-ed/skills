#!/bin/sh
# project-setup v0.4.0
# Claude Code PreToolUse hook when node is not on PATH (the command in settings.json calls node
# itself when it is): finds node and runs ../recall.mjs, which reads the hook input from stdin. It
# always exits 0 and keeps stderr quiet: exit code 2 would block the edit, and an old or broken node
# must not be noise on every edit.
# No dirname/pwd subshells: each process costs tens of milliseconds on Windows, at every edit.
case $0 in */*) HOOKS=${0%/*} ;; *) HOOKS=. ;; esac
[ -f "$HOOKS/find-node.sh" ] || exit 0
. "$HOOKS/find-node.sh" 2>/dev/null
[ -n "$NODE" ] || exit 0
"$NODE" "$HOOKS/../recall.mjs" 2>/dev/null
exit 0
