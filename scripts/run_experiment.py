"""Run an experiment plan: every bench x profile, `repeats` times, each trial on a fresh world.

Use scripts/run-experiment.sh (it loads the API keys and Node 22), e.g.
    scripts/run-experiment.sh experiments/baseline.json
    scripts/run-experiment.sh --bench smoke --profile baseline-luna --repeats 1 --allow-dirty

Each trial gets its own Paper server in runs/<experiment>-<time>/<bench>__<profile>__r<k>/server/,
built from the tracked template in server/ with the bench's seed and difficulty, so no trial sees
what an earlier one did to the world. The trial server uses its own ports, so the development
server (server/start.sh, port 25565) can keep running.
"""
import argparse
import json
import os
import shutil
import signal
import socket
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'scripts'))
import collect_metrics  # noqa: E402
import items_datapack  # noqa: E402
import merge_profile  # noqa: E402
import summarize  # noqa: E402
from watch_chat import ChatRelay  # noqa: E402

TEMPLATE = ROOT / 'server'
JAR = 'paper-1.21.6-48.jar'
SERVER_PORT = 25590
MINDSERVER_PORT = 8090
BOT = collect_metrics.BOT
# Mindcraft keeps the bot's memory here. When the bot's process dies (kicked, crashed), Mindcraft starts it again with
# the memory in memory.json, so a file left by an earlier trial would carry over into this one.
BOT_DIR = ROOT / 'mindcraft' / 'bots' / BOT


def log(msg):
    print(f'[{datetime.now():%H:%M:%S}] {msg}', flush=True)


def load(path):
    return json.loads(Path(path).read_text())


def port_in_use(port):
    with socket.socket() as s:
        return s.connect_ex(('127.0.0.1', port)) == 0


def dirty_repos():
    out = []
    for repo in (ROOT, ROOT / 'mindcraft'):
        if subprocess.run(['git', 'status', '--porcelain'], cwd=repo, capture_output=True, text=True).stdout.strip():
            out.append(repo.name)
    return out


def wait_for(path, text, timeout, proc=None):
    end = time.time() + timeout
    while time.time() < end:
        if path.exists() and text in path.read_text(errors='replace'):
            return True
        if proc is not None and proc.poll() is not None:
            raise RuntimeError(f'process exited while waiting for "{text}" in {path.name}')
        time.sleep(0.5)
    raise TimeoutError(f'"{text}" did not appear in {path.name} within {timeout}s')


def make_server(sdir, bench):
    """A fresh server directory from the tracked template; the big shared files are symlinked."""
    sdir.mkdir(parents=True)
    if not (TEMPLATE / JAR).exists():
        raise FileNotFoundError(f'{TEMPLATE / JAR} is missing; run server/download-paper.sh first')
    for name in ('cache', 'libraries', 'versions'):
        # Paper fills these on its first start. They are not in git, so after a fresh clone they may not
        # exist yet: create them so the first trial's server populates the shared copy.
        (TEMPLATE / name).mkdir(exist_ok=True)
    for name in (JAR, 'cache', 'libraries', 'versions'):
        (sdir / name).symlink_to(TEMPLATE / name)
    for name in ('eula.txt', 'bukkit.yml', 'spigot.yml'):
        shutil.copy2(TEMPLATE / name, sdir / name)
    shutil.copytree(TEMPLATE / 'config', sdir / 'config')
    w = bench['world']
    override = {'server-port': str(SERVER_PORT), 'level-seed': str(w['seed']),
                'difficulty': w['difficulty'], 'level-name': 'world'}
    lines = []
    for line in (TEMPLATE / 'server.properties').read_text().splitlines():
        key = line.split('=', 1)[0]
        lines.append(f'{key}={override.pop(key)}' if key in override else line)
    lines += [f'{k}={v}' for k, v in override.items()]
    (sdir / 'server.properties').write_text('\n'.join(lines) + '\n')
    if bench.get('score', {}).get('type') == 'distinct_items' or bench.get('track_items'):
        # hidden advancements that record every item obtained (+ an announced one per goal item)
        items_datapack.build(sdir / 'world', goal_items=bench.get('goal_items', []))


