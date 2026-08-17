#!/usr/bin/env bash
# Starts the overnight queue so that nothing short of powering the machine off can
# stop it.
#
#   bash scripts/start_queue.sh            # resume where it left off
#   bash scripts/start_queue.sh --from 9   # start at a particular step
#
# Two things have killed this queue, and neither was a fault in the queue:
#
#   1. `nohup ... &` from a terminal, an editor, or an agent session. nohup ignores a
#      hangup; it does not survive the process group being killed when the session
#      that started it goes away. Qdrant and the queue both died this way, mid-run,
#      with nothing in either log to say why.
#
#   2. A LaunchAgent. launchd is the right owner in principle, and it is what runs
#      Qdrant here, but this project lives under ~/Desktop. That is TCC protected, and
#      a launchd-spawned bash cannot even read the script: "Operation not permitted",
#      exit 126. Granting Full Disk Access to /bin/bash would fix it and needs a
#      person at the machine, which is exactly what an overnight run does not have.
#
# So the queue is detached here instead: a double fork into its own session, which
# inherits this shell's permission to read the project and is no longer in any process
# group that a departing session will kill. Its parent becomes launchd either way.

set -u
cd "$(dirname "$0")/.." || exit 1

if pgrep -qf "scripts/overnight.sh"; then
  echo "the queue is already running (pid $(pgrep -f 'scripts/overnight.sh' | head -1))"
  exit 0
fi

mkdir -p logs

/usr/bin/python3 - "$@" <<'EOF'
"""Double fork so the queue outlives whatever started it.

os.setsid between the two forks makes the child a session leader with no controlling
terminal, so a signal sent to this shell's process group cannot reach it. The second
fork means it is not a session leader either, so it can never reacquire one.
"""
import os
import sys

project = os.getcwd()
args = sys.argv[1:] or ["--resume"]
console = os.path.join(project, "logs", "queue-console.log")

if os.fork() > 0:
    os._exit(0)
os.setsid()
if os.fork() > 0:
    os._exit(0)

with open(os.devnull) as devnull:
    os.dup2(devnull.fileno(), 0)
with open(console, "ab", buffering=0) as out:
    os.dup2(out.fileno(), 1)
    os.dup2(out.fileno(), 2)

# caffeinate holds off sleep for as long as the queue runs and exits with it.
os.execv(
    "/usr/bin/caffeinate",
    ["caffeinate", "-dimsu", "/bin/bash", os.path.join(project, "scripts", "overnight.sh")]
    + args,
)
EOF

sleep 3
if pgrep -qf "scripts/overnight.sh"; then
  pid=$(pgrep -f "scripts/overnight.sh" | head -1)
  echo "queue started, pid $pid, parent $(ps -o ppid= -p "$pid" | tr -d ' ')"
  echo "console: logs/queue-console.log"
  echo "progress: logs/summary.txt"
else
  echo "the queue did not start; see logs/queue-console.log"
  tail -5 logs/queue-console.log 2>/dev/null
  exit 1
fi
