"""For watching a trial in the game: relays what the bot's process prints (planner calls, subgoals, the bot stopping
its goal, goals given again) and the token use so far to the in-game chat, in colours, with the time since the bot
joined. Used by run_experiment.py with --watch PLAYER only.

It only shows things: the messages go out with tellraw to every player except the bot (@a[name=!andy]), so the
bot never receives them, and nothing is sent to the bot or its model. The watcher is made an operator and put in
spectator mode with night vision when they join, as in the earlier watched trials. run_experiment.py waits for them
to join before it starts the bot, so they see everything from the start.

With --lock-view the watcher is also kept in the bot's own view (/spectate), for recording with nobody at the PC. The
game drops the view whenever the bot dies, changes dimension or reconnects, and does not take it up again by itself.
"""
import json
import re
import statistics
from datetime import datetime
from pathlib import Path

FINE_ENDS = {'done': '完了', 'gave up': '諦めた', 'step limit': '操作数の上限', 'time': '時間の上限', 'interrupted': '止められた', 'error': 'エラー'}
EVENTS = {
    'goal': '目標を受けた',
    'executor_stopped': '下段が小目標をやめた',
    'summary': '下段の履歴の要約と進み具合の確認',
}
DECISIONS = {
    'continue': '今の小目標を続ける',
    'new_subgoal': '小目標を差し替える',
    'goal_complete': '全体の目標の完了を宣言',
}


VIEW_REFRESH_S = 2  # --lock-view: how often the bot's view is asked for again


def part(text, color, bold=False):
    p = {'text': text, 'color': color}
    if bold:
        p['bold'] = True
    return p


def short(text, n=320):
    text = ' '.join(text.split())
    return text if len(text) <= n else text[:n] + '…'


