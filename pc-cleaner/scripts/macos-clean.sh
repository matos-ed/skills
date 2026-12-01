#!/usr/bin/env bash
# pc-cleaner — macOS tier A cleanup + size report for tiers B and C.
#
# Dry run by default: prints what it would do and deletes nothing.
#   macos-clean.sh            dry run
#   macos-clean.sh --apply    run tier A cleanups
#
# Env:
#   PC_CLEANER_LOG                 log file (default ~/pc-cleaner.log)
#   PC_CLEANER_DOCKER_AGE_HOURS    docker prune age filter, by creation time (default 336 = 14 days)

set -u

APPLY=0
[ "${1:-}" = "--apply" ] && APPLY=1

LOG="${PC_CLEANER_LOG:-$HOME/pc-cleaner.log}"
DOCKER_AGE="${PC_CLEANER_DOCKER_AGE_HOURS:-336}"
DATA_VOLUME="/System/Volumes/Data"

# launchd starts with a minimal PATH; add the usual tool locations.
export PATH="/opt/homebrew/bin:/usr/local/bin:$PATH"
for d in "$HOME"/.nvm/versions/node/*/bin "$HOME"/.rbenv/shims "$HOME"/.asdf/shims; do
  [ -d "$d" ] && PATH="$d:$PATH"
done
export PATH

log() { printf '%s\n' "$*" | tee -a "$LOG"; }
free_space() { df -h "$DATA_VOLUME" | awk 'NR==2 {print $4}'; }
size_of() { [ -e "$1" ] && du -sk "$1" 2>/dev/null | awk '{printf "%.1f GB", $1/1048576}' || echo "absent"; }

step() {
  # step "<label>" <command...> — runs only with --apply and only if the tool exists
  local label="$1"; shift
  if ! command -v "$1" >/dev/null 2>&1; then
    log "  skip   $label (not installed)"
    return
  fi
  if [ "$APPLY" -eq 1 ]; then
    if "$@" >/dev/null 2>&1; then log "  done   $label"; else log "  FAILED $label"; fi
  else
    log "  would  $label"
  fi
}

docker_alive() {
  command -v docker >/dev/null 2>&1 || return 1
  docker info >/dev/null 2>&1 &
  local pid=$! i=0
  while kill -0 "$pid" 2>/dev/null; do
    [ "$i" -ge 20 ] && { kill "$pid" 2>/dev/null; return 1; }
    sleep 1; i=$((i + 1))
  done
  wait "$pid"
}

mode="dry run"; [ "$APPLY" -eq 1 ] && mode="apply"
log ""
log "== pc-cleaner $(date '+%d/%m/%Y %H:%M') ($mode) =="
log "free before: $(free_space)"

log "tier A"
step "yarn cache"          yarn cache clean
step "npm cache"           npm cache clean --force
if [ "$APPLY" -eq 1 ]; then
  rm -rf "$HOME/.npm/_npx" && log "  done   npx temp packages"
  rm -rf "$HOME"/Library/Developer/Xcode/DerivedData/* 2>/dev/null && log "  done   Xcode DerivedData"
else
  log "  would  npx temp packages ($(size_of "$HOME/.npm/_npx"))"
  log "  would  Xcode DerivedData ($(size_of "$HOME/Library/Developer/Xcode/DerivedData"))"
fi
step "CocoaPods cache"     pod cache clean --all
step "unavailable simulators" xcrun simctl delete unavailable

if docker_alive; then
  step "docker containers older than ${DOCKER_AGE}h" docker container prune -f --filter "until=${DOCKER_AGE}h"
  step "docker images older than ${DOCKER_AGE}h"     docker image prune -a -f --filter "until=${DOCKER_AGE}h"
  step "docker build cache older than ${DOCKER_AGE}h" docker builder prune -f --filter "until=${DOCKER_AGE}h"
else
  log "  skip   docker (not installed or daemon not answering)"
fi

log "report only — tiers B and C, nothing below is deleted"
log "  Android system-images: $(size_of "$HOME/Library/Android/sdk/system-images")"
log "  Android NDK:           $(size_of "$HOME/Library/Android/sdk/ndk")"
log "  Xcode Archives:        $(size_of "$HOME/Library/Developer/Xcode/Archives")"
log "  Simulator devices:     $(size_of "$HOME/Library/Developer/CoreSimulator/Devices")"
log "  Downloads:             $(size_of "$HOME/Downloads")"
if command -v xcrun >/dev/null 2>&1; then
  log "  Simulator runtimes:    $(xcrun simctl runtime list 2>/dev/null | awk '/Total Disk Images/ {print $4, $5}')"
fi
if docker_alive; then
  log "  Docker unused volumes: $(docker volume ls -q -f dangling=true | wc -l | tr -d ' ') (never auto-deleted)"
fi

log "free after:  $(free_space)"
