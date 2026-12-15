#!/usr/bin/env bash
# Start the Paper server in the background. Console input is read from console.in,
# output goes to logs/console.out. Send commands with ./cmd.sh "<command>".
cd "$(dirname "$0")"
mkdir -p logs
: > console.in
nohup bash -c 'tail -n0 -f console.in | exec java -Xms2G -Xmx6G -jar paper-1.21.6-48.jar --nogui' > logs/console.out 2>&1 &
echo $! > server.pid
echo "started (pid $(cat server.pid)); waiting for Done..."
for i in $(seq 1 180); do grep -q 'Done (' logs/console.out 2>/dev/null && { grep 'Done (' logs/console.out | tail -1; exit 0; }; sleep 1; done
echo "not ready after 180s; see logs/console.out"; exit 1
