#!/usr/bin/env bash
# Run Mindcraft bot(s) against the development server (server/start.sh) for manual checks.
# For measurements use scripts/run-experiment.sh (fresh world per trial, benches, repeats).
#   scripts/run-bot.sh profiles/baseline-luna.json [more profiles...]
# Env:
#   DURATION=<seconds>  stop automatically after this many seconds (default: run until Ctrl-C)
#   BENCH=<name>        take the goal / first message from benches/<name>.json (default: survival-basic).
#                       Only the goal and message are used; the world is the development server's as it is.
# Logs go to runs/<timestamp>/ (meta.json, console.log, usage.jsonl, profiles/, server.properties, *.diff).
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
BENCH_FILE="$ROOT/benches/${BENCH:-survival-basic}.json"
# Common settings live in settings/common.json (shared with the experiment runner); add the port, goal and first message.
export SETTINGS_JSON="$(python3 -I -c 'import json,sys; s=json.load(open(sys.argv[1])); b=json.load(open(sys.argv[2])); s.pop("_comment",None); s.update(port=25565, init_message=b.get("init_message",""), init_goal=b.get("goal","")); print(json.dumps(s))' "$ROOT/settings/common.json" "$BENCH_FILE")"
# Record the exact conditions: commits and uncommitted changes of both repos, profiles, settings,
# runtime versions, server config checksums (see scripts/snapshot_run.py).
python3 -I "$ROOT/scripts/snapshot_run.py" "$ROOT" "$RUN_DIR" "${PROFILES[@]}"

# Mindcraft gets each profile merged with settings/common-profile.json (kept in the run dir)
MERGED=()
for p in "${PROFILES[@]}"; do
  out="$RUN_DIR/merged/$(basename "$p")"
  python3 -I "$ROOT/scripts/merge_profile.py" "$p" "$out"
  MERGED+=("$out")
done

cd "$ROOT/mindcraft"
# Mindcraft restarts a bot that died with its memory.json: start without one, so no earlier run carries over
# (and without the fine-work and checked-action pictures of an earlier run)
rm -f "$ROOT"/mindcraft/bots/*/memory.json
rm -rf "$ROOT"/mindcraft/bots/*/fine_work "$ROOT"/mindcraft/bots/*/checked
echo "run dir: $RUN_DIR"
if [ -n "${DURATION:-}" ]; then
  setsid node main.js --profiles "${MERGED[@]}" > "$RUN_DIR/console.log" 2>&1 &
  PID=$!
  trap 'kill -INT -- -$PID 2>/dev/null || true' INT TERM
  sleep "$DURATION" || true
  kill -INT -- -"$PID" 2>/dev/null || true; sleep 5; kill -KILL -- -"$PID" 2>/dev/null || true
  wait "$PID" 2>/dev/null || true
  echo "stopped after ${DURATION}s"
else
  node main.js --profiles "${MERGED[@]}" 2>&1 | tee "$RUN_DIR/console.log"
fi