class ChatRelay:
    def __init__(self, console, bot, player, console_log, usage_log, has_planner, lock_view=False,
                 own_place=None):
        self.console = console          # sends one command to the server console
        self.bot = bot
        self.player = player
        self.console_log = Path(console_log)
        self.usage_log = Path(usage_log)
        self.has_planner = has_planner
        self.join = None
        self.offset = 0
        self.rest = ''
        self.last_status = 0.0
        self.answered = {}
        self.joins_seen = 0
        self.lock_view = lock_view
        self.last_view = 0.0
        self.own_place = own_place     # --own-place: where the watcher first arrives (x, y, z); not moved after that

    def say(self, *parts):
        elapsed = ''
        if self.join:
            s = int((datetime.now().astimezone() - self.join).total_seconds())
            elapsed = f'[{s // 60:02d}:{s % 60:02d}] '
        msg = ['', part(elapsed, 'gray'), *parts]
        self.console(f'tellraw @a[name=!{self.bot}] {json.dumps(msg, ensure_ascii=False)}')

    # ---- the watcher ----

    def setup(self):
        self.console(f'op {self.player}')

    def on_server_log(self, text):
        """Put the watcher in spectator mode near the bot each time they join."""
        joins = text.count(f'{self.player} joined the game')
        # the server starts a new latest.log at midnight: count from there, or the next join would go unnoticed
        # and leave the watcher in survival
        self.joins_seen = min(self.joins_seen, joins)
        if joins > self.joins_seen:
            self.joins_seen = joins
            self.console(f'gamemode spectator {self.player}')
            self.console(f'effect give {self.player} minecraft:night_vision infinite 0 true')
            if not self.own_place:
                self.console(f'tp {self.player} {self.bot}')
            elif joins == 1:
                x, y, z = self.own_place
                self.console(f'tp {self.player} {x} {y + 12} {z - 12} 0 45')  # above the bot's start, looking down at it

    def said_start(self, text):
        """--own-place: the watcher wrote "start" in the chat. The bot is not on the server yet, so it never gets it."""
        return re.search(rf'<{re.escape(self.player)}> start\s*$', text, re.M | re.I) is not None

    def keep_view(self, now):
        """Take the watcher out of the bot's view and back into it every VIEW_REFRESH_S. Asking for the view alone is not
        enough: after a death the server may send the view before the game client knows the new bot, the client ignores
        it, and the server, which thinks the watcher is in, ignores every further request. Both commands go in one
        write, so that the server runs them in the same tick and the picture does not show the step in between."""
        if now - self.last_view >= VIEW_REFRESH_S:
            self.last_view = now
            self.console(f'execute as {self.player} run spectate\nspectate {self.bot} {self.player}')

    # ---- runner events ----

    def started(self, bench_name, profile_name, duration_s):
        self.join = datetime.now().astimezone()
        if not self.own_place:
            self.console(f'tp {self.player} {self.bot}')
        self.say(part('[実験] ', 'light_purple', True),
                 part(f'試行開始: {bench_name} / {profile_name} / 上限 {duration_s // 60} 分', 'light_purple'))

    def reissued(self, n):
        self.say(part('[実験] ', 'light_purple', True), part(f'目標を与え直した ({n} 回目)', 'light_purple'))

    def reached(self):
        self.say(part('[実験] ', 'green', True), part('目標に到達。試行を終える', 'green', True))

    # ---- the bot's console ----

    def poll(self, now):
        if self.lock_view:
            self.keep_view(now)
        if self.console_log.exists():
            with open(self.console_log, 'rb') as f:
                f.seek(self.offset)
                data = f.read()
            self.offset += len(data)
            lines = (self.rest + data.decode('utf-8', errors='replace')).split('\n')
            self.rest = lines.pop()
            for line in lines:
                self.line(line.rstrip('\r'))
        if now - self.last_status >= 60:
            self.last_status = now
            self.status()

    def line(self, s):
        P = '[planner] '
        if s.startswith(P):
            s = s[len(P):]
            if m := re.match(r'call (\d+): (\w+)$', s):
                self.say(part('[上段] ', 'aqua', True),
                         part(f'呼び出し {m[1]}: {EVENTS.get(m[2], m[2])}', 'gray'))
            elif m := re.match(r'call (\d+) answered in (\d+) ms( \(could not be read\))?', s):
                self.answered[m[1]] = int(m[2])
                if m[3]:
                    self.say(part('[上段] ', 'aqua', True), part('応答を読めなかった。やり直す', 'red'))
            elif m := re.match(r'call (\d+) log: (.*)$', s):
                self.say(part('[上段] ', 'aqua', True), part('理由: ', 'aqua'), part(short(m[2]), 'white'))
            elif m := re.match(r'call (\d+) decision: (\w+)$', s):
                ms = self.answered.get(m[1])
                took = f' (応答 {ms / 1000:.1f} 秒)' if ms is not None else ''
                self.say(part('[上段] ', 'aqua', True),
                         part(f'判断: {DECISIONS.get(m[2], m[2])}', 'aqua', True), part(took, 'gray'))
            elif m := re.match(r'call (\d+) failed', s):
                self.say(part('[上段] ', 'aqua', True), part('呼び出しに失敗 (下段に全体の目標を与える)', 'red', True))
            elif m := re.match(r'subgoal (\d+): (.*)$', s):
                self.say(part('[上段→下段] ', 'gold', True), part(f'小目標 {m[1]}: ', 'gold', True),
                         part(short(m[2], 400), 'yellow'))
            elif s.startswith('plan updated: '):
                self.say(part('[上段] ', 'aqua', True), part('計画を更新: ', 'dark_aqua'),
                         part(short(s[len('plan updated: '):], 240), 'dark_aqua'))
            elif s.startswith('stopping the current action'):
                self.say(part('[上段] ', 'aqua', True), part('下段の今の行動を止めた', 'red', True))
            elif s.startswith('the executor stopped working on its subgoal'):
                why = 'コマンドを 3 回出さなかった' if 'no_command' in s else 'endGoal を使った'
                self.say(part('[下段] ', 'green', True), part(f'小目標をやめた ({why})', 'green'))
            elif s.startswith('skipped'):
                self.say(part('[上段] ', 'aqua', True), part('古い小目標についての呼び出しを捨てた', 'dark_gray'))
            elif s.startswith('log summarized') or s.startswith('deleted ') or s.startswith('summarizing') \
                    or s.startswith('pruning'):
                self.say(part('[上段] ', 'aqua', True), part(f'横の処理: {s}', 'dark_gray'))
            elif s.startswith('the executor works on the overall goal itself'):
                self.say(part('[上段] ', 'aqua', True), part('失敗したので、下段に全体の目標を与えた', 'red'))
        elif s.startswith('[fine] '):
            s = s[len('[fine] '):]
            F = part('[繊細作業] ', 'light_purple', True)
            if m := re.match(r'session \d+ start: (.*?) \| done when: (.*)$', s):
                self.say(F, part('開始: ', 'light_purple', True), part(short(m[1], 300), 'white'))
            elif m := re.match(r'session \d+ end \(([\w ]+)\) after (\d+) actions, (\d+) s', s):
                ok = m[1] == 'done'
                self.say(F, part(f'終了 ({FINE_ENDS.get(m[1], m[1])}): {m[2]} 操作、{m[3]} 秒', 'green' if ok else 'red', True))
            elif m := re.match(r'step (\d+): unreadable', s):
                self.say(F, part(f'{m[1]}: 応答を読めなかった', 'red'))
            elif m := re.match(r'step (\d+): (done|give_up): (.*)$', s):
                self.say(F, part(f'{m[1]}: {"完了" if m[2] == "done" else "諦めた"}: ', 'light_purple'), part(short(m[3]), 'white'))
            elif m := re.match(r'step (\d+): plan: (.*)$', s):
                self.say(F, part(f'{m[1]}: 計画: ', 'light_purple'), part(short(m[2], 300), 'white'))
            elif m := re.match(r'step (\d+): (?:\[(.*?)\] )?(\w+) (\{.*?\}) -> (.*)$', s):
                changed = re.search(r'Blocks that changed nearby: (.*?)(?: Inventory|$)', m[5])
                inv = re.search(r'Inventory: ([^.]*)\.', m[5])
                self.say(F, part(f'{m[1]}: ', 'gray'), part(f'[{short(m[2], 120)}] ' if m[2] else '', 'aqua'), part(f'{m[3]} {m[4]}', 'gray'),
                         part(' → ' + short(changed[1], 160), 'yellow') if changed else part('', 'gray'),
                         part(' 持ち物: ' + inv[1], 'green') if inv else part('', 'gray'))
        elif s.startswith('[checked] '):
            s = s[len('[checked] '):]
            C = part('[確認付き操作] ', 'light_purple', True)
            if m := re.match(r'(\d+) ((?:rightClickAt|breakAt|useOn|placeHere|fillBlocks) .*?) \[(.*)\]$', s):
                self.say(C, part(f'{m[1]}: ', 'gray'), part(short(m[2], 200), 'white'), part(f' [{short(m[3], 200)}]', 'aqua'))
            elif m := re.match(r'(\d+) expected: (.*)$', s):
                self.say(C, part(f'{m[1]}: 予想: ', 'light_purple'), part(short(m[2], 300), 'gray'))
            elif m := re.match(r'(\d+) check: (\w+): (.*)$', s):
                go = m[2] == 'go'
                self.say(C, part(f'{m[1]}: 実行前の確認: {"実行する" if go else "止める"} ', 'green' if go else 'red', True),
                         part(short(m[3], 300), 'white'))
            elif m := re.match(r'(\d+) after: (as intended|NOT as intended): (.*)$', s):
                ok = m[2] == 'as intended'
                self.say(C, part(f'{m[1]}: 実行後の確認: {"意図どおり" if ok else "意図どおりでない"} ', 'green' if ok else 'red', True),
                         part(short(m[3], 300), 'white'))
            elif m := re.match(r'(\d+) end \((\w+)\) after (\d+) s: (.*)$', s):
                words = {'done': '実行した', 'stopped': '確認で止めた', 'refused': '試さなかった', 'failed': '確認できなかった',
                         'interrupted': '外から止められた'}
                if m[2] != 'done':
                    self.say(C, part(f'{m[1]}: {words.get(m[2], m[2])} ({m[3]} 秒): ', 'yellow', True), part(short(m[4], 300), 'white'))
                else:
                    changed = re.search(r'Blocks that changed nearby: (.*?)(?: Inventory|$)', m[4])
                    self.say(C, part(f'{m[1]}: 実行した ({m[3]} 秒)', 'green', True),
                             part(' → ' + short(changed[1], 200), 'yellow') if changed else part('', 'gray'))
        elif s.startswith('Planner declared the overall goal complete.'):
            self.say(part('[上段] ', 'aqua', True), part('全体の目標の完了を宣言した', 'green', True))
        elif m := re.match(r'Summarizing (\d+) turns in the background', s):
            self.say(part('[下段] ', 'green', True),
                     part(f'履歴が上限: 古い {m[1]} 件を要約中 (止まらずに続ける)', 'dark_gray'))
        elif s.startswith('Agent executed: !goal and got: Your planner gives you your goals'):
            self.say(part('[下段] ', 'green', True), part('自分で目標を決めようとして断られた', 'dark_gray'))
        elif 'Stopping auto-prompting.' in s and not self.has_planner:
            self.say(part('[ボット] ', 'green', True), part('3 回続けてコマンドが無く、自律モードが止まった', 'yellow'))
        elif s.startswith('Agent executed: !endGoal') and not self.has_planner:
            self.say(part('[ボット] ', 'green', True), part('endGoal を使った (目標をやめた)', 'yellow'))
        elif 'My brain disconnected' in s:
            self.say(part('[API] ', 'red', True), part('API エラー', 'red'))

    def status(self):
        if not self.usage_log.exists():
            return
        rows = [json.loads(l) for l in self.usage_log.read_text().splitlines() if l.strip()]
        rows = [r for r in rows if not r.get('api')]  # other APIs (the fast hand's Gemini) are not the course's budget
        if not rows:
            return
        total = sum(r['prompt'] + r['completion'] for r in rows)
        planner = [r for r in rows if (r.get('role') or '').startswith('planner')]
        fine = [r for r in rows if r.get('role') in ('fine_work', 'checked_actions')]
        cached = sum(r.get('cached') or 0 for r in rows)
        prompt = sum(r['prompt'] for r in rows) or 1
        text = f'トークン 計 {total / 10000:.1f} 万'
        if self.has_planner:
            text += f' (上段 {sum(r["prompt"] + r["completion"] for r in planner) / 10000:.1f} 万)'
        if fine:
            text += f' (繊細作業・確認 {sum(r["prompt"] + r["completion"] for r in fine) / 10000:.1f} 万)'
        text += f' / 呼び出し 下段 {len(rows) - len(planner) - len(fine)}'
        if fine:
            text += f'・繊細作業・確認 {len(fine)}'
        if self.has_planner:
            text += f'・上段 {len(planner)}'
        text += f' / キャッシュ {100 * cached / prompt:.0f}%'
        main = [r['ms'] for r in rows if not r.get('role')]
        if main:
            text += f' / 下段の応答 {statistics.median(main) / 1000:.1f} 秒'
        self.say(part('[状況] ', 'dark_aqua', True), part(text, 'dark_aqua'))
