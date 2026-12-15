#!/usr/bin/env bash
cd "$(dirname "$0")"
./cmd.sh stop
for i in $(seq 1 60); do pgrep -f 'paper-1.21.6-48.jar' >/dev/null || { echo stopped; pkill -f 'tail -n0 -f console.in' 2>/dev/null; exit 0; }; sleep 1; done
echo "still running after 60s"
