# オプションと出力の一覧

## コマンドラインオプション

| オプション | 内容 |
| --- | --- |
| `--overmax-dir DIR` | overmax.exe のあるフォルダ（`bridge.ini` の `overmax_dir` より優先）。どちらも無ければ `%LOCALAPPDATA%\Overmax` などを自動探索。Overmax が起動していなければ、ここの overmax.exe を起動する（→「[Overmax を一緒に起動する](setup.md#overmax-を一緒に起動する)」） |
| `--no-overmax-launch` | Overmax が起動していなくても、ブリッジから起動しない |
| `--overmax-port N` | Overmax の IPC ポートを直接指定 |
| `--port N` | ブリッジの待ち受けポート（既定 30250） |
| `--text-dir DIR` | テキスト・画像の出力先（既定 `obs_text`） |
| `--html PATH` | `http://127.0.0.1:30250/` で配信する HTML（既定 `overlay.html`） |
| `--no-text` | テキスト・画像ファイルを出力しない |
| `--no-jacket-download` | ジャケットをネットから取得しない |
| `--jacket-url URL` | ジャケットの取得元（`{song_id}` が曲 ID に置き換わる） |
| `--select-grace 秒` | 選曲画面から画面認識が途切れてこの秒数たったらプレイ中（NOW PLAYING）とみなす。0 でしない（既定 0） |
| `--no-event-log` | 受信したイベントを `bridge_events.log` に記録しない |
| `--records-csv PATH` | プレイ記録の CSV の保存先（既定 `play_records.csv`） |
| `--no-record` | プレイ記録を保存しない（[プレイ履歴](panels.md#プレイ履歴)には、起動してからのプレイが出る） |
| `--no-ocr` | リザルト画面の OCR をしない（Overmax から取れる列だけ記録） |
| `--ocr-window TITLE` | OCR とスクリーンショットでキャプチャするゲームのウィンドウ名（既定 `DJMAX RESPECT V`） |
| `--ocr-test IMAGE` | スクリーンショットを OCR して結果を表示し、終了する |
| `--screenshot-dir DIR` | NEW RECORD のリザルト画面の保存先（既定 `screenshots`） |
| `--no-screenshot` | NEW RECORD のときにリザルト画面のスクリーンショットを保存しない |
| `--varchive-config PATH` | DJ CLASS・DJ POWER の設定ファイル（既定 `varchive.json`） |
| `--varchive-nickname NAME` | V-Archive のニックネーム（`varchive.json` より優先） |
| `--varchive-token TOKEN` | V-Archive Open API の照会トークン（`varchive.json` より優先） |
| `--djclass-interval 秒` | DJ CLASS・DJ POWER を問い合わせ直す間隔（最小 60、既定 600） |
| `--no-djclass` | DJ CLASS と譜面ごとの DJ POWER を取得しない |

## 出力ファイル（`obs_text/`）

`now_playing.txt`、`title.txt`、`composer.txt`、`chart.txt`、`level.txt`、`floor.txt`、`best_rate.txt`、`dj_power.txt`（[譜面ごとの DJ POWER](djclass.md#譜面ごとの-dj-power)。V-Archive の設定をしたときだけ）、`dlc.txt`、`result.txt`、`scene.txt`、`dj_class.txt`（[DJ CLASS](djclass.md#dj-classdjclasshtml) を設定したときだけ）、`session_plays.txt`・`session_notes.txt`・`session_rate.txt`・`session_judge.txt`（[セッションの累計](records.md#セッションの累計)。OCR が使えるときだけ）、`jacket.jpg`

## HTTP エンドポイント

| パス | 内容 |
| --- | --- |
| `/` | オーバーレイ HTML |
| `/panel` | 配信レイアウト用パネル |
| `/panel-vertical` | 縦画面レイアウト用パネル |
| `/djclass` | 今のボタン数の DJ CLASS |
| `/djclass-vertical` | 今のボタン数の DJ CLASS（縦画面レイアウト用） |
| `/session` | セッションの累計（ノート数・RATE・判定の割合） |
| `/colors.css` | 色分けの設定（すべての HTML が読み込む） |
| `/themes.css` | Windows 風の配信レイアウト用の見た目（パネルの HTML が読み込む） |
| `/history.css`・`/history.js` | プレイ履歴の見た目と処理（楽曲情報パネルの横・縦が読み込む） |
| `/state.js` | 状態を受け取る処理（すべての HTML が読み込む） |
| `/common.js` | URL パラメータ・色分け・ジャケットなどの共通の処理（すべての HTML が読み込む） |
| `/panel.js`・`/djclass.js` | 楽曲情報パネル・DJ CLASS パネルの処理（それぞれの横・縦が読み込む） |
| `/ws` | 状態が変わるたびに `/state.json` と同じ内容を送る WebSocket |
| `/state.json` | 現在の状態（接続・シーン・楽曲・リザルト・DJ CLASS・セッションの累計・プレイ履歴） |
| `/jacket/{song_id}.jpg` | 曲ごとのジャケット |
| `/jacket/current.jpg` | 現在の曲のジャケット |
| `/emblem/{ランク}.png` | DJ CLASS のエンブレム（`djclass_emblems/` に置いたもの） |

`/state.json` と `/ws` の内容は、このブリッジが配信したページと、ブラウザ以外（`curl` など）からだけ読めます。ほかのサイトや、別に開いた HTML ファイルのページからは読めません（ブラウザで開いたサイトに、ニックネームやプレイの内容を読まれないようにするため）。自作の HTML を使うときは `--html` で指定してください。

ブラウザソースの表示は、`/ws` からの通知ですぐに切り替わります。`/ws` につながらないときは、`/state.json` を `poll` の間隔で確認します。

`/ws` と、HTML が読み込む共通の JS・CSS（`/state.js`・`/common.js` など）は、対応した版のブリッジだけが配信します。`git pull` したあとは、ブリッジを起動し直してください（exe 版は再ビルド）。古い版のブリッジが動いたままだと、パネルに何も表示されません。

OBS のブラウザソースは、一度読み込んだページを使い続けます。ブリッジを起動し直したときに HTML・CSS・JS が変わっていれば、開いているページは自動で読み直します（`/state.json` の `web_version` で見分けます）。この機能が入る前の版のページを開いたままのときだけは、OBS を再起動するか、ソースを右クリック →「更新」してください。更新するまでは、見出しは HISTORY なのに中身が曲情報のまま、というように古い表示が残ります。

## 通信する相手と、保存するもの

| 相手 | 送るもの | 止めるには |
| --- | --- | --- |
| Overmax（同じ PC） | 曲 ID（楽曲情報の問い合わせ） | — |
| V-Archive（`v-archive.net`） | 曲 ID（ジャケット画像の取得）。`varchive.json` を置いたときは、ニックネームかトークンも（DJ CLASS・DJ POWER の取得） | `--no-jacket-download` / `--no-djclass` |
| Google Fonts（`fonts.googleapis.com` など） | なし（OBS のブラウザソースがフォントを読み込む） | — |

- ブリッジは `127.0.0.1` で待ち受けるので、ほかの PC からは接続できません
- プレイ記録・スクリーンショット・読み取りに失敗した画面（`ocr_failed/`）・ログは、ブリッジと同じフォルダに保存するだけで、どこにも送りません
- ゲームのウィンドウが見つからないときは、メインモニター全体を撮ります。スクリーンショットと `ocr_failed/` の画像を人に見せるときは、ほかのものが写っていないか確かめてください