# What Mindcraft prints when the bot stops working on its goal: it ran !endGoal, or it gave up after
# three replies without a command.
GOAL_STOPPED = ('Agent executed: !endGoal', 'Stopping auto-prompting.')
# With a planner (profile "planner"), those mean the bot ended a subgoal, which the planner handles. The bot has
# stopped working on the overall goal when the planner declares it complete (mindcraft src/agent/planner.js).
GOAL_STOPPED_WITH_PLANNER = ('Planner declared the overall goal complete.',)


# Put in front of the goal when it is given again, so the bot knows it is not finished. The self-prompter repeats
# the goal text in every prompt, so the note stays from then on.
REISSUE_NOTE = {
    'fixed-target': '[The goal has not been reached yet, so it has been given to you again. Keep working on it.] ',
    'fixed-budget': '[Time is not up yet, so the goal has been given to you again. Keep working on it.] ',
}


def give_goal_again(bench):
    """Run !goal on the bot as ADMIN through the MindServer (its own run-command API). With a planner, Mindcraft
    hands a goal from ADMIN to the planner as the overall goal."""
    goal = REISSUE_NOTE.get(bench.get('kind'), '') + bench['goal']
    r = subprocess.run(['node', str(ROOT / 'scripts' / 'mindserver_cmd.mjs'), str(MINDSERVER_PORT), BOT, '!goal',
                        json.dumps({'prompt': goal})], capture_output=True, text=True, timeout=30)
    return r.returncode == 0


def stop_group(proc, grace):
    if proc is None or proc.poll() is not None:
        return
    try:
        os.killpg(proc.pid, signal.SIGINT)
        proc.wait(grace)
    except (subprocess.TimeoutExpired, ProcessLookupError):
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        proc.wait()


def clear_bot_memory():
    """A trial starts with no memory file, so a restart within it can only load what this trial saved, and with no
    fine-work or checked-action pictures of an earlier one."""
    (BOT_DIR / 'memory.json').unlink(missing_ok=True)
    shutil.rmtree(BOT_DIR / 'fine_work', ignore_errors=True)
    shutil.rmtree(BOT_DIR / 'checked', ignore_errors=True)


def keep_bot_files(trial_dir, since):
    """Copy what Mindcraft kept of this trial (memory, full history, prompt logs, fine-work and checked-action pictures)
    into the trial's folder."""
    out = trial_dir / 'bot'
    if (BOT_DIR / 'memory.json').exists():
        out.mkdir(exist_ok=True)
        shutil.copy2(BOT_DIR / 'memory.json', out / 'memory.json')
    for sub in ('histories', 'logs', 'fine_work', 'checked'):
        for f in sorted((BOT_DIR / sub).glob('*')) if (BOT_DIR / sub).is_dir() else []:
            if f.is_file() and f.stat().st_mtime >= since:
                (out / sub).mkdir(parents=True, exist_ok=True)
                shutil.copy2(f, out / sub / f.name)


