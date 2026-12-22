"""Extract one trial's metrics from what the game and the bot recorded (called by run_experiment.py).

Sources, in order of trust:
  server/world/stats/*.json         vanilla statistics (deaths, kills, damage, crafted, mined, ...)
  server/world/advancements/*.json  vanilla advancements with the time each was earned
  server/logs/latest.log            death messages with their time
  usage.jsonl                       tokens per model call (mindcraft's gpt.js, USAGE_LOG)
  console.log                       commands the bot ran

usage (standalone): python3 -I collect_metrics.py <trial_dir> <bench.json> <join_time_iso>
"""
import hashlib
import gzip
import json
import re
import statistics
import sys
import uuid
from datetime import datetime, timedelta
from pathlib import Path

BOT = 'andy'
NOT_DEATH = re.compile(r'^(joined the game|left the game|lost connection|has made the advancement|'
                       r'has completed the challenge|has reached the goal|issued server command)')


def offline_uuid(name):
    """The UUID an offline-mode server gives a player name (the server runs with online-mode=false)."""
    h = bytearray(hashlib.md5(('OfflinePlayer:' + name).encode()).digest())
    h[6] = h[6] & 0x0f | 0x30
    h[8] = h[8] & 0x3f | 0x80
    return str(uuid.UUID(bytes=bytes(h)))


def _bot_json(folder):
    """The bot's own stats / advancements file. A person watching (--watch) has a file of their own there too."""
    path = Path(folder) / f'{offline_uuid(BOT)}.json'
    return json.loads(path.read_text()) if path.exists() else {}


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


def server_log_lines(log_path):
    """The whole server log. At midnight the server packs latest.log into <date>-<n>.log.gz and starts a new one."""
    packed = sorted(log_path.parent.glob('*.log.gz'),
                    key=lambda p: (p.name[:10], int(p.name[11:].split('.')[0])))
    for p in packed:
        yield from gzip.decompress(p.read_bytes()).decode('utf-8', errors='replace').splitlines()
    if log_path.exists():
        yield from log_path.read_text(errors='replace').splitlines()


def death_events(log_path, join):
    events = []
    pat = re.compile(r'^\[(\d\d:\d\d:\d\d)\] \[Server thread/INFO\]: ' + BOT + r' (.+)$')
    last = None  # lines have a time but no date: a clock that jumps back means the next day
    for line in server_log_lines(log_path):
        clock = re.match(r'^\[(\d\d:\d\d:\d\d)\]', line)
        if not clock:
            continue
        clock = datetime.strptime(clock.group(1), '%H:%M:%S').time()
        if last is None:
            t = datetime.combine(join.date(), clock, join.tzinfo)
            if t > join + timedelta(hours=1):  # the server started before midnight, the bot joined after it
                t -= timedelta(days=1)
        else:
            t = datetime.combine(last.date(), clock, join.tzinfo)
            if t < last - timedelta(hours=1):
                t += timedelta(days=1)
        last = t
        m = pat.match(line)
        if not m or NOT_DEATH.match(m.group(2)):
            continue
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
    # calls to other APIs than the course's (api: 'gemini', the fast hand of fine work) are not in the course's budget:
    # counted on their own, under 'other_apis'
    other = {}
    for r in [r for r in rows if r.get('api')]:
        o = other.setdefault(r['api'], {'calls': 0, 'prompt': 0, 'latency_median_ms': None, '_ms': []})
        o['calls'] += 1
        o['prompt'] += r.get('prompt') or 0
        o['_ms'].append(r['ms'])
    for o in other.values():
        o['latency_median_ms'] = statistics.median(o.pop('_ms'))
    rows = [r for r in rows if not r.get('api')]
    if not rows:
        return {'calls': 0, **({'other_apis': other} if other else {})}
    tot = {k: sum(r.get(k) or 0 for r in rows) for k in ('prompt', 'cached', 'completion', 'reasoning')}
    # role: what the call was for, when it was not the bot playing (e.g. 'planner', 'planner-side'); 'main' otherwise
    by_role = {}
    for r in rows:
        b = by_role.setdefault(r.get('role') or 'main', {'calls': 0, 'prompt': 0, 'cached': 0, 'completion': 0,
                                                         'reasoning': 0})
        b['calls'] += 1
        for k in ('prompt', 'cached', 'completion', 'reasoning'):
            b[k] += r.get(k) or 0
    for b in by_role.values():
        b['total'] = b['prompt'] + b['completion']
    return {'calls': len(rows), **tot, 'total': tot['prompt'] + tot['completion'],
            'latency_median_ms': statistics.median(r['ms'] for r in rows),
            'models': sorted({r.get('served_model') or r['model'] for r in rows}),
            'by_role': by_role, **({'other_apis': other} if other else {})}


