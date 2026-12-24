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

結果は `runs/<計画>-<日時>/summary.md` (条件ごとの平均・標準偏差、各段階の到達率)。`runs/` は git に入れない (ログに API のホスト名などが残ることがあるため)。

## 注意: サーバーはローカル専用

`server/` の設定は、同じ PC の中だけで使うためのもの。ボットを接続するためにオフライン認証 (`online-mode=false`) にし、ホワイトリストも使わない代わりに、`server-ip=127.0.0.1` で外からの接続を受け付けないようにしている。この設定のまま `server-ip` を変えて公開しないこと。`server/eula.txt` は作者が [Minecraft の EULA](https://aka.ms/MinecraftEULA) に同意した記録なので、使う人は自分で読んで同意してから起動する。

## 出典とライセンス

- `mindcraft/` は [mindcraft-bots/mindcraft](https://github.com/mindcraft-bots/mindcraft) (MIT License, Copyright (c) 2024 Kolby Nottingham) の改造版。ライセンスの全文は `mindcraft/LICENSE`。論文: [Collaborating Action by Action: A Multi-agent LLM Framework for Embodied Reasoning](https://arxiv.org/abs/2504.17950)
- `settings/common-profile.json` のプロンプト (`conversing`) は、本家の `profiles/defaults/_default.json` の文を並べ替えて使っている (同じく MIT License)。
- `server/` の `bukkit.yml`・`spigot.yml`・`config/` は、[Paper](https://papermc.io/) が生成した既定の設定ファイルをもとにしている。Paper の本体は含まず、公式の配布元から取得する。

## AI の利用

コードと文書の多くは、作者の指示のもとで Claude Code (Anthropic の AI) が書いた。課題の設定、方針の決定は作者が行った。AI が関わったコミットには `Co-Authored-By: Claude` を付けている。
