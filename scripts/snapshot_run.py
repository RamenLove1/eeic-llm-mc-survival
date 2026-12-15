"""Record everything needed to tell which conditions a run used (called by run-bot.sh).

Writes into the run directory:
  meta.json        commits of both repos, whether each had uncommitted changes, settings,
                   runtime versions, and checksums of the server's config files
  parent.diff      uncommitted changes in the parent repo (only if any)
  mindcraft.diff   uncommitted changes in mindcraft (only if any)
  profiles/        copies of the profile files as they were at launch
  server.properties  copy of the server's settings as they were at launch

usage: python3 -I snapshot_run.py <root> <run_dir> <profile>...   (SETTINGS_JSON from the env)
"""
import hashlib
import json
import os
import shutil
import subprocess
import sys
from datetime import datetime
from pathlib import Path


def run(*cmd, cwd=None):
    r = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True)
    return (r.stdout or r.stderr).strip()


def sha256(path):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for chunk in iter(lambda: f.read(1 << 20), b''):
            h.update(chunk)
    return h.hexdigest()


def repo_state(path, run_dir, name):
    status = run('git', 'status', '--porcelain', cwd=path)
    state = {
        'commit': run('git', 'rev-parse', 'HEAD', cwd=path),
        'branch': run('git', 'rev-parse', '--abbrev-ref', 'HEAD', cwd=path),
        'dirty': bool(status),
        'status': status.splitlines(),
    }
    if status:
        diff = run('git', 'diff', 'HEAD', cwd=path)
        if diff:
            (run_dir / f'{name}.diff').write_text(diff + '\n')
            state['diff_file'] = f'{name}.diff'
    return state


def main():
    root, run_dir = Path(sys.argv[1]), Path(sys.argv[2])
    profiles = [Path(p) for p in sys.argv[3:]]
    server = root / 'server'

    (run_dir / 'profiles').mkdir(exist_ok=True)
    for p in profiles:
        shutil.copy2(p, run_dir / 'profiles' / p.name)
    if (server / 'server.properties').exists():
        shutil.copy2(server / 'server.properties', run_dir / 'server.properties')

    config_files = sorted(
        [server / n for n in ('server.properties', 'bukkit.yml', 'spigot.yml')]
        + list((server / 'config').glob('*.yml'))
    )
    meta = {
        'started_at': datetime.now().astimezone().isoformat(timespec='seconds'),
        'parent': repo_state(root, run_dir, 'parent'),
        'mindcraft': repo_state(root / 'mindcraft', run_dir, 'mindcraft'),
        'profiles': [str(p.relative_to(root)) if p.is_relative_to(root) else str(p) for p in profiles],
        'settings_override': json.loads(os.environ.get('SETTINGS_JSON', '{}')),
        'duration_s': int(os.environ['DURATION']) if os.environ.get('DURATION') else None,
        'runtime': {
            'node': run('node', '-v'),
            'java': run('java', '-version').splitlines()[0],
            'os': run('uname', '-srm'),
        },
        'server': {
            'jars': {j.name: sha256(j) for j in sorted(server.glob('*.jar'))},
            'config_sha256': {str(f.relative_to(server)): sha256(f) for f in config_files if f.exists()},
        },
    }
    (run_dir / 'meta.json').write_text(json.dumps(meta, ensure_ascii=False, indent=2) + '\n')
    for name in ('parent', 'mindcraft'):
        if meta[name]['dirty']:
            print(f'WARNING: {name} has uncommitted changes; recorded in {run_dir.name}/meta.json', file=sys.stderr)


if __name__ == '__main__':
    main()
