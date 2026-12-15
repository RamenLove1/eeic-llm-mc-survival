"""Merge the shared profile fields (settings/common-profile.json) under a profile; the profile's own fields win.

Every condition's profile only states what differs (model, reasoning, research features); what all profiles share
(bot name, embedding, prompt template) lives in one place, so profiles cannot drift apart.

usage: python3 -I merge_profile.py <profile.json> <merged-out.json>
"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
COMMON = ROOT / 'settings' / 'common-profile.json'


def merged(profile_path):
    common = json.loads(COMMON.read_text())
    out = {k: v for k, v in common.items() if not k.startswith('_')}
    out.update(json.loads(Path(profile_path).read_text()))
    return out


def write(profile_path, out_path):
    Path(out_path).parent.mkdir(parents=True, exist_ok=True)
    Path(out_path).write_text(json.dumps(merged(profile_path), ensure_ascii=False, indent=4) + '\n')
    return Path(out_path)


if __name__ == '__main__':
    write(sys.argv[1], sys.argv[2])
