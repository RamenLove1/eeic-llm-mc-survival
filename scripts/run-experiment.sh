#!/usr/bin/env bash
# Run an experiment plan (benches x profiles x repeats, each trial on a fresh world).
#   scripts/run-experiment.sh experiments/baseline.json
#   scripts/run-experiment.sh --bench smoke --profile baseline-luna --repeats 1 --allow-dirty
# Results: runs/<plan>-<time>/ (per-trial folders + summary.md / summary.csv / summary.json).
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
set -a; . "$HOME/.config/eeic-llm/keys.env"; set +a
export NVM_DIR="$HOME/.nvm"; . "$NVM_DIR/nvm.sh"; nvm use 22 >/dev/null
exec python3 -I "$ROOT/scripts/run_experiment.py" "$@"
