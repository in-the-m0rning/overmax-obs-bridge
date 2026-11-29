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
- Python 3.8 以降（追加パッケージ不要）。exe 版（[exe で動かす](#exe-で動かす)）を使うなら不要

## セットアップ

1. Overmax の ⚙ →「詳細」→「配信・外部アプリ連携」で「リアルタイムデータ共有を有効化」をオンにする（ポートは既定の 30110 のままで OK）
2. `start_bridge.bat`（exe 版は `overmax_obs_bridge.exe`）を実行する（「Overmax に接続しました」と出れば成功）
3. OBS でソースを追加する

| 表示したいもの | OBS のソース | 設定 |
| --- | --- | --- |
| 楽曲カード | ブラウザ | URL `http://127.0.0.1:30250/`、幅 680・高さ 160 |
| 配信レイアウトのパネル | ブラウザ | URL `http://127.0.0.1:30250/panel`、幅 692・高さ 216、位置 X24・Y840 |
| ジャケットだけ | ブラウザ | URL `http://127.0.0.1:30250/?view=jacket`、幅・高さを同じ値に |
| 文字だけ | テキスト (GDI+) | 「ファイルからの読み取り」で `obs_text\now_playing.txt` など |
| ジャケット画像 | 画像 | `obs_text\jacket.jpg`（曲が変わると自動で再読み込み） |

## exe で動かす

Python を入れていない PC で使うときは、1 つの exe にまとめられます。

1. Python 3.8 以降が入っている PC で `build_exe.bat` を実行する（初回は PyInstaller を `build\venv` にダウンロードするのでネット接続が必要）
2. `dist\overmax_obs_bridge.exe` ができるので、好きなフォルダに置いてダブルクリックで起動する。オプションはショートカットのリンク先の後ろに付ける

- `overlay.html` / `panel.html` / `colors.css` は exe に入っています。exe と同じフォルダに同名のファイルを置くと、そちらが優先されます（編集は OBS ソースの「更新」で反映）
- `obs_text/`・`jacket_cache/`・`jackets/`・`bridge_events.log` は exe と同じフォルダに作られます（読み込みもここから）
- ウイルス対策ソフトが PyInstaller 製の exe を誤検知することがあります。その場合は `start_bridge.bat` で Python から動かしてください

## 配信レイアウト用パネル（`panel.html`）

「DJMAX Twitch配信レイアウト」（ネオブルータリズム版）の楽曲情報パネル（692 × 216）と同じデザインで、仮のテキスト部分を実際の楽曲情報に置き換えます。

- OBS: ブラウザソース URL `http://127.0.0.1:30250/panel`、幅 692・高さ 216、位置 X24・Y840（レイアウト背景画像より上に置く）
- パネルの内側は不透明なので、背景画像に入っている `[楽曲タイトル]` などの仮テキストを覆い隠します。外枠の線と色付きの影は背景画像側のものがそのまま見えます
- 表示内容: 傾いた見出しタグ、ジャケット、収録パック名、曲名、作曲者、ボタン数、難易度（NORMAL / HARD / MAXIMUM / SC）、レベル、V-Archive 非公式難易度、自己ベスト
- 収録パック名・ボタン数・難易度は、内容ごとに色を塗り分けます（→「[色分け](#色分けcolorscss)」）
- 曲名と作曲者はパネルの右端まで使えます。長い曲名は自動で縮小します
- V-Archive 非公式難易度はレベルの右に括弧つきで表示します（例: `Lv. 13 (13.4)`）。無い譜面では括弧ごと表示しません
- 自己ベストは下の段の右端に表示します。リザルト画面では今回の RATE に切り替わります
- この欄は、MAX COMBO なら見出しの左に王冠のマークがつき、見出しの地が緑（`#48eeab`）になります。PERFECT PLAY（100.00%）なら赤（`#ff043c`）です。リザルト画面の RATE も同じです
- 見出しタグは選曲画面では CHOOSING、プレイ中は NOW PLAYING、リザルト画面では RESULT、自己ベスト更新時は NEW RECORD!（色が変わって揺れる）になります
- プレイ中かどうかは、Overmax がプレイ画面を認識したときにすぐ切り替えます。プレイ画面を認識できなかったプレイでも、選曲画面から画面認識が途切れて 60 秒たつと NOW PLAYING になります（`--select-grace` で変更）。選曲画面でも認識が数十秒途切れることがあるので、短くしすぎると選曲中に見出しが切り替わります
- 下の段が入りきらない譜面では、余白と文字を自動で少し詰めます
- レイアウトの BEST / DJ POWER 欄は使わず、その場所を曲名の表示に回しています（DJ POWER は Overmax から取得できないため）
- 曲を選ぶ前は「選曲中…」と表示します
- 収録パック名は省略せずに表示します（例: `VE5` → `V EXTENSION 5`、`TQ` → `TECHNIKA TUNE & Q`）。名前はブリッジに入っている対応表から決めます。対応表に無い新しいパックは Overmax の `cache/dlcs.json` の名前を使い（ポータブル版の Overmax では `--overmax-dir` の指定が必要）、それも見つからなければ DLC コードを表示します

| パラメータ | 内容 |
| --- | --- |
| `palette=pop` / `lime` / `pink` / `cyan` | 配色（レイアウトの palette と同じものを指定。既定 `pop`） |
| `accent=6EE7F2` | アクセント色を直接指定（`#` なし） |
| `best=0` | 自己ベストの欄を出さない（リザルト画面の RATE は出る） |
| `result=0` | リザルト画面で結果を表示しない |
| `jacket=0` | ジャケットを表示しない |
| `colors=0` | 色分けをしない（アクセント色 1 色と枠線の表示。BEST 欄の見出しも色を変えない。王冠は出る） |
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
| ボタン数 | 4B・5B・6B・8B ごとの色 |
| 難易度 | NORMAL・HARD・MAXIMUM・SC ごとの色 |
| 収録DLC（DJMAX のパック） | パックごとに、選曲画面でジャケットの右にある帯と同じ色（[Overmax の実測値](https://github.com/orphera/overmax/blob/main/docs/plans/2026-07-21-category-band-analysis-and-detection-spec.md)） |
| 収録DLC（コラボ、TRIBUTE・64514） | ゲームでは共通の色（コラボは灰色、TRIBUTE・64514 はベージュ）なので、パックごとに色を決めています |
| 収録DLC（上のどれでもない新しいパック） | 灰色 |
| BEST / RATE 欄の見出し（パネルのみ） | MAX COMBO は `#48eeab`、PERFECT PLAY（100.00%）は `#ff043c`（`--best-mc` / `--best-pp`） |

実際の色の値は `colors.css` に書いてあります。

- 色を変えるときは、`colors.css` の値を書き換えて保存し、OBS でソースを右クリック →「更新」します（ブリッジの再起動は不要）
- 収録DLC の色は、`colors.css` に `[data-dlc="VE5"] { --c: #FA9B08; }  /* V EXTENSION 5 */` のように 1 パック 1 行で並んでいます。新しいパックに色をつけるときも、同じ形で 1 行追加します。DLC コードは `http://127.0.0.1:30250/state.json` の `dlc` で確認できます

## 出力ファイル（`obs_text/`）

`now_playing.txt`、`title.txt`、`composer.txt`、`chart.txt`、`level.txt`、`floor.txt`、`best_rate.txt`、`dlc.txt`、`result.txt`、`scene.txt`、`jacket.jpg`

## NEW RECORD の判定

リザルト画面で次のどれかに当てはまると NEW RECORD と表示します。

- Overmax が自己ベスト更新（`is_pb`）と判定した
- 今回の RATE が、プレイ開始時点（選曲画面で読み取った）の自己ベストより高い（未プレイ譜面の初クリアを含む）
- 同じリザルト画面の中で一度 NEW RECORD になった

リザルト画面の Rate は `song_detected` からも受け取るので、`play_verified` が届かなくても RESULT を表示します。画面認識が一瞬 Unknown になっても、最後に認識した画面（`display_scene`）で表示を続けます。ブリッジの画面には判定理由（例: `前回ベスト 99.12% から更新`）が出ます。

RATE が 80% 未満のプレイは、Overmax が有効な結果として扱わないため、曲や RATE が届きません。この場合も、リザルト画面にいる間は RESULT と表示し、RATE は「—」にします（NEW RECORD の判定はできません）。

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
| `--select-grace 秒` | 選曲画面から画面認識が途切れてこの秒数たったらプレイ中（NOW PLAYING）とみなす。0 でしない（既定 60） |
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
