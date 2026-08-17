#!/usr/bin/env bash
# Qdrant, run as a native binary rather than in Docker.
#
#   bash scripts/qdrant.sh start     # start it if it is not already up
#   bash scripts/qdrant.sh stop
#   bash scripts/qdrant.sh status
#   bash scripts/qdrant.sh ensure    # start only if it is not answering; safe to repeat
#
# Docker is what docker-compose.yml and `make services` use, and it is what the
# TaskedIn server will use. It is not what an unattended overnight queue on this
# machine should depend on: Docker Desktop puts Qdrant inside a virtual machine that
# claims several gigabytes of a sixteen gigabyte machine and has to be babysat, and on
# this mini the VM failed to boot at all. The native binary is the same Qdrant, same
# port, same storage format, with no VM in front of it.
#
# Nothing about the project's configuration changes: config.yaml still points at
# http://localhost:6333 and the code cannot tell the difference.

set -u
cd "$(dirname "$0")/.." || exit 1

BINARY="${QDRANT_BINARY:-$HOME/qdrant-native/qdrant}"
STORAGE="${QDRANT_STORAGE:-$PWD/qdrant_storage}"
SNAPSHOTS="${QDRANT_SNAPSHOTS:-$PWD/qdrant_storage/snapshots}"
LOG="${QDRANT_LOG:-$PWD/logs/qdrant.log}"
PIDFILE="$PWD/logs/qdrant.pid"
URL="http://localhost:6333"

responding() { curl -sf -m 5 "$URL/readyz" >/dev/null 2>&1; }

AGENT="$HOME/Library/LaunchAgents/com.taskedin.qdrant.plist"

start() {
  if responding; then
    echo "Qdrant is already up at $URL"
    return 0
  fi

  # When launchd owns Qdrant, ask launchd. Starting a second copy here would race the
  # one launchd is already spawning, and whichever loses the bind on 6333 exits with
  # EX_CONFIG — which reads as a configuration error rather than as two processes
  # wanting the same port.
  if [ -f "$AGENT" ]; then
    launchctl kickstart -k "gui/$(id -u)/com.taskedin.qdrant" 2>/dev/null \
      || launchctl load "$AGENT" 2>/dev/null
    for _ in $(seq 1 60); do
      responding && { echo "Qdrant is up at $URL, started by launchd"; return 0; }
      sleep 1
    done
    echo "launchd did not bring Qdrant up within 60 seconds; see $LOG"
    return 1
  fi

  [ -x "$BINARY" ] || { echo "no Qdrant binary at $BINARY"; return 1; }

  mkdir -p "$STORAGE" "$SNAPSHOTS" logs

  # Every setting is passed as an environment variable so no config file has to be
  # shipped alongside the binary, and so the storage path is the project's own
  # folder rather than wherever the binary happens to be run from.
  QDRANT__STORAGE__STORAGE_PATH="$STORAGE" \
  QDRANT__STORAGE__SNAPSHOTS_PATH="$SNAPSHOTS" \
  QDRANT__SERVICE__HTTP_PORT=6333 \
  QDRANT__SERVICE__GRPC_PORT=6334 \
  QDRANT__TELEMETRY_DISABLED=true \
    nohup "$BINARY" >>"$LOG" 2>&1 &

  echo $! >"$PIDFILE"

  for _ in $(seq 1 60); do
    responding && { echo "Qdrant is up at $URL (pid $(cat "$PIDFILE"), log $LOG)"; return 0; }
    sleep 1
  done

  echo "Qdrant did not come up within 60 seconds; see $LOG"
  tail -20 "$LOG"
  return 1
}

stop() {
  [ -f "$PIDFILE" ] && kill "$(cat "$PIDFILE")" 2>/dev/null
  rm -f "$PIDFILE"
  pkill -f "$BINARY" 2>/dev/null
  echo "Qdrant stopped"
}

status() {
  if responding; then
    echo "up: $(curl -s -m 5 "$URL/collections" | head -c 400)"
  else
    echo "down"
    return 1
  fi
}

case "${1:-status}" in
  start|ensure) start ;;
  stop) stop ;;
  restart) stop; sleep 2; start ;;
  status) status ;;
  *) echo "usage: $0 {start|stop|restart|status|ensure}"; exit 2 ;;
esac
