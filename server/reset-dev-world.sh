#!/usr/bin/env bash
# Give the development server a fresh world set up like a bench (for watched or manual runs).
#   server/reset-dev-world.sh [bench-name]      (default: survival-basic)
# The current world is not deleted: it is moved to runs/devworld-backup-<time>/.
# The dev world uses server.properties' seed and difficulty; a warning is printed if the bench asks for others.
# For measurements use scripts/run-experiment.sh instead (its own server and a fresh world per trial).
set -euo pipefail
cd "$(dirname "$0")"
BENCH="../benches/${1:-survival-basic}.json"
[ -f "$BENCH" ] || { echo "no such bench: $BENCH" >&2; exit 1; }

if ss -ltn | grep -q ':25565 '; then ./stop.sh; fi
if [ -d world ]; then
  BACKUP="../runs/devworld-backup-$(date +%Y%m%d-%H%M%S)"
  mkdir -p "$BACKUP"
  mv world world_nether world_the_end "$BACKUP"/ 2>/dev/null || true
  echo "old world moved to ${BACKUP#../}"
fi
./start.sh | tail -1

python3 -I - "$BENCH" <<'PY'
import json, sys, subprocess
b = json.load(open(sys.argv[1])); w = b['world']
props = dict(l.split('=', 1) for l in open('server.properties').read().splitlines() if '=' in l and not l.startswith('#'))
for key, want in (('level-seed', str(w['seed'])), ('difficulty', w['difficulty'])):
    if props.get(key) != want:
        print(f'WARNING: dev server has {key}={props.get(key)}, the bench asks for {want}')
# Paper keeps the rules per dimension
cmds = [f'execute in minecraft:{d} run gamerule {k} {str(v).lower()}' for k, v in w.get('gamerules', {}).items()
        for d in ('overworld', 'the_nether', 'the_end')]
cmds += [f'time set {w["time"]}', f'weather {w["weather"]}']
for c in cmds:
    subprocess.run(['./cmd.sh', c], check=True)
print('applied:', '; '.join(cmds))
if b.get('inventory'):
    print('note: give the starting inventory after the bot joins:', b['inventory'])
PY
