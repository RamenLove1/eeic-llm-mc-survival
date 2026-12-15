#!/usr/bin/env bash
# Start the Paper server in the background. Console input is read from console.in,
# output goes to logs/console.out. Send commands with ./cmd.sh "<command>".
cd "$(dirname "$0")"
mkdir -p logs
: > console.in
nohup bash -c 'tail -n0 -f console.in | exec java -Xms2G -Xmx6G -jar paper-1.21.6-48.jar --nogui' > logs/console.out 2>&1 &
echo $! > server.pid
echo "started (pid $(cat server.pid)); waiting for Done..."
# Paper rewrites the timestamp comment at the top of server.properties on every start. If that comment is
# the only difference from the committed file, restore it so the repo does not look modified. Real setting
# changes are left alone (and are recorded by scripts/snapshot_run.py).
restore_properties_timestamp() {
  git diff --quiet -- server.properties 2>/dev/null && return
  git diff --quiet -I '^#' -- server.properties 2>/dev/null && git checkout -q -- server.properties
}
for i in $(seq 1 180); do grep -q 'Done (' logs/console.out 2>/dev/null && { grep 'Done (' logs/console.out | tail -1; restore_properties_timestamp; exit 0; }; sleep 1; done
echo "not ready after 180s; see logs/console.out"; exit 1
