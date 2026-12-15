"""Build the data pack that records every item the bot obtains, for the distinct-items benches.

One hidden advancement per item (namespace eeic_items), granted by the vanilla inventory_changed trigger the
moment that item enters the player's inventory, by any route (picked up, crafted, smelted, taken from a chest,
filled bucket, traded ...). The game stores when each was granted, so the trial gets the exact set of items
obtained and the time of each, with no polling. The advancements have no "display", so nothing is shown or
announced in game and the bot is not affected.

The item list comes from minecraft-data for the server's version (installed with mindcraft).
"""
import json
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
NAMESPACE = 'eeic_items'
PACK_FORMAT = 80  # data pack format of Minecraft 1.21.6
MC_VERSION = '1.21.6'


def item_names():
    js = f"const md=require('minecraft-data')('{MC_VERSION}');console.log(JSON.stringify(md.itemsArray.map(i=>i.name)))"
    out = subprocess.run(['node', '-e', js], cwd=ROOT / 'mindcraft', capture_output=True, text=True, check=True).stdout
    return [n for n in json.loads(out) if n != 'air']


def goal_title(item):
    return f'Goal reached: {item}'


def build(world_dir, goal_items=()):
    """Write the pack into <world_dir>/datapacks/ (before the world's first start). Returns the number of items.

    goal_items: items whose first pickup ends a fixed-target trial. Each also gets an advancement in the
    eeic_goal namespace that is announced in the server log ("<bot> has made the advancement [Goal reached: X]"),
    so the runner can stop the trial at once. The bot only reacts to its own death messages among system
    messages, so the announcement does not reach its decisions; no toast is shown.
    """
    pack = Path(world_dir) / 'datapacks' / NAMESPACE
    adv_dir = pack / 'data' / NAMESPACE / 'advancement'
    adv_dir.mkdir(parents=True, exist_ok=True)
    (pack / 'pack.mcmeta').write_text(json.dumps(
        {'pack': {'pack_format': PACK_FORMAT, 'description': 'eeic-llm: record every item obtained (hidden advancements)'}}))
    names = item_names()
    for name in names:
        adv = {'criteria': {'obtained': {'trigger': 'minecraft:inventory_changed',
                                         'conditions': {'items': [{'items': f'minecraft:{name}'}]}}}}
        (adv_dir / f'{name}.json').write_text(json.dumps(adv))
    if goal_items:
        goal_dir = pack / 'data' / 'eeic_goal' / 'advancement'
        goal_dir.mkdir(parents=True, exist_ok=True)
        for name in goal_items:
            adv = {'display': {'icon': {'id': f'minecraft:{name}'}, 'title': goal_title(name),
                               'description': 'eeic-llm benchmark goal', 'show_toast': False,
                               'announce_to_chat': True, 'hidden': True},
                   'criteria': {'obtained': {'trigger': 'minecraft:inventory_changed',
                                             'conditions': {'items': [{'items': f'minecraft:{name}'}]}}}}
            (goal_dir / f'{name}.json').write_text(json.dumps(adv))
    return len(names)


if __name__ == '__main__':
    import sys
    print(build(sys.argv[1]), 'item advancements written')
