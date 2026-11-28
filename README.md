# overmax-obs-bridge

[Overmax](https://github.com/orphera/overmax) が認識した DJMAX RESPECT V の楽曲情報を、OBS に表示するためのブリッジです。

曲名・作曲者・収録DLC・ボタン数と難易度・レベル・V-Archive 非公式難易度・自己ベスト・ジャケット画像を、ブラウザソース・テキストソース・画像ソースで表示できます。ブラウザソースでは、収録DLC・ボタン数・難易度を内容ごとに色分けします。リザルト画面では今回のスコアと NEW RECORD を表示します。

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
| 配信レイアウトのパネル | ブラウザ | URL `http://127.0.0.1:30250/panel`、幅 692・高さ 216、位置 X24・Y840 |
| ジャケットだけ | ブラウザ | URL `http://127.0.0.1:30250/?view=jacket`、幅・高さを同じ値に |
| 文字だけ | テキスト (GDI+) | 「ファイルからの読み取り」で `obs_text\now_playing.txt` など |
| ジャケット画像 | 画像 | `obs_text\jacket.jpg`（曲が変わると自動で再読み込み） |

## 配信レイアウト用パネル（`panel.html`）

「DJMAX Twitch配信レイアウト」（ネオブルータリズム版）の楽曲情報パネル（692 × 216）と同じデザインで、仮のテキスト部分を実際の楽曲情報に置き換えます。

- OBS: ブラウザソース URL `http://127.0.0.1:30250/panel`、幅 692・高さ 216、位置 X24・Y840（レイアウト背景画像より上に置く）
- パネルの内側は不透明なので、背景画像に入っている `[楽曲タイトル]` などの仮テキストを覆い隠します。外枠の線と色付きの影は背景画像側のものがそのまま見えます
- 表示内容: 傾いた見出しタグ、ジャケット、収録パック名、曲名、作曲者、ボタン数、難易度（NORMAL / HARD / MAXIMUM / SC）、レベル、V-Archive 非公式難易度、自己ベスト
- 収録パック名・ボタン数・難易度は、内容ごとに色を塗り分けます（→「[色分け](#色分けcolorscss)」）
- 曲名と作曲者はパネルの右端まで使えます。長い曲名は自動で縮小します
- V-Archive 非公式難易度はレベルの右に括弧つきで表示します（例: `Lv. 13 (13.4)`）。無い譜面では括弧ごと表示しません
- 自己ベストは下の段の右端に表示します（MAX COMBO なら見出しの下に表示）。リザルト画面では今回の RATE に切り替わります
- 見出しタグは通常 NOW PLAYING、リザルト画面では RESULT、自己ベスト更新時は NEW RECORD!（色が変わって揺れる）になります
- 下の段が入りきらない譜面では、余白と文字を自動で少し詰めます
- レイアウトの BEST / DJ POWER 欄は使わず、その場所を曲名の表示に回しています（DJ POWER は Overmax から取得できないため）
- 曲を選ぶ前は「選曲中…」と表示します。収録パック名は Overmax が保存している `cache/dlcs.json` から読み込みます

| パラメータ | 内容 |
| --- | --- |
| `palette=pop` / `lime` / `pink` / `cyan` | 配色（レイアウトの palette と同じものを指定。既定 `pop`） |
| `accent=6EE7F2` | アクセント色を直接指定（`#` なし） |
| `best=0` | 自己ベストの欄を出さない（リザルト画面の RATE は出る） |
| `result=0` | リザルト画面で結果を表示しない |
| `jacket=0` | ジャケットを表示しない |
| `colors=0` | 色分けをしない（アクセント色 1 色と枠線の表示） |
| `debug=1` | 未接続・未検出のときに状態を表示 |

## オーバーレイの URL パラメータ

| パラメータ | 内容 |
| --- | --- |
| `jacket=0` | ジャケットを表示しない |
| `view=jacket` | ジャケットだけを表示 |
| `compact=1` | 1 行表示 |
| `align=right` | 右寄せ（ジャケットも右側） |
| `best=0` | 自己ベストを隠す |
| `floor=0` | V-Archive 非公式難易度を隠す |
| `dlc=0` | 収録DLC を隠す（`compact=1` のときは常に隠れる） |
| `colors=0` | ボタン数・収録DLC を色分けしない（難易度の色分けは残る） |
| `result=0` | リザルト画面での結果表示をしない |
| `scenes=Freestyle,Gameplay` | 指定したシーンのときだけ表示 |
| `debug=1` | 未接続・未検出のときに状態メッセージを表示 |

サイズや文字の色は `overlay.html` 先頭の `:root` の変数で、ボタン数・難易度・収録DLC の色は `colors.css` で変更できます。

## 色分け（`colors.css`）

オーバーレイとパネルで共通の色の設定です。文字の色（黒か白）は、地の色の明るさに合わせて自動で切り替わります。テキストソース（`obs_text/*.txt`）は色分けされません。

| 区分 | 色 |
| --- | --- |
| ボタン数 | 4B ミント／5B 青／6B 橙／8B 藍 |
| 難易度 | NORMAL 黄／HARD 橙／MAXIMUM 赤／SC 紫 |
| 基本収録（RESPECT, RESPECT/V, CLEAR PASS） | 白 |
| PORTABLE 1〜3 | 水色 |
| 旧作（TRILOGY, CLAZZIQUAI, BLACK SQUARE, EMOTIONAL S., TECHNIKA 1〜3, TECHNIKA T & Q） | 橙 |
| V EXTENSION | ライム |
| V LIBERTY | ピンク |
| TRIBUTE・64514 | 薄紫 |
| コラボ（上のどれにも当たらない DLC） | 黄 |

- 色を変えるときは、`colors.css` 先頭の `:root` の値を書き換えて保存し、OBS でソースを右クリック →「更新」します（ブリッジの再起動は不要）
- V EXTENSION・V LIBERTY・PORTABLE・TRIBUTE / 64514 は DLC コードの先頭で判定するので、今後出るパックも自動でシリーズの色になります
- パックごとに色を変えたいときは、`colors.css` の末尾に `[data-dlc="BA"] { --c: #3FB6FF; }` のように追加します。DLC コードは `http://127.0.0.1:30250/state.json` の `dlc` で確認できます

## 出力ファイル（`obs_text/`）

`now_playing.txt`、`title.txt`、`composer.txt`、`chart.txt`、`level.txt`、`floor.txt`、`best_rate.txt`、`dlc.txt`、`result.txt`、`scene.txt`、`jacket.jpg`

## NEW RECORD の判定

リザルト画面で次のどれかに当てはまると NEW RECORD と表示します。

- Overmax が自己ベスト更新（`is_pb`）と判定した
- 今回の RATE が、プレイ開始時点（選曲画面で読み取った）の自己ベストより高い（未プレイ譜面の初クリアを含む）
- 同じリザルト画面の中で一度 NEW RECORD になった

リザルト画面の Rate は `song_detected` からも受け取るので、`play_verified` が届かなくても RESULT を表示します。画面認識が一瞬 Unknown になっても、最後に認識した画面（`display_scene`）で表示を続けます。ブリッジの画面には判定理由（例: `前回ベスト 99.12% から更新`）が出ます。

表示がおかしいときは、ブリッジと同じフォルダの `bridge_events.log` に Overmax から届いたイベントが記録されているので、原因の確認に使えます。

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
| `--no-event-log` | 受信したイベントを `bridge_events.log` に記録しない |

## HTTP エンドポイント

| パス | 内容 |
| --- | --- |
| `/` | オーバーレイ HTML |
| `/panel` | 配信レイアウト用パネル |
| `/colors.css` | 色分けの設定（両方の HTML が読み込む） |
| `/state.json` | 現在の状態（接続・シーン・楽曲・リザルト） |
| `/jacket/{song_id}.jpg` | 曲ごとのジャケット |
| `/jacket/current.jpg` | 現在の曲のジャケット |

## うまく表示されないとき

### リザルト画面で RESULT / NEW RECORD に切り替わらない

Overmax がリザルト画面を認識できていない可能性があります。Overmax は画面に映っているものをそのまま取り込んで判定するため、ゲーム画面の上に重なって描かれるものがあると、その部分を読めません。

- **Steam オーバーレイの FPS 表示**が原因になることがあります。リザルト画面では画面上部の色の帯とジャケットで判定しているので、FPS 表示がそこに重なると認識できなくなります。Steam の設定（ゲーム中）で FPS カウンターの表示位置を変えるか、オフにしてください
- 同じように、パフォーマンス表示や配信コメント表示などのオーバーレイがゲーム画面に重なっていないかも確認してください
- 選曲画面の曲情報は表示されるのにリザルトだけ切り替わらない場合は、まずこれを疑ってください

認識できているかは、ブリッジの画面に `リザルト: 99.30% → NEW RECORD（…）` のような行が出るか、`bridge_events.log` に `"scene": "ResultFreestyle"` が記録されるかで確認できます。

### OBS でパネルがつぶれて表示される

ブラウザソースを追加したあとにドラッグで大きさを変えると、縦横で違う倍率がかかったまま残ります。ソースを右クリック →「変換」→「変換をリセット」（Ctrl+R）で等倍に戻し、「変換の編集」（Ctrl+E）で位置を指定し直してください。

## 動作確認について

Overmax v0.4.2 と同じ IPC サーバーコードをソースからビルドし、テスト用の楽曲データで通しの動作（検出・リザルト・自己ベスト・再接続・ジャケット取得とキャッシュ）を確認しています。実際の DJMAX と Windows 環境での確認、および V-Archive の実際の画像 URL からの取得は未確認です。

## 謝辞

- [Overmax](https://github.com/orphera/overmax)（楽曲の認識と IPC）
- [V-Archive](https://v-archive.net)（楽曲データとジャケット画像）