def bot_activity(path):
    text = path.read_text(errors='replace') if path.exists() else ''
    cmds = re.findall(r'^executing command: (!\w+)', text, re.M)
    # commands the planner ran on the bot (planner.js prints a line before each) are not the bot's own
    for name, marker in (('!goal', r'^\[planner\] subgoal \d+: '), ('!stop', r'^\[planner\] stopping the current action'),
                         ('!endGoal', r'^Planner declared the overall goal complete\.')):
        for _ in re.findall(marker, text, re.M):
            if name in cmds:
                cmds.remove(name)
    # reflexes (Mindcraft's modes) that acted on their own, without the LLM deciding: modes.js prints this line
    # after each one, whether it finished or was interrupted
    modes = re.findall(r'^Mode (\w+) finished executing', text, re.M)
    return {'commands': len(cmds),
            'commands_by_name': {c: cmds.count(c) for c in sorted(set(cmds))},
            'lookAt': cmds.count('!lookAt'),
            'api_errors': text.count('My brain disconnected') + text.count('Vision request failed'),
            # self-prompting (autonomous mode) stops after 3 replies without a command
            'self_prompt_started': text.count('Self-prompting started.'),
            'self_prompt_gave_up': text.count('Stopping auto-prompting.'),
            # the bot's process died and Mindcraft started it again (with this trial's memory)
            'agent_restarts': text.count('Restarting agent...'),
            'mode_runs': len(modes),
            'mode_runs_by_name': {m: modes.count(m) for m in sorted(set(modes))}}


def fine_work_activity(path):
    """Fine-work sessions (mindcraft src/agent/fine_work.js prints '[fine] ...'). None if the bot never entered it."""
    text = path.read_text(errors='replace') if path.exists() else ''
    ends = re.findall(r'^\[fine\] session \d+ end \(([\w ]+)\) after (\d+) actions, (\d+) s$', text, re.M)
    starts = re.findall(r'^\[fine\] session \d+ start: ', text, re.M)
    if not starts:
        return None
    hows = [h for h, _, _ in ends]
    return {'sessions': len(starts),
            'ended_by': {h: hows.count(h) for h in sorted(set(hows))},
            'actions': sum(int(n) for _, n, _ in ends),
            'seconds': sum(int(t) for _, _, t in ends),
            'unreadable_steps': len(re.findall(r'^\[fine\] step \d+: unreadable', text, re.M))}


def checked_activity(path):
    """Checked actions (mindcraft src/agent/checked_actions.js prints '[checked] ...'). None if the bot never used one."""
    text = path.read_text(errors='replace') if path.exists() else ''
    # rightClickAt and breakAt, and the checks on Mindcraft's own useOn, placeHere and fillBlocks
    calls = re.findall(r'^\[checked\] \d+ (rightClickAt|breakAt|useOn|placeHere|fillBlocks) ', text, re.M)
    if not calls:
        return None
    ends = re.findall(r'^\[checked\] \d+ end \((\w+)\) after (\d+) s', text, re.M)
    hows = [h for h, _ in ends]
    return {'calls': len(calls),
            'calls_by_command': {c: calls.count(c) for c in sorted(set(calls))},
            # done: checked and done; stopped: the check said no; refused: not tried (no place to click from, ...);
            # failed: the check call itself failed; interrupted: stopped from outside (a reflex, the planner)
            'ended_by': {h: hows.count(h) for h in sorted(set(hows))},
            'seconds': sum(int(t) for _, t in ends),
            'after_not_as_intended': len(re.findall(r'^\[checked\] \d+ after: NOT as intended', text, re.M)),
            'unreadable_checks': len(re.findall(r'^\[checked\] \d+: unreadable check reply', text, re.M))}


def planner_activity(path):
    """What the planner did (mindcraft src/agent/planner.js prints '[planner] ...'). None without a planner."""
    text = path.read_text(errors='replace') if path.exists() else ''
    if '[planner]' not in text:
        return None
    calls = re.findall(r'^\[planner\] call \d+: (\w+)$', text, re.M)
    times = [int(t) for t in re.findall(r'^\[planner\] call \d+ answered in (\d+) ms', text, re.M)]
    return {'calls': len(calls),
            'calls_by_event': {c: calls.count(c) for c in sorted(set(calls))},
            'latency_median_ms': statistics.median(times) if times else None,
            'subgoals': len(re.findall(r'^\[planner\] subgoal \d+: ', text, re.M)),
            'interrupts': text.count('[planner] stopping the current action'),
            'unreadable_responses': len(re.findall(r'^\[planner\] call \d+ answered in \d+ ms \(could not be read\)', text, re.M)),
            'failed_calls': len(re.findall(r'^\[planner\] call \d+ failed', text, re.M)),
            'declared_complete': text.count('Planner declared the overall goal complete.'),
            # the bot tried to set a goal itself, and was told the planner sets them
            'executor_goal_refused': text.count('Your planner gives you your goals'),
            'log_summaries': text.count('[planner] log summarized'),
            'notes_pruned': text.count('[planner] deleted ')}


def collect(trial_dir, bench, join, stopped=None):
    trial_dir = Path(trial_dir)
    world = trial_dir / 'server' / 'world'
    stats = _bot_json(world / 'stats').get('stats', {})
    adv = _bot_json(world / 'advancements')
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
        'planner': planner_activity(trial_dir / 'console.log'),
        'fine_work': fine_work_activity(trial_dir / 'console.log'),
        'checked': checked_activity(trial_dir / 'console.log'),
    }


if __name__ == '__main__':
    d, b, j = sys.argv[1:4]
    print(json.dumps(collect(d, json.loads(Path(b).read_text()), datetime.fromisoformat(j)), ensure_ascii=False, indent=2))
