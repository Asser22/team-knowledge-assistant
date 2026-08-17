#!/usr/bin/env bash
# Hands Qdrant and the overnight queue to launchd, so neither depends on the shell
# that started it.
#
#   bash scripts/install_services.sh          # install and start both
#   bash scripts/install_services.sh remove   # take both off again
#   bash scripts/install_services.sh status
#
# Why this exists. `nohup ... &` is not enough for work that has to run for hours.
# nohup only ignores a hangup; it does not survive the process group being killed,
# and a background job started from a terminal, an editor, or an agent session dies
# with whatever started it. That happened here twice in one night: Qdrant was serving
# queries normally and then stopped mid-run with nothing in its log, because the
# session that spawned it had gone away.
#
# Under launchd both are owned by the system instead:
#
#   com.taskedin.qdrant           KeepAlive — restarted whenever it stops, including
#                                 at boot, so the queue never loses its index service
#   com.taskedin.overnight-resume RunAtLoad — runs `overnight.sh --resume` once, which
#                                 continues from logs/last-completed-step.txt and does
#                                 nothing at all once the queue has finished
#   com.taskedin.phase2           RunAtLoad — runs `phase2.sh`, which sleeps until
#                                 queue one writes logs/queue-finished.txt and then
#                                 applies the fixes and runs the second set of
#                                 experiments. Armed early on purpose: the handover
#                                 costs a minute rather than however long it takes
#                                 somebody to notice the first queue ended.
#
# Neither queue is KeepAlive. A step that fails for a real reason must not be restarted
# in a loop, which would spend the night repeating it.

set -u
cd "$(dirname "$0")/.." || exit 1

PROJECT=$PWD
AGENTS="$HOME/Library/LaunchAgents"
QDRANT_LABEL=com.taskedin.qdrant
QUEUE_LABEL=com.taskedin.overnight-resume
PHASE2_LABEL=com.taskedin.phase2
QDRANT_BINARY="${QDRANT_BINARY:-$HOME/qdrant-native/qdrant}"

# launchd cannot write into ~/Desktop: it is TCC protected, and an agent whose
# StandardOutPath lands there dies with EX_CONFIG before it execs anything, with
# nothing in any log to say why. The services' own logs stay in the project; only
# the launchd capture files live somewhere launchd is allowed to write.
LAUNCHD_LOGS="$HOME/Library/Logs"

case "${1:-install}" in
  remove)
    for label in "$QDRANT_LABEL" "$QUEUE_LABEL" "$PHASE2_LABEL"; do
      launchctl unload "$AGENTS/$label.plist" 2>/dev/null
      rm -f "$AGENTS/$label.plist"
      echo "removed $label"
    done
    exit 0
    ;;
  status)
    launchctl list | grep -E "taskedin" || echo "neither agent is loaded"
    printf 'qdrant: '; curl -sf -m 5 http://localhost:6333/readyz >/dev/null && echo up || echo down
    printf 'queue:  '; pgrep -qf "overnight.sh" && echo running || echo "not running"
    exit 0
    ;;
esac

mkdir -p "$AGENTS" logs "$LAUNCHD_LOGS"

# ---------------------------------------------------------------- Qdrant
cat >"$AGENTS/$QDRANT_LABEL.plist" <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN"
  "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key><string>$QDRANT_LABEL</string>
  <key>ProgramArguments</key>
  <array><string>$QDRANT_BINARY</string></array>
  <key>WorkingDirectory</key><string>$PROJECT</string>
  <key>EnvironmentVariables</key>
  <dict>
    <key>QDRANT__STORAGE__STORAGE_PATH</key><string>$PROJECT/qdrant_storage</string>
    <key>QDRANT__STORAGE__SNAPSHOTS_PATH</key><string>$PROJECT/qdrant_storage/snapshots</string>
    <key>QDRANT__SERVICE__HTTP_PORT</key><string>6333</string>
    <key>QDRANT__SERVICE__GRPC_PORT</key><string>6334</string>
    <key>QDRANT__TELEMETRY_DISABLED</key><string>true</string>
  </dict>
  <key>RunAtLoad</key><true/>
  <key>KeepAlive</key><true/>
  <key>StandardOutPath</key><string>$LAUNCHD_LOGS/taskedin-qdrant.log</string>
  <key>StandardErrorPath</key><string>$LAUNCHD_LOGS/taskedin-qdrant.err</string>
</dict>
</plist>
PLIST

# ---------------------------------------------------------------- the queue
cat >"$AGENTS/$QUEUE_LABEL.plist" <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN"
  "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key><string>$QUEUE_LABEL</string>
  <key>ProgramArguments</key>
  <array>
    <string>/usr/bin/caffeinate</string>
    <string>-dimsu</string>
    <string>/bin/bash</string>
    <string>$PROJECT/scripts/overnight.sh</string>
    <string>--resume</string>
  </array>
  <key>WorkingDirectory</key><string>$PROJECT</string>
  <key>RunAtLoad</key><true/>
  <key>KeepAlive</key><false/>
  <key>StandardOutPath</key><string>$LAUNCHD_LOGS/taskedin-queue.log</string>
  <key>StandardErrorPath</key><string>$LAUNCHD_LOGS/taskedin-queue.err</string>
</dict>
</plist>
PLIST

# Qdrant first: the queue's first step will look for it.
launchctl unload "$AGENTS/$QDRANT_LABEL.plist" 2>/dev/null
launchctl load "$AGENTS/$QDRANT_LABEL.plist"
for _ in $(seq 1 60); do
  curl -sf -m 5 http://localhost:6333/readyz >/dev/null && break
  sleep 1
done
printf 'qdrant: '; curl -sf -m 5 http://localhost:6333/readyz >/dev/null && echo "up, owned by launchd" || echo "DID NOT START"

launchctl unload "$AGENTS/$QUEUE_LABEL.plist" 2>/dev/null
launchctl load "$AGENTS/$QUEUE_LABEL.plist"
echo "queue:  loaded, resuming from step $(( $(cat logs/last-completed-step.txt 2>/dev/null || echo 0) + 1 ))"

# ---------------------------------------------------------------- phase 2
cat >"$AGENTS/$PHASE2_LABEL.plist" <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN"
  "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key><string>$PHASE2_LABEL</string>
  <key>ProgramArguments</key>
  <array>
    <string>/usr/bin/caffeinate</string>
    <string>-dimsu</string>
    <string>/bin/bash</string>
    <string>$PROJECT/scripts/phase2.sh</string>
  </array>
  <key>WorkingDirectory</key><string>$PROJECT</string>
  <key>RunAtLoad</key><true/>
  <key>KeepAlive</key><false/>
  <key>StandardOutPath</key><string>$LAUNCHD_LOGS/taskedin-phase2.log</string>
  <key>StandardErrorPath</key><string>$LAUNCHD_LOGS/taskedin-phase2.err</string>
</dict>
</plist>
PLIST

launchctl unload "$AGENTS/$PHASE2_LABEL.plist" 2>/dev/null
launchctl load "$AGENTS/$PHASE2_LABEL.plist"
echo "phase2: loaded, waiting for queue one to write logs/queue-finished.txt"

echo
echo "Both now survive this shell, this editor, and a reboot."
echo "  bash scripts/install_services.sh status"
echo "  bash scripts/install_services.sh remove"
