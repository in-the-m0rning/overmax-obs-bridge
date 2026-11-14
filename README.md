# overmax-obs-bridge

[Overmax](https://github.com/orphera/overmax) が認識した DJMAX RESPECT V の楽曲情報を、OBS に表示するためのブリッジです。

曲名・作曲者・ボタン数と難易度・レベル・V-Archive 非公式難易度・自己ベスト・ジャケット画像を、ブラウザソース・テキストソース・画像ソースで表示できます。リザルト画面では今回のスコアと NEW RECORD を表示します。

## なぜブリッジが必要か

Overmax（v0.4.1 以降）はローカル IPC（SSE `GET /events` と JSON-RPC `POST /rpc`）を提供していますが、レスポンスに CORS ヘッダーが付かないため、OBS のブラウザソースから直接接続するとブロックされます。このスクリプトが Overmax のイベントを受け取り、同一オリジンで HTML・JSON・画像を配信します。

```
Overmax (127.0.0.1:30110) --SSE/RPC--> overmax_obs_bridge.py (127.0.0.1:30250) --> OBS
```

## 必要なもの

- Windows 10 以降
- Overmax v0.4.1 以降
- Python 3.8 以降（追加パッケージ不要）

## セットアップ

1. Overmax の ⚙ →「詳細」→「配信・外部アプリ連携」で「リアルタイムデータ共有を有効化」をオンにする（ポートは既定の 30110 のままで OK）
2. `start_bridge.bat` を実行する（「Overmax に接続しました」と出れば成功）
3. OBS でソースを追加する

| 表示したいもの | OBS のソース | 設定 |
| --- | --- | --- |
| 楽曲カード | ブラウザ | URL `http://127.0.0.1:30250/`、幅 680・高さ 160 |
| ジャケットだけ | ブラウザ | URL `http://127.0.0.1:30250/?view=jacket`、幅・高さを同じ値に |
| 文字だけ | テキスト (GDI+) | 「ファイルからの読み取り」で `obs_text\now_playing.txt` など |
| ジャケット画像 | 画像 | `obs_text\jacket.jpg`（曲が変わると自動で再読み込み） |

## オーバーレイの URL パラメータ

| パラメータ | 内容 |
| --- | --- |
| `jacket=0` | ジャケットを表示しない |
| `view=jacket` | ジャケットだけを表示 |
| `compact=1` | 1 行表示 |
| `align=right` | 右寄せ（ジャケットも右側） |
| `best=0` | 自己ベストを隠す |
| `floor=0` | V-Archive 非公式難易度を隠す |
| `result=0` | リザルト画面での結果表示をしない |
| `scenes=Freestyle,Gameplay` | 指定したシーンのときだけ表示 |
| `debug=1` | 未接続・未検出のときに状態メッセージを表示 |

色やサイズは `overlay.html` 先頭の `:root` の変数で変更できます。

## 出力ファイル（`obs_text/`）

`now_playing.txt`、`title.txt`、`composer.txt`、`chart.txt`、`level.txt`、`floor.txt`、`best_rate.txt`、`dlc.txt`、`result.txt`、`scene.txt`、`jacket.jpg`

## ジャケット画像

- V-Archive（`https://v-archive.net/s3/images/jackets/{song_id}.jpg`）から曲ごとに 1 回だけ取得し、`jacket_cache/` に保存します。
- `jackets/{song_id}.jpg` を置くと、その画像が優先されます。曲 ID は `http://127.0.0.1:30250/state.json` の `song_id` で確認できます。
- 取得できない曲は空枠になり、`jacket.jpg` は削除されます。

## コマンドラインオプション

| オプション | 内容 |
| --- | --- |
| `--overmax-dir DIR` | Overmax のデータフォルダ（ポータブル版は overmax.exe のある場所）。省略時は `%LOCALAPPDATA%\Overmax` などを自動探索 |
| `--overmax-port N` | Overmax の IPC ポートを直接指定 |
| `--port N` | ブリッジの待ち受けポート（既定 30250） |
| `--text-dir DIR` | テキスト・画像の出力先（既定 `obs_text`） |
| `--no-text` | テキスト・画像ファイルを出力しない |
| `--no-jacket-download` | ジャケットをネットから取得しない |
| `--jacket-url URL` | ジャケットの取得元（`{song_id}` が曲 ID に置き換わる） |

## HTTP エンドポイント

| パス | 内容 |
| --- | --- |
| `/` | オーバーレイ HTML |
| `/state.json` | 現在の状態（接続・シーン・楽曲・リザルト） |
| `/jacket/{song_id}.jpg` | 曲ごとのジャケット |
| `/jacket/current.jpg` | 現在の曲のジャケット |

## 動作確認について

Overmax v0.4.2 と同じ IPC サーバーコードをソースからビルドし、テスト用の楽曲データで通しの動作（検出・リザルト・自己ベスト・再接続・ジャケット取得とキャッシュ）を確認しています。実際の DJMAX と Windows 環境での確認、および V-Archive の実際の画像 URL からの取得は未確認です。

## 謝辞

- [Overmax](https://github.com/orphera/overmax)（楽曲の認識と IPC）
- [V-Archive](https://v-archive.net)（楽曲データとジャケット画像）
