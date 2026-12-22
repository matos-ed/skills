# project-setup v0.3.0
# Sourced (not executed) by hooks/commit-msg and bin/brain. Sets NODE to a node binary even when
# node is not on PATH (Git Bash on Windows with nvm-windows, GUI git clients). Order: PATH,
# $NVM_SYMLINK, the newest version in $NVM_HOME or %LOCALAPPDATA%\nvm, nvm on macOS/Linux,
# Homebrew, /usr/local. NODE stays empty when none is found.

ps_to_unix() {
  if command -v cygpath >/dev/null 2>&1; then cygpath -u "$1"; else printf '%s\n' "$1"; fi
}

ps_newest() { # ps_newest <versions dir> <executable inside each version>
  [ -d "$1" ] || return 1
  # Each numeric key carries its own `r`: the global -r does not apply to keys with modifiers.
  for v in $(ls -1 "$1" 2>/dev/null | grep '^v[0-9]' | sort -t. -k1.2,1nr -k2,2nr -k3,3nr); do
    if [ -x "$1/$v/$2" ]; then printf '%s\n' "$1/$v/$2"; return 0; fi
  done
  return 1
}

ps_find_node() {
  command -v node 2>/dev/null && return 0
  command -v node.exe 2>/dev/null && return 0
  if [ -n "$NVM_SYMLINK" ]; then
    s=$(ps_to_unix "$NVM_SYMLINK")
    [ -x "$s/node.exe" ] && { printf '%s\n' "$s/node.exe"; return 0; }
  fi
  [ -n "$NVM_HOME" ] && ps_newest "$(ps_to_unix "$NVM_HOME")" node.exe && return 0
  [ -n "$LOCALAPPDATA" ] && ps_newest "$(ps_to_unix "$LOCALAPPDATA")/nvm" node.exe && return 0
  ps_newest "$HOME/AppData/Local/nvm" node.exe && return 0
  ps_newest "${NVM_DIR:-$HOME/.nvm}/versions/node" bin/node && return 0
  for c in /opt/homebrew/bin/node /usr/local/bin/node; do
    [ -x "$c" ] && { printf '%s\n' "$c"; return 0; }
  done
  return 1
}

NODE=$(ps_find_node | head -n 1)
