#!/usr/bin/env bash
# Install mindcraft's dependencies at exactly the versions recorded in deps/mindcraft-package-lock.json.
# (Upstream does not commit package-lock.json, so a plain `npm install` may pick newer versions.)
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
export NVM_DIR="$HOME/.nvm"; . "$NVM_DIR/nvm.sh"; nvm use 22 >/dev/null
cp "$ROOT/deps/mindcraft-package-lock.json" "$ROOT/mindcraft/package-lock.json"
cd "$ROOT/mindcraft"
npm ci
