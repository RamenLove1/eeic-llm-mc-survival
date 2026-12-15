"""Extract one trial's metrics from what the game and the bot recorded (called by run_experiment.py).

Sources, in order of trust:
  server/world/stats/*.json         vanilla statistics (deaths, kills, damage, crafted, mined, ...)
  server/world/advancements/*.json  vanilla advancements with the time each was earned
  server/logs/latest.log            death messages with their time
  usage.jsonl                       tokens per model call (mindcraft's gpt.js, USAGE_LOG)
  console.log                       commands the bot ran

usage (standalone): python3 -I collect_metrics.py <trial_dir> <bench.json> <join_time_iso>
"""
import json
import re
import statistics
import sys
from datetime import datetime, timedelta
from pathlib import Path

BOT = 'andy'
NOT_DEATH = re.compile(r'^(joined the game|left the game|lost connection|has made the advancement|'
                       r'has completed the challenge|has reached the goal|issued server command)')


def _one_json(folder):
    files = sorted(Path(folder).glob('*.json'))
    return json.loads(files[0].read_text()) if files else {}


def _seconds_since(join, when):
    return round((when - join).total_seconds(), 1)


def milestone_status(m, stats, adv, join):
    """reached / time (seconds after the bot joined; None when the source has no time)."""
    if 'stat' in m:
        cat = stats.get(m['stat']['type'], {})
        n = sum(v for k, v in cat.items() if re.search(m['stat']['match'], k))
        return {'reached': n >= m['stat'].get('min', 1), 't_s': None}
    if 'advancement' in m:
        ids = [m['advancement']]
    else:
        ids = [k for k in adv if re.search(m['advancement_match'], k)]
    times = []
    for i in ids:
        a = adv.get(i)
        if isinstance(a, dict) and a.get('done'):
            times += [datetime.strptime(t, '%Y-%m-%d %H:%M:%S %z') for t in a['criteria'].values()]
    if not times:
        return {'reached': False, 't_s': None}
    return {'reached': True, 't_s': _seconds_since(join, min(times))}


def death_events(log_path, join):
    events = []
    if not log_path.exists():
        return events
    pat = re.compile(r'^\[(\d\d:\d\d:\d\d)\] \[Server thread/INFO\]: ' + BOT + r' (.+)$')
    for line in log_path.read_text(errors='replace').splitlines():
        m = pat.match(line)
        if not m or NOT_DEATH.match(m.group(2)):
            continue
        t = datetime.combine(join.date(), datetime.strptime(m.group(1), '%H:%M:%S').time(), join.tzinfo)
        if t < join - timedelta(hours=1):  # the log crossed midnight
            t += timedelta(days=1)
        events.append({'t_s': _seconds_since(join, t), 'message': f'{BOT} {m.group(2)}'})
    return events


def items_obtained(adv, join, namespace='eeic_items'):
    """Distinct items obtained, from the hidden per-item advancements (scripts/items_datapack.py)."""
    got = []
    for key, a in adv.items():
        if key.startswith(namespace + ':') and isinstance(a, dict) and a.get('done'):
            t = min(datetime.strptime(v, '%Y-%m-%d %H:%M:%S %z') for v in a['criteria'].values())
            got.append((_seconds_since(join, t), key.split(':', 1)[1]))
    got.sort()
    return {'count': len(got), 'timeline': [{'t_s': t, 'item': n} for t, n in got]}


def token_usage(path):
    rows = [json.loads(l) for l in path.read_text().splitlines() if l.strip()] if path.exists() else []
    if not rows:
        return {'calls': 0}
    tot = {k: sum(r.get(k) or 0 for r in rows) for k in ('prompt', 'cached', 'completion', 'reasoning')}
    return {'calls': len(rows), **tot, 'total': tot['prompt'] + tot['completion'],
            'latency_median_ms': statistics.median(r['ms'] for r in rows),
            'models': sorted({r.get('served_model') or r['model'] for r in rows})}


def bot_activity(path):
    text = path.read_text(errors='replace') if path.exists() else ''
    cmds = re.findall(r'^executing command: (!\w+)', text, re.M)
    return {'commands': len(cmds),
            'commands_by_name': {c: cmds.count(c) for c in sorted(set(cmds))},
            'lookAt': cmds.count('!lookAt'),
            'api_errors': text.count('My brain disconnected') + text.count('Vision request failed'),
            # self-prompting (autonomous mode) stops after 3 replies without a command
            'self_prompt_started': text.count('Self-prompting started.'),
            'self_prompt_gave_up': text.count('Stopping auto-prompting.')}


def collect(trial_dir, bench, join, stopped=None):
    trial_dir = Path(trial_dir)
    world = trial_dir / 'server' / 'world'
    stats = _one_json(world / 'stats').get('stats', {})
    adv = _one_json(world / 'advancements')
    custom = stats.get('minecraft:custom', {})

    deaths = death_events(trial_dir / 'server' / 'logs' / 'latest.log', join)
    milestones = {m['id']: milestone_status(m, stats, adv, join) for m in bench['milestones']}
    reached = [i for i, m in enumerate(bench['milestones']) if milestones[m['id']]['reached']]
    return {
        'elapsed_s': _seconds_since(join, stopped) if stopped else None,
        'deaths': custom.get('minecraft:deaths', 0),
        'first_death_s': deaths[0]['t_s'] if deaths else None,
        'death_events': deaths,
        'milestones': milestones,
        'milestones_reached': len(reached),
        'furthest_milestone': bench['milestones'][max(reached)]['id'] if reached else None,
        'stats': {
            'mob_kills': custom.get('minecraft:mob_kills', 0),
            'damage_taken': custom.get('minecraft:damage_taken', 0) / 10,  # stored in tenths of a heart point
            'distance_walked_m': custom.get('minecraft:walk_one_cm', 0) / 100,
            'blocks_mined': sum(stats.get('minecraft:mined', {}).values()),
            'items_crafted': sum(stats.get('minecraft:crafted', {}).values()),
        },
        'items': items_obtained(adv, join) if bench.get('score', {}).get('type') == 'distinct_items' else None,
        'tokens': token_usage(trial_dir / 'usage.jsonl'),
        'bot': bot_activity(trial_dir / 'console.log'),
    }


if __name__ == '__main__':
    d, b, j = sys.argv[1:4]
    print(json.dumps(collect(d, json.loads(Path(b).read_text()), datetime.fromisoformat(j)), ensure_ascii=False, indent=2))
