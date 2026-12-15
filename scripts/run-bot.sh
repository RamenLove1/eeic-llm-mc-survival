#!/usr/bin/env bash
# Run Mindcraft bot(s) against the local Paper server.
#   scripts/run-bot.sh profiles/baseline-luna.json [more profiles...]
# Env:
#   DURATION=<seconds>  stop automatically after this many seconds (default: run until Ctrl-C)
#   INIT_MESSAGE=...    first message sent to the bots
# Logs go to runs/<timestamp>/ (console.log, usage.jsonl).
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
[ $# -ge 1 ] || { echo "usage: $0 <profile.json>..." >&2; exit 1; }

set -a; . "$HOME/.config/eeic-llm/keys.env"; set +a
export NVM_DIR="$HOME/.nvm"; . "$NVM_DIR/nvm.sh"; nvm use 22 >/dev/null

PROFILES=()
for p in "$@"; do PROFILES+=("$(realpath "$p")"); done

RUN_DIR="$ROOT/runs/$(date +%Y%m%d-%H%M%S)"
mkdir -p "$RUN_DIR"
export USAGE_LOG="$RUN_DIR/usage.jsonl"
INIT_MESSAGE="${INIT_MESSAGE:-You are playing Minecraft survival alone. Survive as long as possible and progress: gather wood, craft tools, find food, build shelter before night.}"
export SETTINGS_JSON="$(python3 -I -c 'import json,sys; print(json.dumps({"port":25565,"base_profile":"survival","allow_vision":False,"render_bot_view":True,"init_message":sys.argv[1]}))' "$INIT_MESSAGE")"
printf '%s\n' "$@" > "$RUN_DIR/profiles.txt"
git -C "$ROOT/mindcraft" rev-parse HEAD > "$RUN_DIR/mindcraft_commit.txt"

cd "$ROOT/mindcraft"
echo "run dir: $RUN_DIR"
if [ -n "${DURATION:-}" ]; then
  setsid node main.js --profiles "${PROFILES[@]}" > "$RUN_DIR/console.log" 2>&1 &
  PID=$!
  trap 'kill -INT -- -$PID 2>/dev/null || true' INT TERM
  sleep "$DURATION" || true
  kill -INT -- -"$PID" 2>/dev/null || true; sleep 5; kill -KILL -- -"$PID" 2>/dev/null || true
  wait "$PID" 2>/dev/null || true
  echo "stopped after ${DURATION}s"
else
  node main.js --profiles "${PROFILES[@]}" 2>&1 | tee "$RUN_DIR/console.log"
fi
