"""Summarize an experiment directory: one row per bench x profile over its repeats.

usage: python3 -I scripts/summarize.py runs/<experiment>-<time>
writes summary.json, summary.csv and summary.md into that directory.
"""
import csv
import json
import statistics
import sys
from pathlib import Path

NUMERIC = [
    ('goal.t_s', '目標に到達するまでの秒数 (到達した試行のみ。目標固定のベンチ)'),
    ('items.count', '得たアイテムの種類数 (アイテム収集のベンチ)'),
    ('milestones_reached', '到達した段階の数'),
    ('deaths', '死亡回数'),
    ('first_death_s', '最初の死亡までの秒数 (死ななかった試行は除く)'),
    ('stats.mob_kills', '倒したモブ'),
    ('stats.damage_taken', '受けたダメージ'),
    ('stats.blocks_mined', '掘ったブロック'),
    ('stats.items_crafted', 'クラフトしたアイテム'),
    ('tokens.total', 'トークン (入力 + 出力)'),
    ('tokens.cached', 'キャッシュされた入力トークン'),
    ('tokens.calls', 'API 呼び出し'),
    ('tokens.latency_median_ms', '応答時間の中央値 (ms)'),
    ('bot.commands', '実行したコマンド'),
    ('bot.lookAt', '!lookAt (視覚) の使用'),
    ('bot.api_errors', 'API エラー'),
    ('bot.self_prompt_gave_up', '自律モードが止まった回数 (3 回続けてコマンドなし)'),
    ('goal_reissued', '目標を与え直した回数'),
    ('bot.agent_restarts', 'ボットのプロセスが落ちて再起動した回数'),
    ('bot.mode_runs', '反射動作 (モード) が LLM の判断なしに動いた回数'),
    ('tokens.by_role.planner.total', '上段のトークン (上段のある構成)'),
    ('planner.calls', '上段の呼び出し (上段のある構成)'),
    ('planner.subgoals', '上段が与えた小目標 (上段のある構成)'),
    ('planner.latency_median_ms', '上段の応答時間の中央値 (ms)'),
    ('fine_work.sessions', '繊細作業に入った回数 (繊細作業のある構成)'),
    ('fine_work.actions', '繊細作業で行った操作の数'),
    ('tokens.by_role.fine_work.total', '繊細作業のトークン'),
    ('checked.calls', '確認付き操作の回数 (rightClickAt・breakAt と、確認のかかった useOn・placeHere・fillBlocks。確認付き操作のある構成)'),
    ('checked.ended_by.done', '確認付き操作: 確認を通って実行した回数'),
    ('checked.ended_by.stopped', '確認付き操作: 確認で止めた回数'),
    ('checked.ended_by.refused', '確認付き操作: 試さなかった回数 (クリックできる位置がない等)'),
    ('checked.after_not_as_intended', '確認付き操作: 実行後に「意図どおりでない」とされた回数'),
    ('tokens.by_role.checked_actions.total', '確認付き操作のチェックのトークン'),
]


def get(d, dotted):
    for k in dotted.split('.'):
        d = d.get(k) if isinstance(d, dict) else None
    return d


def describe(values):
    v = [x for x in values if isinstance(x, (int, float))]
    if not v:
        return {'n': 0, 'mean': None, 'sd': None, 'min': None, 'max': None}
    return {'n': len(v), 'mean': statistics.mean(v), 'sd': statistics.stdev(v) if len(v) > 1 else 0.0,
            'min': min(v), 'max': max(v)}


def fmt(s):
    if not s['n']:
        return '—'
    return f'{s["mean"]:.1f} ± {s["sd"]:.1f} (n={s["n"]})' if s['n'] > 1 else f'{s["mean"]:.1f} (n=1)'


def write(exp_dir):
    exp_dir = Path(exp_dir)
    groups, failed = {}, []
    for t in sorted(p for p in exp_dir.iterdir() if p.is_dir()):
        if (t / 'metrics.json').exists():
            m = json.loads((t / 'metrics.json').read_text())
            groups.setdefault((m['bench'], m['profile']), []).append(m)
        else:
            failed.append(t.name)

    rows = []
    for (bench, profile), ms in sorted(groups.items()):
        bench_def = json.loads((exp_dir / f'{ms[0]["bench"]}__{ms[0]["profile"]}__r1' / 'bench.json').read_text()) \
            if (exp_dir / f'{bench}__{profile}__r1' / 'bench.json').exists() else {'milestones': []}
        goal_trials = [m for m in ms if 'goal' in m]
        row = {'bench': bench, 'profile': profile, 'trials': len(ms),
               'goal_reached': (sum(bool(m['goal'].get('reached')) for m in goal_trials), len(goal_trials)) if goal_trials else None,
               'models': sorted({x for m in ms for x in m['tokens'].get('models', [])})}
        for key, _ in NUMERIC:
            row[key] = describe([get(m, key) for m in ms])
        row['milestones'] = {}
        for mdef in bench_def['milestones']:
            st = [m['milestones'].get(mdef['id'], {}) for m in ms]
            times = [s['t_s'] for s in st if s.get('reached') and s.get('t_s') is not None]
            row['milestones'][mdef['id']] = {'label': mdef['label'], 'reached': sum(bool(s.get('reached')) for s in st),
                                             'of': len(ms), 'median_t_s': statistics.median(times) if times else None}
        rows.append(row)

    (exp_dir / 'summary.json').write_text(json.dumps({'groups': rows, 'failed_trials': failed},
                                                     ensure_ascii=False, indent=2) + '\n')
    with open(exp_dir / 'summary.csv', 'w', newline='') as f:
        w = csv.writer(f)
        w.writerow(['bench', 'profile', 'trials'] + [f'{k}_{s}' for k, _ in NUMERIC for s in ('mean', 'sd', 'n')])
        for r in rows:
            w.writerow([r['bench'], r['profile'], r['trials']] + [r[k][s] for k, _ in NUMERIC for s in ('mean', 'sd', 'n')])

    md = [f'# {exp_dir.name}', '']
    if failed:
        md += [f'失敗した試行: {", ".join(failed)}', '']
    for r in rows:
        md += [f'## {r["bench"]} × {r["profile"]} ({r["trials"]} 試行、モデル: {", ".join(r["models"]) or "—"})', '']
        if r['goal_reached']:
            md += [f'目標に到達した試行: {r["goal_reached"][0]}/{r["goal_reached"][1]}', '']
        md += ['| 指標 | 平均 ± 標準偏差 |', '|---|---|']
        md += [f'| {label} | {fmt(r[key])} |' for key, label in NUMERIC]
        md += ['', '| 段階 | 到達した試行 | 到達までの秒数 (中央値) |', '|---|---|---|']
        for mid, s in r['milestones'].items():
            t = f'{s["median_t_s"]:.0f}' if s['median_t_s'] is not None else '—'
            md.append(f'| {s["label"]} | {s["reached"]}/{s["of"]} | {t} |')
        md.append('')
    (exp_dir / 'summary.md').write_text('\n'.join(md) + '\n')
    return rows


if __name__ == '__main__':
    write(sys.argv[1])
    print((Path(sys.argv[1]) / 'summary.md').read_text())
