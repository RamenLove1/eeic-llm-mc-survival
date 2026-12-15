# eeic-llm 自由課題: 単独プレイヤー自律サバイバル (Mindcraft ベース)

| パス | 内容 |
|---|---|
| `mindcraft/` | [mindcraft-bots/mindcraft](https://github.com/mindcraft-bots/mindcraft) を基盤にした改造版 (git submodule)。タグ `baseline` が比較用の基準点 |
| `server/` | ローカル評価用 Paper 1.21.6 サーバーの設定とスクリプト |

## セットアップ (Ubuntu)

```bash
# Node 22 (nvm), Java 21 が必要
git submodule update --init
(cd mindcraft && npm install)
server/download-paper.sh
server/start.sh        # 停止: server/stop.sh, コンソール: server/cmd.sh "<command>"
```

API キーはリポジトリ外の `~/.config/eeic-llm/keys.env` に置く (コミットしない)。
