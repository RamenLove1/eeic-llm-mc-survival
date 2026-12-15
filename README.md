# eeic-llm 自由課題: 単独プレイヤー自律サバイバル (Mindcraft ベース)

| パス | 内容 |
|---|---|
| `mindcraft/` | [mindcraft-bots/mindcraft](https://github.com/mindcraft-bots/mindcraft) を基盤にした改造版 (git submodule, fork の `work` ブランチ)。タグ `baseline-luna` が基準条件 |
| `profiles/` | 実験条件ごとのボット設定。`baseline-luna.json` が基準条件 |
| `scripts/` | `run-bot.sh`: ボット起動とログ記録 (`runs/` に保存) |
| `docs/` | `experiment-policy.md`: 比較実験の運用ルール / `changes.html`: 基盤からの変更点一覧 |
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
