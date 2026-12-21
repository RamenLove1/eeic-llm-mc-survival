# eeic-llm 自由課題: 単独プレイヤー自律サバイバル (Mindcraft ベース)

| パス | 内容 |
|---|---|
| `mindcraft/` | [mindcraft-bots/mindcraft](https://github.com/mindcraft-bots/mindcraft) を基盤にした改造版 (git submodule, fork の `work` ブランチ)。本家そのままの状態はタグ `upstream-a678dd2` |
| `profiles/` | 実験条件ごとのボット設定。`baseline-luna.json` が基準条件 (本家 + 講義 API の Luna で動かす最小限の対応。タグ `baseline-luna` はこれを定義した時点の記録) |
| `benches/` | ベンチマーク (課題・ゲームの条件・制限時間・到達段階) |
| `experiments/` | 実験計画 (ベンチマーク × プロファイル × 回数) |
| `settings/` | `common.json`: 全条件に共通する Mindcraft の設定 / `common-profile.json`: 全プロファイル共通の項目 (名前、埋め込み、反射動作、確認付き操作、プロンプトの雛形) |
| `scripts/` | `run-experiment.sh`: 実験の実行 (試行ごとに新しいワールド、結果は `runs/`) / `run-bot.sh`: 開発用サーバーでの手動確認 |
| `docs/` | `experiment-policy.md`: 比較実験の運用ルール / `changes.html`: 基盤からの変更点一覧 / `records.html`: 実験の記録 |
| `server/` | ローカル評価用 Paper 1.21.6 サーバーの設定とスクリプト |

## セットアップ (Ubuntu)

```bash
# Node 22 (nvm), Java 21 が必要
git submodule update --init
scripts/install-mindcraft.sh   # deps/ のロックファイルどおりに npm ci
server/download-paper.sh
server/start.sh        # 停止: server/stop.sh, コンソール: server/cmd.sh "<command>"
```

API キーはリポジトリ外の `~/.config/eeic-llm/keys.env` に置く (コミットしない)。

## 実験

```bash
scripts/run-experiment.sh experiments/baseline.json          # 計画どおりに実行 (未コミットの変更があると拒否)
scripts/run-experiment.sh --bench smoke --profile baseline-luna --repeats 1 --allow-dirty   # 単発の動作確認
```

結果は `runs/<計画>-<日時>/summary.md` (条件ごとの平均・標準偏差、各段階の到達率)。