def run_trial(trial_dir, bench_name, bench, profile_path, common, watch=None, lock_view=False, soft_limit_s=None,
              own_place=False):
    sdir = trial_dir / 'server'
    make_server(sdir, bench)
    # goal: start self-prompting toward it on spawn (mindcraft init_goal). init_message: optional extra first message.
    settings = {**common, 'port': SERVER_PORT, 'init_message': bench.get('init_message', ''),
                'init_goal': bench.get('goal', '')}
    settings.pop('_comment', None)
    env = {**os.environ, 'SETTINGS_JSON': json.dumps(settings), 'USAGE_LOG': str(trial_dir / 'usage.jsonl'),
           'MINDSERVER_PORT': str(MINDSERVER_PORT), 'DURATION': str(bench['duration_s'])}
    subprocess.run([sys.executable, '-I', str(ROOT / 'scripts' / 'snapshot_run.py'), str(ROOT), str(trial_dir),
                    str(profile_path)], env=env, check=True)
    (trial_dir / 'bench.json').write_text(json.dumps(bench, ensure_ascii=False, indent=4) + '\n')  # as used
    # the profile Mindcraft actually gets: settings/common-profile.json + the condition's own fields
    merged_profile = merge_profile.write(profile_path, trial_dir / 'profile.merged.json')

    server = bot = None
    try:
        log('  starting a fresh server')
        server = subprocess.Popen(['java', '-Xms2G', '-Xmx6G', '-jar', JAR, '--nogui'], cwd=sdir,
                                  stdin=subprocess.PIPE, stdout=open(sdir / 'console.out', 'w'),
                                  stderr=subprocess.STDOUT, text=True, start_new_session=True)
        wait_for(sdir / 'console.out', 'Done (', 240, server)

        def console(cmd):
            server.stdin.write(cmd + '\n')
            server.stdin.flush()

        w = bench['world']
        for rule, value in w.get('gamerules', {}).items():
            # Paper keeps the rules per dimension; without this they would only hold in the overworld
            for dim in ('overworld', 'the_nether', 'the_end'):
                console(f'execute in minecraft:{dim} run gamerule {rule} {str(value).lower()}')
        # setup: console commands that build the bench's place (e.g. forceload, fill), run before the bot starts
        for cmd in bench.get('setup', []):
            console(cmd)
            time.sleep(3 if cmd.startswith('forceload') else 0.2)  # forceloaded chunks take a moment to load
        if bench.get('setup'):
            time.sleep(3)
        has_planner = 'planner' in json.loads(merged_profile.read_text())
        relay = None
        if watch:  # --watch: show what happens in the in-game chat, for a person watching (the bot never gets it)
            relay = ChatRelay(console, BOT, watch, trial_dir / 'console.log', trial_dir / 'usage.jsonl', has_planner,
                              lock_view, bench.get('start_at') if own_place else None)
            relay.setup()
            # messages only reach players who are on the server, so the bot starts once the watcher is in
            log(f'  waiting for {watch} to join (localhost:{SERVER_PORT}) before starting the bot')
            try:
                wait_for(sdir / 'logs' / 'latest.log', f'{watch} joined the game', 1800, server)
            except TimeoutError:
                if not lock_view:
                    raise
                # an unattended recording: rather lose the picture until they join than the whole trial
                log(f'  {watch} did not join within 30 min, starting without them')
            relay.on_server_log((sdir / 'logs' / 'latest.log').read_text(errors='replace'))
            if own_place:  # the watcher finds a place to film from first, and says when
                log(f'  waiting for {watch} to write "start" in the chat')
                time.sleep(2)
                relay.say({'text': '撮る場所を決めて、チャットに start と書くとボットが始まる', 'color': 'yellow'})
                give_up = time.time() + 1800
                while not relay.said_start(text := (sdir / 'logs' / 'latest.log').read_text(errors='replace')):
                    if time.time() > give_up or server.poll() is not None:
                        raise TimeoutError(f'{watch} did not write "start" within 30 min')
                    relay.on_server_log(text)
                    time.sleep(0.5)
        # time and weather last, right before the bot starts, so waiting for a watcher does not shift them
        console(f'time set {w["time"]}')
        console(f'weather {w["weather"]}')
        time.sleep(1)

        log(f'  starting the bot ({profile_path.name}), {bench["duration_s"]}s')
        clear_bot_memory()
        bot_started = time.time()
        bot = subprocess.Popen(['node', 'main.js', '--profiles', str(merged_profile)], cwd=ROOT / 'mindcraft', env=env,
                               stdout=open(trial_dir / 'console.log', 'w'), stderr=subprocess.STDOUT,
                               start_new_session=True)
        wait_for(sdir / 'logs' / 'latest.log', f'{BOT} joined the game', 120, bot)
        join = datetime.now().astimezone()
        if relay:
            relay.started(bench_name, profile_path.stem, bench['duration_s'])
        # start_at: where the bot starts (and respawns), instead of the world's spawn
        if bench.get('start_at'):
            x, y, z = bench['start_at']
            console(f'tp {BOT} {x} {y} {z}')
            console(f'spawnpoint {BOT} {int(x // 1)} {int(y)} {int(z // 1)}')
        for item in bench.get('inventory', []):
            console(f'give {BOT} {item["item"]} {item.get("count", 1)}')

        # A fixed-target bench ends as soon as the game logs that the goal was reached (bench['finish_on']['log']).
        finish_text = bench.get('finish_on', {}).get('log')
        server_log = sdir / 'logs' / 'latest.log'
        end = time.time() + bench['duration_s']
        reached = False
        # --soft-limit-s: end here already, unless <trial>/extend exists by then. <trial>/stop ends the trial at once.
        # Both are files a person makes while it runs; what they write in them is kept as the reason.
        soft_end = time.time() + soft_limit_s if soft_limit_s else None
        ended_by_hand = None
        # Benches with reissue_goal: if the bot stops working on its goal before the goal is reached (or, without a
        # goal to reach, before time is up), give it the same goal again and count it.
        reissue = bench.get('reissue_goal', False)
        stop_markers = GOAL_STOPPED_WITH_PLANNER if has_planner else GOAL_STOPPED
        stops_seen, reissued = 0, 0
        console_log = trial_dir / 'console.log'
        while time.time() < end and bot.poll() is None:
            if (trial_dir / 'stop').exists():
                ended_by_hand = 'stopped by hand: ' + (trial_dir / 'stop').read_text().strip()
                break
            if soft_end and time.time() >= soft_end and not (trial_dir / 'extend').exists():
                ended_by_hand = f'ended at the soft limit ({soft_limit_s} s), not extended'
                break
            server_text = server_log.read_text(errors='replace')
            if relay:
                relay.on_server_log(server_text)
                relay.poll(time.time())
            if finish_text and f'{BOT} {finish_text}' in server_text:
                reached = True
                if relay:
                    relay.reached()
                break
            if reissue:
                text = console_log.read_text(errors='replace')
                stops = sum(text.count(s) for s in stop_markers)
                if stops > stops_seen:
                    stops_seen = stops
                    if end - time.time() > 5 and give_goal_again(bench):
                        reissued += 1
                        log(f'  the bot stopped working on its goal; goal given again ({reissued})')
                        if relay:
                            relay.reissued(reissued)
            time.sleep(1)
        if reached:
            bot_exit = 'goal reached'
            log('  goal reached, ending the trial' + (f' in {bench["linger_s"]} s' if bench.get('linger_s') else ''))
        elif ended_by_hand:
            bot_exit = ended_by_hand
            log(f'  {ended_by_hand}')
        else:
            bot_exit = 'ran to the time limit' if bot.poll() is None else f'exited early (code {bot.returncode})'
        stopped = datetime.now().astimezone()
        # bench['linger_s']: go on this long after the goal was reached (to film what comes after); not in the times
        linger_end = time.time() + (bench.get('linger_s', 0) if reached else 0)
        while time.time() < linger_end and bot.poll() is None:
            if relay:
                relay.on_server_log(server_log.read_text(errors='replace'))
                relay.poll(time.time())
            time.sleep(1)
        stop_group(bot, 10)
        time.sleep(2)  # let the server save the player's stats and advancements on disconnect
        console('save-all')
        console('stop')
        server.wait(120)
    finally:
        stop_group(bot, 10)
        stop_group(server, 30)
        if bot is not None:
            keep_bot_files(trial_dir, bot_started)

    metrics = {'bench': bench_name, 'profile': profile_path.stem, 'bot_exit': bot_exit,
               'joined_at': join.isoformat(timespec='seconds'), 'goal_reissued': reissued, 'watched_by': watch,
               **collect_metrics.collect(trial_dir, bench, join, stopped)}
    goal = bench.get('finish_on', {}).get('milestone')
    if goal:  # fixed-target bench: did it reach the goal, and how long did it take
        metrics['goal'] = {'milestone': goal, **metrics['milestones'][goal]}
    (trial_dir / 'metrics.json').write_text(json.dumps(metrics, ensure_ascii=False, indent=2) + '\n')
    return metrics


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('plan', nargs='?', help='experiments/<name>.json')
    ap.add_argument('--bench', action='append', help='bench name (instead of a plan; repeatable)')
    ap.add_argument('--profile', action='append', help='profile name (instead of a plan; repeatable)')
    ap.add_argument('--repeats', type=int, default=1)
    ap.add_argument('--allow-dirty', action='store_true', help='run even with uncommitted changes')
    ap.add_argument('--duration-s', type=int, help='override every bench\'s time limit (for quick checks only; '
                                                   'recorded in plan.json, and such runs must not be compared)')
    ap.add_argument('--watch', metavar='PLAYER', help='a person watches in the game as PLAYER: make them an operator '
                    'and a spectator when they join, and show what happens in their chat (the bot never gets it). '
                    'Recorded as watched_by')
    ap.add_argument('--lock-view', action='store_true', help='with --watch: keep the person in the bot\'s own view, '
                    'and take them back into it when the bot dies, changes dimension or reconnects (for recording)')
    ap.add_argument('--own-place', action='store_true', help='with --watch: the person films from a place of their own. '
                    'They arrive near the bench\'s start_at, the bot starts when they write "start" in the chat, and '
                    'nothing moves them after that')
    ap.add_argument('--soft-limit-s', type=int, help='end each trial after this long already, unless a file named extend '
                    'was put in its folder by then (it then goes on to the bench\'s limit). For long reference runs')
    args = ap.parse_args()
    if args.lock_view and not args.watch:
        ap.error('--lock-view needs --watch PLAYER')
    if args.own_place and (not args.watch or args.lock_view):
        ap.error('--own-place needs --watch PLAYER, and does not go with --lock-view')

    if args.plan:
        plan = load(args.plan)
        name = Path(args.plan).stem
    elif args.bench and args.profile:
        plan = {'benches': args.bench, 'profiles': args.profile, 'repeats': args.repeats, 'require_clean': False}
        name = 'adhoc'
    else:
        ap.error('give a plan file, or --bench and --profile')

    dirty = dirty_repos()
    if dirty and plan.get('require_clean', True) and not args.allow_dirty:
        sys.exit(f'Uncommitted changes in {", ".join(dirty)}. Commit first so the results can be traced '
                 f'to a commit (or pass --allow-dirty for a test run).')
    for port in (SERVER_PORT, MINDSERVER_PORT):
        if port_in_use(port):
            sys.exit(f'Port {port} is already in use (another experiment running?).')

    common = load(ROOT / 'settings' / 'common.json')
    benches = {b: load(ROOT / 'benches' / f'{b}.json') for b in plan['benches']}
    if args.duration_s:
        for b in benches.values():
            b['duration_s'] = args.duration_s
    profiles = {p: ROOT / 'profiles' / f'{p}.json' for p in plan['profiles']}
    for p, path in profiles.items():
        if not path.exists():
            sys.exit(f'No such profile: {path}')
    if args.own_place and not all(b.get('start_at') for b in benches.values()):
        sys.exit('--own-place needs a bench with start_at (a place to film).')

    exp_dir = ROOT / 'runs' / f'{name}-{datetime.now():%Y%m%d-%H%M%S}'
    exp_dir.mkdir(parents=True)
    (exp_dir / 'plan.json').write_text(json.dumps({**plan, 'plan_file': args.plan, 'dirty_at_start': dirty,
                                                   'duration_override_s': args.duration_s,
                                                   'watched_by': args.watch, 'lock_view': args.lock_view, 'own_place': args.own_place,
                                                   'soft_limit_s': args.soft_limit_s},
                                                  ensure_ascii=False, indent=2) + '\n')
    log(f'experiment dir: {exp_dir}')

    # Interleave conditions (repeat-major) so slow drifts, e.g. API latency over the day, hit every condition alike.
    trials = [(r, b, p) for r in range(1, plan['repeats'] + 1) for b in plan['benches'] for p in plan['profiles']]
    for i, (r, b, p) in enumerate(trials, 1):
        trial_dir = exp_dir / f'{b}__{p}__r{r}'
        trial_dir.mkdir()
        log(f'trial {i}/{len(trials)}: bench={b} profile={p} repeat={r}')
        try:
            m = run_trial(trial_dir, b, benches[b], profiles[p], common, watch=args.watch, lock_view=args.lock_view,
                          soft_limit_s=args.soft_limit_s, own_place=args.own_place)
            log(f'  done: deaths={m["deaths"]} milestones={m["milestones_reached"]}/{len(benches[b]["milestones"])} '
                f'tokens={m["tokens"].get("total", 0)}')
        except Exception as e:  # keep going; the failure is recorded and shows up in the summary
            (trial_dir / 'error.txt').write_text(f'{type(e).__name__}: {e}\n')
            log(f'  FAILED: {type(e).__name__}: {e}')

    summarize.write(exp_dir)
    log(f'summary: {exp_dir / "summary.md"}')


if __name__ == '__main__':
    main()
