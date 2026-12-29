# overmax-obs-bridge

[Overmax](https://github.com/orphera/overmax) が認識した DJMAX RESPECT V の楽曲情報を、OBS に表示するためのブリッジです。

曲名・作曲者・収録DLC・ボタン数と難易度・レベル・V-Archive 非公式難易度・自己ベスト・ジャケット画像を、ブラウザソース・テキストソース・画像ソースで表示できます。ブラウザソースでは、収録DLC・ボタン数・難易度を内容ごとに色分けします。リザルト画面では今回のスコアと NEW RECORD を表示します。自己ベストを更新したときは、リザルト画面のスクリーンショットを自動で保存します。V-Archive のニックネームを設定すると、今プレイしているボタン数の DJ CLASS と、譜面ごとの DJ POWER も表示できます。

## なぜブリッジが必要か

Overmax（v0.4.1 以降）はローカル IPC（SSE `GET /events` と JSON-RPC `POST /rpc`）を提供していますが、レスポンスに CORS ヘッダーが付かないため、OBS のブラウザソースから直接接続するとブロックされます。このスクリプトが Overmax のイベントを受け取り、同一オリジンで HTML・JSON・画像を配信します。

```
Overmax (127.0.0.1:30110) --SSE/RPC--> overmax_obs_bridge.py (127.0.0.1:30250) --> OBS
```

## 必要なもの

- Windows 10 以降
- Overmax v0.4.1 以降
- Python 3.8 以降（OBS 表示だけなら追加パッケージ不要）。exe 版（[exe で動かす](#exe-で動かす)）を使うなら不要
- プレイ記録にスコア・判定数・DJ POWER を入れたい場合のみ、追加パッケージ（[OCR の準備](#ocr-の準備)を参照。Python 3.12 まで。exe 版には入っているので不要）

## セットアップ

1. Overmax の ⚙ →「詳細」→「配信・外部アプリ連携」で「リアルタイムデータ共有を有効化」をオンにする（ポートは既定の 30110 のままで OK）
2. `start_bridge.bat`（exe 版は `overmax_obs_bridge.exe`）を実行する（「Overmax に接続しました」と出れば成功）。`bridge.ini` に Overmax の場所を書いておくと、Overmax が起動していないときはブリッジが起動します（→「[Overmax を一緒に起動する](#overmax-を一緒に起動する)」）
3. OBS でソースを追加する

| 表示したいもの | OBS のソース | 設定 |
| --- | --- | --- |
| 楽曲カード | ブラウザ | URL `http://127.0.0.1:30250/`、幅 680・高さ 160 |
| 配信レイアウトのパネル | ブラウザ | URL `http://127.0.0.1:30250/panel`、幅 692・高さ 216、位置 X24・Y840 |
| 縦画面レイアウトのパネル | ブラウザ | URL `http://127.0.0.1:30250/panel-vertical`、幅 720・高さ 320、位置 X20・Y0（縦キャンバス 1080×1920） |
| ジャケットだけ | ブラウザ | URL `http://127.0.0.1:30250/?view=jacket`、幅・高さを同じ値に |
| 配信レイアウトの DJ CLASS パネル | ブラウザ | URL `http://127.0.0.1:30250/djclass`、幅 440・高さ 216、位置 X1456・Y840（[DJ CLASS](#dj-classdjclasshtml) の設定が必要） |
| 縦画面レイアウトの DJ CLASS パネル | ブラウザ | URL `http://127.0.0.1:30250/djclass-vertical`、幅 300・高さ 320、位置 X760・Y0（縦キャンバス 1080×1920。[DJ CLASS](#dj-classdjclasshtml) の設定が必要） |
| セッションの累計パネル | ブラウザ | URL `http://127.0.0.1:30250/session`、幅 440・高さ 216（→「[累計のパネル](#累計のパネルsessionhtml)」） |
| 上の 5 つのパネルの Aero ガラス版 | ブラウザ | URL に `?theme=aero` をつける。大きさと位置も変わる（→「[Aero ガラス版の配信レイアウト](#aero-ガラス版の配信レイアウトthemeaero)」） |
| 上の 5 つのパネルの Windows 95/98・XP・Vista 風 | ブラウザ | URL に `?theme=win9x`・`?theme=winxp`・`?theme=winvista` をつける。大きさと位置は Aero ガラス版と同じ（→「[Windows 95/98・XP・Vista 風の配信レイアウト](#windows-9598xpvista-風の配信レイアウトthemewin9x--winxp--winvista)」） |
| 文字だけ | テキスト (GDI+) | 「ファイルからの読み取り」で `obs_text\now_playing.txt` など |
| ジャケット画像 | 画像 | `obs_text\jacket.jpg`（曲が変わると自動で再読み込み） |

## exe で動かす

Python を入れていない PC で使うときは、1 つの exe にまとめられます。

1. Python 3.8〜3.12 が入っている PC で `build_exe.bat` を実行する（初回は PyInstaller と OCR のパッケージ（約 300 MB）を `build\venv` にダウンロードするのでネット接続が必要）。Python 3.13 以降しか無い PC でもビルドはできますが、OCR の入っていない exe になります（最後に `OCR: NOT included` と表示されます）
2. `dist\overmax_obs_bridge.exe` ができるので、好きなフォルダに置いてダブルクリックで起動する。オプションはショートカットのリンク先の後ろに付ける

- `web/` フォルダの HTML・CSS と `song_titles.json` は exe に入っています。exe と同じフォルダに同名のファイル（`panel.html` など。`web/` フォルダは作らずに直接）を置くと、そちらが優先されます（編集は OBS ソースの「更新」で反映）
- `obs_text/`・`jacket_cache/`・`jackets/`・`bridge_events.log`・`play_records.csv`・`screenshots/` は exe と同じフォルダに作られます（読み込みもここから）。Overmax の場所を書く設定ファイル `bridge.ini` も、最初に起動したときに exe と同じフォルダに作られます。DJ CLASS の設定ファイル `varchive.json` とエンブレム画像のフォルダ `djclass_emblems/` も exe と同じフォルダに置きます
- [プレイ記録](#プレイ記録csv)用の OCR も exe に入っています（そのため exe は約 100 MB あります）。Python や追加パッケージを入れなくても、スコア・判定数・DJ POWER まで記録されます。起動時に `OCR 無効（この exe には OCR が入っていません）` と出るときは、OCR を入れられずにビルドされた exe なので、Python 3.8〜3.12 のある PC でビルドし直してください
- ウイルス対策ソフトが PyInstaller 製の exe を誤検知することがあります。その場合は `start_bridge.bat` で Python から動かしてください

## ファイルの構成

| ファイル・フォルダ | 内容 |
| --- | --- |
| `start_bridge.bat` / `overmax_obs_bridge.py` | ブリッジの起動 |
| `web/` | 配信する HTML・CSS（`overlay.html` / `panel.html` / `panel_vertical.html` / `djclass.html` / `djclass_vertical.html` / `session.html` / `colors.css` / `themes.css`） |
| `song_titles.json` | [曲名の表記](#曲名の表記song_titlesjson)の対応表 |
| `varchive.example.json` | [DJ CLASS](#dj-classdjclasshtml) の設定ファイルの見本 |
| `bridge/` | ブリッジ本体のプログラム |
| `build_exe.bat` / `requirements-ocr.txt` | [exe のビルド](#exe-で動かす) / [OCR](#ocr-の準備) の追加パッケージ |

設定ファイル（`bridge.ini`・`varchive.json`）、`djclass_emblems/`・`jackets/`、出力されるファイルは、`start_bridge.bat` と同じフォルダに置かれます。このあとの説明に出てくる HTML・CSS は、すべて `web/` の中のファイルです。

## Overmax を一緒に起動する

ブリッジを起動したときに Overmax が起動していなければ、ブリッジが Overmax（`overmax.exe`）を起動します。

1. ブリッジを一度起動すると、ブリッジ（exe 版は exe）と同じフォルダに `bridge.ini` ができます
2. `bridge.ini` をメモ帳などで開き、`overmax_dir` に `overmax.exe` のあるフォルダを書いて、UTF-8 で保存します（メモ帳の既定の保存で OK）

   ```ini
   [bridge]
   overmax_dir = D:\Games\overmax
   ```

3. ブリッジを起動し直します。`Overmax を起動しました: …` と出れば成功です

- パスの `\` はそのまま書きます。エクスプローラーで `overmax.exe` を右クリックし、「パスのコピー」で得た `"D:\Games\overmax\overmax.exe"` をそのまま貼り付けてもかまいません
- `overmax_dir` が空のときは、`%LOCALAPPDATA%\Overmax` とブリッジと同じフォルダに `overmax.exe` があれば、それを起動します
- `--overmax-dir` を付けて起動したときは、`bridge.ini` より優先します（このとき `bridge.ini` は読まず、作りもしません）
- Overmax がすでに起動していれば何もしません（二重に起動しません）。ブリッジを閉じても、起動した Overmax は終了しません
- Overmax を起動したあと、接続できるまで 30 秒は「Overmax に接続できません」を出さずに待ちます（Overmax は起動時に更新を確かめるため、すぐには接続できません）
- 起動させたくないときは `--no-overmax-launch` を付けます
- `overmax.exe` が見つからないときは、ブリッジの画面に案内を出して、Overmax を起動せずに続けます

## 配信レイアウト用パネル（`panel.html`）

「DJMAX Twitch配信レイアウト」（ネオブルータリズム版）の楽曲情報パネル（692 × 216）と同じデザインで、仮のテキスト部分を実際の楽曲情報に置き換えます。

- OBS: ブラウザソース URL `http://127.0.0.1:30250/panel`、幅 692・高さ 216、位置 X24・Y840（レイアウト背景画像より上に置く）
- パネルの内側は不透明なので、背景画像に入っている `[楽曲タイトル]` などの仮テキストを覆い隠します。外枠の線と色付きの影は背景画像側のものがそのまま見えます
- 表示内容: 傾いた見出しタグ、ジャケット、収録パック名、曲名、作曲者、ボタン数、難易度（NORMAL / HARD / MAXIMUM / SC）、レベル、V-Archive 非公式難易度、自己ベスト
- 収録パック名は、ゲームの選曲画面と同じ見た目のバッジで表示します。オリジナルDLC は画面上部のパック名のタブ（右端が斜めの帯）、コラボと PLI はジャケットの BPM の下に出る作品名（黒地に色つきの枠と文字）に合わせています
- 収録パック名・ボタン数・難易度は、内容ごとに色を塗り分けます（→「[色分け](#色分けcolorscss)」）
- 曲名と作曲者はパネルの右端まで使えます。長い曲名は自動で縮小します
- V-Archive 非公式難易度はレベルの右に括弧つきで表示します（例: `Lv. 13 (13.4)`）。無い譜面では括弧ごと表示しません
- 自己ベストは下の段の右端に表示します。リザルト画面では今回の RATE に切り替わります
- MAX COMBO のときと PERFECT PLAY（100.00%）のときは、この欄の左に、ゲームの選曲画面と同じ見た目のマークを表示します（ゲームの画像ではなく、似せて描いたもの）。リザルト画面の RATE も同じです
- 見出しタグは選曲画面では CHOOSING、プレイ中は NOW PLAYING、リザルト画面では RESULT、自己ベスト更新時は NEW RECORD!（色が変わって揺れる）になります
- 見出しタグのフォントは Bauhaus 93 です（Microsoft Office などで Windows に入るフォント。インストールされていなければ Archivo Black で表示されます）。DJ CLASS パネルのタグも同じです
- NOW PLAYING には、Overmax がプレイ画面を認識したときに切り替わります。ゲーム以外のウィンドウを操作しているあいだは Overmax の画面認識が止まりますが、見出しは最後に認識した画面のままです。ブリッジを起動してからまだ画面を認識していないときは CHOOSING になります
- プレイ中も CHOOSING のままになる（Overmax がプレイ画面を認識できない）環境では、`--select-grace 60` をつけると、選曲画面から画面認識が途切れて 60 秒たったときに NOW PLAYING にします。ただし、選曲画面のまま 60 秒以上ほかのウィンドウを操作したときも NOW PLAYING になります
- 下の段が入りきらない譜面では、余白と文字を自動で少し詰めます
- V-Archive のニックネームを設定すると（→「[設定](#設定)」）、自己ベストの欄のすぐ上に、その譜面の DJ POWER を表示します（→「[譜面ごとの DJ POWER](#譜面ごとの-dj-power)」）。設定していなければ欄ごと出しません
- 曲を選ぶ前は「選曲中…」と表示します
- 収録パック名は省略せずに表示します（例: `VE5` → `V EXTENSION 5`、`TQ` → `TECHNIKA TUNE & Q`）。名前はブリッジに入っている対応表から決めます。対応表に無い新しいパックは Overmax の `cache/dlcs.json` の名前を使い（ポータブル版の Overmax では `bridge.ini` の [`overmax_dir`](#overmax-を一緒に起動する) の設定が必要）、それも見つからなければ DLC コードを表示します

| パラメータ | 内容 |
| --- | --- |
| `palette=pop` / `lime` / `pink` / `cyan` | 配色（レイアウトの palette と同じものを指定。既定 `pop`） |
| `accent=6EE7F2` | アクセント色を直接指定（`#` なし） |
| `best=0` | 自己ベストの欄を出さない（リザルト画面の RATE は出る） |
| `power=0` | 譜面ごとの DJ POWER の欄を出さない |
| `result=0` | リザルト画面で結果を表示しない |
| `jacket=0` | ジャケットを表示しない |
| `colors=0` | 色分けをしない（アクセント色 1 色と枠線の表示。MAX COMBO / PERFECT PLAY のマークは変わらない） |
| `theme=aero` | [Aero ガラス版の配信レイアウト](#aero-ガラス版の配信レイアウトthemeaero)用の見た目にする |
| `theme=win9x` / `winxp` / `winvista` | [Windows 95/98・XP・Vista 風の配信レイアウト](#windows-9598xpvista-風の配信レイアウトthemewin9x--winxp--winvista)用の見た目にする |
| `debug=1` | 未接続・未検出のときに状態を表示 |
| `poll=400` | ブリッジに状態を確認する間隔（ミリ秒。既定 400、最小 150） |

## 縦画面レイアウト用パネル（`panel_vertical.html`）

「DJMAX Twitch配信レイアウト」の縦画面（Twitch のデュアルフォーマット配信用、キャンバス 1080×1920）にある楽曲情報パネル（720 × 300、位置 X20・Y20。右隣は [DJ CLASS パネル](#縦画面レイアウト用の-dj-class-パネルdjclass_verticalhtml)）を置き換えます。表示する内容・見出しタグの切り替え・色分け・URL パラメータは、[配信レイアウト用パネル](#配信レイアウト用パネルpanelhtml)と同じです。文字やバッジは縦画面のデザインに合わせて大きくしています。

- OBS（縦キャンバス）: ブラウザソース URL `http://127.0.0.1:30250/panel-vertical`、幅 720・高さ 320、位置 X20・Y0
- **縦・見出しレイヤーより上に置いてください。** 縦画面の見出しタグは枠の上辺にまたがっているので、ソースは枠より 20px 上（Y0）から始まり、見出しレイヤーの「NOW PLAYING」を覆って、CHOOSING / NOW PLAYING / RESULT / NEW RECORD! のタグを同じ位置に出します
  - ソースの上 17px はキャンバスの地の色（`#161618`）、次の 3px は枠の上辺の線、残りの 300px がパネル本体です。背景レイヤーと同じ色なので、重ねても見た目は変わりません
- パネル本体は不透明で、背景画像の `[楽曲タイトル]` などの仮テキストを覆い隠します。枠の左右・下の線と色付きの影は背景画像側のものが見えます
- 上の段にジャケット（168 × 168）と曲名・作曲者・ボタン数・難易度・レベル、下の段の右端に自己ベスト（リザルト画面では RATE）を出します。BEST 欄の幅は数値が収まる幅です。背景画像の下の段にある BEST / DJ POWER の 2 つの欄は、パネルの地の色で覆います
- V-Archive のニックネームを設定すると、自己ベストの左隣に[譜面ごとの DJ POWER](#譜面ごとの-dj-power) を出します
- 長い曲名は 40px から 24px まで自動で縮小します

## 譜面ごとの DJ POWER

表示中の譜面（曲・ボタン数・難易度）の DJ POWER を、V-Archive に登録されている自分の記録から取得して表示します。`varchive.json` の[設定](#設定)は DJ CLASS と共通で、DJ CLASS のパネルを使わない場合も設定が必要です。

- 表示する場所は、`/panel` では自己ベストの欄の上、`/panel-vertical` では自己ベストの左、`/`（楽曲カード）では自己ベストの右です。`theme=aero`（`win9x` などの Windows 風も同じ）では、どちらのパネルも自己ベストの左に、バーと並べて出します。テキストソースでは `obs_text\dj_power.txt` を読み込みます
- ゲームのリザルト画面と同じく、小数第 4 位まで表示します（1 譜面の最大は 100 前後）。DJ CLASS パネルの DJ POWER（TOP 100 の合計から換算した値）とは別の値です
- V-Archive に記録の無い譜面（未プレイなど）は「—」になります。RATE が低く、V-Archive が DJ POWER を 0 としている記録は「0.0000」と出ます
- 表示するのは自己ベストの DJ POWER です。リザルト画面でも、今回のプレイの値ではありません
- 起動したときに 4 つのボタン数の記録をすべて取得し、その後は [DJ CLASS](#いつ取得するか) と同じタイミングで、新しく更新された記録だけを取得します
- 自己ベストを更新したときは、V-Archive に記録が登録されると表示が変わります。[プレイ記録の OCR](#ocr-の準備) が使えるときは、登録を待たず、リザルト画面から読み取った DJ POWER を表示します
- OCR が使えるときは、NEW RECORD のスコアと DJ POWER を同時に切り替えます（→「[スコアと DJ POWER を同時に出す](#スコアと-dj-power-を同時に出す)」）
- その譜面の DJ POWER の最大値は、`/state.json` の `song.dj_power_max` で確認できます。最大値は SC かどうかとレベルで決まるので、記録の無い譜面でも、同じレベルの記録がどれかの譜面にあれば分かります
- 表示しないときは、ブラウザソースの URL に `?power=0` をつけます

## 縦画面レイアウト用の DJ CLASS パネル（`djclass_vertical.html`）

縦画面の上の段、楽曲情報パネルの右隣にある DJ CLASS パネル（300 × 300、位置 X760・Y20）を置き換えます。表示する内容・CLASS UP! / +DJ POWER の演出・エンブレム・色分け・URL パラメータは [DJ CLASS](#dj-classdjclasshtml)（`djclass.html`）と同じで、[設定](#設定)も共通です。

- OBS（縦キャンバス）: ブラウザソース URL `http://127.0.0.1:30250/djclass-vertical`、幅 300・高さ 320、位置 X760・Y0
- **縦・見出しレイヤーより上に置いてください。** 楽曲情報パネルと同じく、ソースは枠より 20px 上（Y0）から始まり、見出しレイヤーの「DJ CLASS」を覆って、同じ位置に DJ CLASS / CLASS UP! のタグを出します
- 上からボタン数のバッジ、DJ CLASS、DJ POWER の順です。DJ CLASS は 2 行まで折り返し、入りきらないときは 34px から 18px まで縮小します。エンブレムを置いたときは、DJ CLASS の左に 88 × 77 で出します

## DJ CLASS（`djclass.html`）

今プレイしているボタン数（4B / 5B / 6B / 8B）の DJ CLASS を、[V-Archive](https://v-archive.net) の Open API から取得して表示します。選曲画面でボタン数を切り替えると、表示もそのボタン数に切り替わります。

「DJMAX Twitch配信レイアウト」（ネオブルータリズム版）の右下にある DJ CLASS パネル（440 × 216）と同じデザインで、仮のテキスト部分を実際の値に置き換えます。[配信レイアウト用パネル](#配信レイアウト用パネルpanelhtml)と同じく、パネルの内側は不透明で、外枠の線と色付きの影は背景画像側のものが見えます。

### 設定

1. `varchive.example.json` をコピーして、同じフォルダに `varchive.json` という名前で保存する（exe 版は exe と同じフォルダ）
2. `nickname` を V-Archive のニックネームに書き換えて、UTF-8 で保存する（メモ帳の既定の保存で OK）

   ```json
   {
     "nickname": "V-Archiveのニックネーム",
     "token": ""
   }
   ```

3. ブリッジを起動し直す。ブリッジの画面に `DJ CLASS 6B: HIGH CLASS II（DJ POWER 7,400.1000）` のような行が出れば取得できています。譜面ごとの DJ POWER は `DJ POWER 6B: V-Archive から 300 譜面の記録を取得しました` のような行で確認できます
4. OBS でブラウザソースを追加する: URL `http://127.0.0.1:30250/djclass`、幅 440・高さ 216、位置 X1456・Y840。**見出しレイヤーより上に置いてください**（左上のタグが CLASS UP! に変わるのを見せるため。タグは見出しレイヤーの DJ CLASS と同じ位置・大きさです）。レイアウトの palette を pop 以外にしているときは、URL に `?palette=lime` などを付けます

- ニックネームは日本語・韓国語でもかまいません。bat やショートカットに書くと文字化けするので、`varchive.json` に書きます（`--varchive-nickname` でも指定できます）
- `token` は V-Archive の Open API 照会トークンです。書くとニックネームより優先して、トークン用の API で取得します。ニックネームだけで取得できるので、通常は空のままで構いません。`varchive.json` は `.gitignore` 済みです

### エンブレム（任意）

`djclass_emblems/` フォルダ（ブリッジと同じ場所）にランクごとのエンブレム画像を置くと、パネルの左に表示します。ゲームの画像なので、このリポジトリには入れていません（`.gitignore` 済み）。

| ファイル名 | ランク |
| --- | --- |
| `lord.png` | THE LORD OF DJMAX |
| `beat-maestro.png` | BEAT MAESTRO |
| `showstopper.png` | SHOWSTOPPER |
| `headliner.png` | HEADLINER |
| `trend-setter.png` | TREND SETTER |
| `professional.png` | PROFESSIONAL |
| `high-class.png` | HIGH CLASS |
| `pro-dj.png` | PRO DJ |
| `middleman.png` | MIDDLEMAN |
| `street-dj.png` | STREET DJ |
| `rookie.png` | ROOKIE |
| `amateur.png` | AMATEUR |
| `trainee.png` | TRAINEE |
| `beginner.png` | BEGINNER |

- 背景が透明な PNG を想定しています。表示する大きさは 117 × 102 です（縦横比は保ったまま収めます）
- 画像が無いランクでは、エンブレムを出さずにクラス名を横いっぱいに表示します
- 画像を差し替えたら、OBS でソースを右クリック →「更新」します（ブリッジの再起動は不要）

### いつ取得するか

- 起動したときに 4 つのボタン数をすべて取得し、その後は 60 秒ごと（`--djclass-interval`）に取り直します。ボタン数を切り替えたときは手元の値をすぐ表示します
- 自己ベストを更新した（NEW RECORD の）リザルト画面から選曲画面に戻ったら、そのボタン数をすぐ取り直します。記録を更新しなかったプレイでは取り直しません。NEW RECORD の判定は楽曲情報パネルと同じです（RATE 80% 未満のリザルトなど、判定できないときは取り直しません）
- リザルト画面から選曲画面に戻らずに次のプレイを始めたときは、すぐには取り直しません（次の定期の問い合わせで反映されます）
- このブリッジは V-Archive に記録を登録しません。V-Archive に記録を登録して DJ POWER が変わると、表示が変わります。選曲画面に戻った時点で V-Archive にまだ記録が反映されていなければ、次の定期の問い合わせで反映されます
- V-Archive は同時に呼ぶと 429 を返すことがあるので、1 件ずつ順番に呼びます。429 が返ったら 60 秒止めます
- 取得に失敗しても、前回の値を表示し続けます（60 秒後に再試行）

### 表示

- 左にエンブレム（置いたときだけ）、右の上の段にボタン数のバッジ（色は [colors.css](#色分けcolorscss) のボタン数の色）、右の中の段に DJ CLASS、下の段の右端に DJ POWER を出します。DJ POWER の数値は V-Archive の `djPowerConversion`（TOP 100 の合計から換算した値。最大 10,000）で、小数第 4 位まで表示します（小数点以下は少し小さく暗く。色は `djclass.html` の `--sub`）
- DJ CLASS の文字は、ゲームの DJ CLASS EMBLEMS の一覧と同じく、ランクごとの色にします（THE LORD OF DJMAX は上がピンク・下が水色のグラデーション）。ランクはクラス名の先頭で判断します（`HIGH CLASS II` → HIGH CLASS）。色は `colors.css` の `--tier-…` で変えられます
- 長い DJ CLASS は自動で縮小します
- DJ CLASS が上がると、15 秒間、左上のタグが「CLASS UP!」になります（楽曲情報パネルの NEW RECORD! と同じく、色が変わって揺れます）。DJ POWER が上がったときは、右上に「+9.2700」のように上がった分を出します
- V-Archive にそのボタン数の DJ CLASS が無いとき（記録が足りないとき）は「NO DATA」と出ます
- まだ曲を検出していない、`varchive.json` が無い、などで表示する値が無いあいだも、パネルは「—」を出したまま残ります（背景画像の仮テキストを覆うため。`debug=1` で理由を表示）
- テキストソースで使うときは `obs_text\dj_class.txt`（今のボタン数の DJ CLASS）を読み込みます

| パラメータ | 内容 |
| --- | --- |
| `palette=pop` / `lime` / `pink` / `cyan` | 配色（レイアウトの palette と同じものを指定。既定 `pop`。pop ではこのパネルはライム） |
| `accent=C5F04A` | アクセント色を直接指定（`#` なし） |
| `mode=6B` | 今のボタン数に関係なく、指定したボタン数を表示 |
| `power=0` | DJ POWER の欄を出さない |
| `emblem=0` | エンブレムを出さない |
| `colors=0` | ボタン数とクラス名を色分けしない（アクセント色のバッジ・白い文字） |
| `theme=aero` | [Aero ガラス版の配信レイアウト](#aero-ガラス版の配信レイアウトthemeaero)用の見た目にする |
| `theme=win9x` / `winxp` / `winvista` | [Windows 95/98・XP・Vista 風の配信レイアウト](#windows-9598xpvista-風の配信レイアウトthemewin9x--winxp--winvista)用の見た目にする |
| `debug=1` | 未設定・未取得のときに状態を表示 |
| `poll=400` | ブリッジに状態を確認する間隔（ミリ秒。既定 400、最小 150） |

## Aero ガラス版の配信レイアウト（`theme=aero`）

楽曲情報と DJ CLASS のパネル（横・縦の 4 つ）と[セッションの累計のパネル](#累計のパネルsessionhtml)は、URL に `?theme=aero` をつけると、Windows 7 の Aero 風の配信レイアウトに合わせた見た目になります。つけなければ今までと同じ見た目です。

| ソース | URL | 幅 × 高さ | 位置 |
| --- | --- | --- | --- |
| 楽曲情報 | `http://127.0.0.1:30250/panel?theme=aero` | 706 × 216 | X17・Y852 |
| DJ CLASS | `http://127.0.0.1:30250/djclass?theme=aero` | 454 × 216 | X1449・Y852 |
| 楽曲情報（縦画面） | `http://127.0.0.1:30250/panel-vertical?theme=aero` | 738 × 296 | X13・Y9 |
| DJ CLASS（縦画面） | `http://127.0.0.1:30250/djclass-vertical?theme=aero` | 308 × 296 | X759・Y9 |
| セッションの累計 | `http://127.0.0.1:30250/session?theme=aero` | 454 × 216 | X1449・Y626（チャットの枠を縮めた背景画像のとき。→「[累計のパネル](#累計のパネルsessionhtml)」） |

- ソースの大きさは、背景画像の窓と同じです。窓の枠・ガラス・アイコンは背景画像側にあり、ソースは透明な地に文字と部品だけを描きます。背景画像より上に置いてください。見出しも描くので、見出しレイヤーは要りません
- 窓の見出しが CHOOSING / NOW PLAYING / RESULT / NEW RECORD!、DJ CLASS / CLASS UP! に切り替わります。NEW RECORD! と CLASS UP! は、オレンジ色で光ります
- [譜面ごとの DJ POWER](#譜面ごとの-dj-power) にはバーがつき、自己ベスト（リザルト画面では RATE）と横に並びます。バーは、その譜面の最大の DJ POWER に対する、自分の DJ POWER の割合です。バーの中に % も出ます（小数第 3 位を切り捨て）。最大値に届いている（100.00%）ときは、バーが金色になります
- V-Archive の設定をしていないときと `power=0` のときは、自己ベスト（RATE）の方にバーがつきます。MAX COMBO / PERFECT PLAY のマークは、自己ベストの数値の上に出ます
- DJ CLASS のランクの色は明るいガラスの上では読みにくいので、クラス名とエンブレムは黒いガラスの板に載せます
- `palette` は使いません。収録パック・ボタン数・難易度・ランクの色は、ほかの見た目と同じ [colors.css](#色分けcolorscss) の色です。`accent=1C93D6` で DJ POWER の欄の色を変えられます。ほかのパラメータは同じように使えます
- 窓の見出しのフォントはメイリオ（標準の太さ）です（背景画像の見出しと同じ）。ほかの文字は Segoe UI（日本語はメイリオ）です

## Windows 95/98・XP・Vista 風の配信レイアウト（`theme=win9x` / `winxp` / `winvista`）

楽曲情報と DJ CLASS のパネル（横・縦の 4 つ）と[セッションの累計のパネル](#累計のパネルsessionhtml)は、URL の `theme` を変えると、それぞれの Windows 風の配信レイアウトに合わせた見た目になります。**ソースの大きさと位置は [Aero ガラス版](#aero-ガラス版の配信レイアウトthemeaero)の表と同じ**で、変えるのは URL と背景画像だけです。

| `theme` | 見た目 | URL の例（楽曲情報） |
| --- | --- | --- |
| `win9x` | Windows 95 / 98 風。灰色の立体的なボタン、紺色のバー、黒い液晶に載せた DJ CLASS | `http://127.0.0.1:30250/panel?theme=win9x` |
| `winxp` | Windows XP 風。ベージュの地に、緑の四角が並ぶバーと、青い板に載せた DJ CLASS | `http://127.0.0.1:30250/panel?theme=winxp` |
| `winvista` | Windows Vista 風。黒いガラスに白い文字と、青緑の光 | `http://127.0.0.1:30250/panel?theme=winvista` |

- 出す内容と動きは Aero ガラス版と同じです。NEW RECORD! と CLASS UP! のとき、見出しは `win9x` では黄色と白で点滅し、`winxp`・`winvista` ではオレンジになります。DJ POWER が最大値のとき、バーは金色（`win9x` は黄色）になります
- 色と形は `themes.css` にまとめてあります。書き換えて保存し、OBS でソースを右クリック →「更新」すると反映されます（ブリッジの再起動は不要）
- `accent` で変えられるのは、`win9x` ではバーの色、`winvista` では DJ CLASS パネルの DJ POWER の欄の色です
- `win9x` の文字は、昔の低解像度の画面のように、MS UI ゴシックに内蔵されたドットの字形で描きます。曲名・DJ CLASS・大きい数字（24px 以上）は、その字形を 2 倍に拡大した粗い文字です。文字の大きさを変えるときは、`themes.css` の `win9x` のところに書いてある大きさの中から選んでください（ほかの大きさでは字形が崩れます）
- フォントは、`win9x` と `winxp` が MS UI ゴシック（MS UI Gothic）です。`winvista` は Aero ガラス版と同じ Segoe UI とメイリオです。どれも Windows に入っています
- `themes.css` は、この見た目に対応した版のブリッジが配信します。`git pull` したあとは、ブリッジを起動し直してください（exe 版は再ビルド）。起動し直すまでは Aero ガラス版の見た目になります

## オーバーレイの URL パラメータ

| パラメータ | 内容 |
| --- | --- |
| `jacket=0` | ジャケットを表示しない |
| `view=jacket` | ジャケットだけを表示 |
| `compact=1` | 1 行表示 |
| `align=right` | 右寄せ（ジャケットも右側） |
| `best=0` | 自己ベストを隠す |
| `power=0` | [譜面ごとの DJ POWER](#譜面ごとの-dj-power) を隠す |
| `floor=0` | V-Archive 非公式難易度を隠す |
| `dlc=0` | 収録DLC を隠す（`compact=1` のときは常に隠れる） |
| `colors=0` | ボタン数・収録DLC を色分けしない（難易度の色分けは残る） |
| `result=0` | リザルト画面での結果表示をしない |
| `scenes=Freestyle,Gameplay` | 指定したシーンのときだけ表示（シーン名は `/state.json` の `display_scene`。画面認識が一瞬途切れても消えません） |
| `debug=1` | 未接続・未検出のときに状態メッセージを表示 |
| `poll=400` | ブリッジに状態を確認する間隔（ミリ秒。既定 400、最小 150） |

サイズや文字の色は `overlay.html` 先頭の `:root` の変数で、ボタン数・難易度・収録DLC の色は `colors.css` で変更できます。収録DLC のバッジはパネルと同じく、ゲームの選曲画面に合わせた見た目です。

## 曲名の表記（`song_titles.json`）

Overmax の曲名は V-Archive のデータそのままなので、韓国語の曲名はハングルで届きます（Overmax の言語設定で変わるのは Overmax の画面だけです）。`song_titles.json` に書いた曲は、ゲームの日本語環境と同じ表記に置き換えて表示します（パネル・オーバーレイ・`obs_text/`・プレイ記録の `title` 列のすべて）。

```json
{
  "미래소녀 (feat. 혜지)": "Miraesonyeo (feat.Hyeji)",
  "1234": "song_id で指定することもできます",
  "작곡가도 바꾸는 곡": {"title": "曲名", "composer": "作曲者"}
}
```

- 左は Overmax が届けた曲名（`http://127.0.0.1:30250/state.json` の `title_original`）か song_id、右はゲームでの表記です。空白の数や Unicode の正規化の違いは無視して比べます
- 対応が書かれていないハングルの曲を認識すると、ブリッジの画面に `曲名の置き換えなし: 〇〇（song_id 123）` と出ます。それを見て 1 行ずつ足していけます
- UTF-8 で保存すると、ブリッジを再起動しなくても、次に曲を認識したときから反映されます（今表示中の曲は、選曲で一度動かすと変わります）
- exe 版は、同梱の対応表を使います。書き足すときは、このファイルを exe と同じフォルダにコピーして編集します
- 項目の中身を変えるのは曲名と作曲者だけです。ジャケット・自己ベストなどは song_id で探すので影響しません

## 色分け（`colors.css`）

オーバーレイとパネルで共通の色の設定です。ボタン数・難易度の文字の色（黒か白）は、地の色の明るさに合わせて自動で切り替わります。テキストソース（`obs_text/*.txt`）は色分けされません。

| 区分 | 色 |
| --- | --- |
| ボタン数 | 4B・5B・6B・8B ごとの色 |
| 難易度 | NORMAL・HARD・MAXIMUM・SC ごとの色 |
| 収録DLC（オリジナルDLC） | 選曲画面の上に並ぶパック名のタブに合わせた、右端が斜めの帯（パックごとのグラデーションや柄） |
| 収録DLC（コラボ、TRIBUTE・64514） | 選曲画面のジャケットで BPM の下に出る作品名に合わせた、黒地に作品ごとの色の枠と文字 |
| 収録DLC（上のどれでもない新しいパック） | コラボと同じ形で灰色 |
| MAX COMBO / PERFECT PLAY のマーク（パネルのみ） | ゲームの選曲画面のマークに合わせた画像（`[data-best="mc"]` / `[data-best="pp"]` の `--mark`） |

実際の色の値は `colors.css` に書いてあります。

- 色を変えるときは、`colors.css` の値を書き換えて保存し、OBS でソースを右クリック →「更新」します（ブリッジの再起動は不要）
- 収録DLC は、`colors.css` に `[data-dlc="GC"] { --c: #50EFFF; }  /* GROOVE COASTER */` のように 1 パックずつ並んでいます。1 色でよければ `--c` だけを書きます。グラデーションや柄にするときは、コラボは `--dlc-line`（枠と文字）、オリジナルDLC は `--dlc-art`（帯の地）を書きます
- 新しいパックに色をつけるときも、同じ形で 1 行追加します。オリジナルDLC は、同じファイルの「帯」の一覧にもコードを足します（`VE`・`VL`・`VS` で始まるコードは不要）。DLC コードは `http://127.0.0.1:30250/state.json` の `dlc` で確認できます
- 収録DLC のバッジの文字は Google Fonts の Bebas Neue と Lato です。読み込めないときは PC にあるフォントで表示します
- 以前の `colors.css` を exe と同じフォルダに置いている場合は、新しい `colors.css` に置き換えてください（古いファイルのままだと、収録DLC のバッジの形がつきません）

## 出力ファイル（`obs_text/`）

`now_playing.txt`、`title.txt`、`composer.txt`、`chart.txt`、`level.txt`、`floor.txt`、`best_rate.txt`、`dj_power.txt`（[譜面ごとの DJ POWER](#譜面ごとの-dj-power)。V-Archive の設定をしたときだけ）、`dlc.txt`、`result.txt`、`scene.txt`、`dj_class.txt`（[DJ CLASS](#dj-classdjclasshtml) を設定したときだけ）、`session_plays.txt`・`session_notes.txt`・`session_rate.txt`・`session_judge.txt`（[セッションの累計](#セッションの累計)。OCR が使えるときだけ）、`jacket.jpg`

## NEW RECORD の判定

リザルト画面で次のどれかに当てはまると NEW RECORD と表示します。

- Overmax が自己ベスト更新（`is_pb`）と判定した
- 今回の RATE が、プレイ開始時点（選曲画面で読み取った）の自己ベストより高い（未プレイ譜面の初クリアを含む）。小数第 2 位まで同じ RATE は更新とみなしません
- 同じリザルト画面の中で一度 NEW RECORD になった

リザルト画面の Rate は `song_detected` からも受け取るので、`play_verified` が届かなくても RESULT を表示します。画面認識が一瞬 Unknown になっても、最後に認識した画面（`display_scene`）で表示を続けます。ブリッジの画面には判定理由（例: `前回ベスト 99.12% から更新`）が出ます。

RATE が 80% 未満のプレイは、Overmax が有効な結果として扱わないため、曲や RATE が届きません。この場合も、リザルト画面にいる間は RESULT と表示し、RATE は「—」にします（NEW RECORD の判定はできません）。

RATE が 80% 以上でも、画面認識が途切れて Overmax から結果が届かないことがあります。[OCR](#ocr-の準備) が使えるときは、リザルト画面から読み取った RATE・MAX COMBO・NEW RECORD を代わりに表示します。ブリッジの画面には `Overmax から結果が届かないので、OCR で読んだ結果を表示します: 99.70% → NEW RECORD` のように出ます。読み取る前にリザルト画面を抜けたときは「—」のままです。

### スコアと DJ POWER を同時に出す

DJ POWER は Overmax から届かず、カウントアップ演出が終わったリザルト画面を OCR で読むので、スコアより 5〜6 秒ほど遅れて分かります。片方だけが先に変わらないよう、自己ベストを更新したときは、DJ POWER が分かるまでスコアを待たせて、RATE・NEW RECORD!・自己ベスト・DJ POWER を同時に切り替えます。待っている間は見出しが RESULT、RATE が「—」で、DJ POWER は前の値のままです（テキストソースの `result.txt` は空、`best_rate.txt` は前の自己ベスト）。

- 待たせるのは、OCR と V-Archive の設定（`varchive.json`）の両方が使えるときだけです。どちらかが無ければ、スコアをすぐに出します
- 自己ベストを更新していないプレイでは DJ POWER は変わらないので、RATE をすぐに出します
- 10 秒待っても DJ POWER が分からなければ、スコアを先に出します。ブリッジの画面に `DJ POWER がまだ分からないので、スコアを先に表示しました` と出ます
- DJ POWER を読み取る前にリザルト画面を抜けたときは、NEW RECORD! の見出しは出ません。選曲画面の自己ベストは、V-Archive から DJ POWER が取れたときに同時に変わります（取れなければ、抜けてから数秒後に自己ベストだけ変わります）

表示がおかしいときは、ブリッジと同じフォルダの `bridge_events.log` に Overmax から届いたイベントが記録されているので、原因の確認に使えます。

## プレイ記録（CSV）

リザルト画面に入るたびに、そのプレイを `play_records.csv`（ブリッジと同じフォルダ）に 1 行追記します。Excel や Google スプレッドシートでそのまま開いて、集計やグラフに使えます（UTF-8 BOM 付き。同じ譜面を何度遊んでも、プレイごとに 1 行ずつ増えます）。

### 記録される列

| 列 | 内容 | 取得元 |
| --- | --- | --- |
| `played_at` | リザルト画面に入った日時 | ブリッジ |
| `song_id` `title` `composer` `dlc_name` | 曲 ID（V-Archive）・曲名・作曲者・収録パック | Overmax |
| `mode` `diff` `level` `floor_name` | ボタン数・難易度（NM/HD/MX/SC）・レベル・V-Archive 非公式難易度 | Overmax |
| `rate` | RATE（%） | OCR（読めなければ Overmax） |
| `score` | スコア | OCR |
| `max_100` `max_90` … `max_10` `max_1` `break` | 各判定の数（MAX 100%〜MAX 1%、BREAK） | OCR |
| `total_notes` | 判定の合計 | 計算 |
| `best_combo` | BEST COMBO | OCR |
| `is_max_combo` | MAX COMBO（BREAK 0）なら 1 | Overmax / 判定から |
| `is_new_record` | NEW RECORD なら 1 | Overmax・画面の NEW RECORD 表示・プレイ前ベストとの比較のどれか（RATE 80% 未満では、比較は使わない） |
| `prev_best_rate` `rate_gain` | プレイ前の自己ベストと、今回との差 | 選曲画面で読んだ自己ベスト。Overmax は 80% 未満の自己ベストを 0% として届けるので、0% のときは、NEW RECORD ならリザルト画面の差（▲29.73% など）を OCR で読んで計算し（未プレイなら 0.00、差を読めなければ 0.00 のまま）、更新していなければ空欄 |
| `dj_power` | DJ POWER | OCR |
| `dj_class_point` | DJ CLASS のポイント | OCR |
| `speed` | SPEED（エフェクター） | OCR |
| `ocr_status` | 読み取りの状態（下記） | ブリッジ |

`ocr_status` の見方:

| 値 | 意味 |
| --- | --- |
| `ok` | 読み取れて、画面上の重複する値の突き合わせにも合格 |
| `ok;inferred=max_30` | 一部の値は読めず、突き合わせの関係（MAX 1~90% の合計など）から補った |
| `ok;single_read` | 検証には合格したが、数字が止まった（カウントアップ演出が終わった）ことを確かめる前に画面を抜けた |
| `warn:rate_formula` など | 読み取れたが、判定の数から計算した RATE / SCORE と合わない。値を疑ってください |
| `failed:…` | 読み取れなかった。Overmax から取れる列だけ入り、そのときの画面が `ocr_failed/` に残る |
| `disabled` | OCR を使っていない（Overmax から取れる列だけ） |

### OCR の準備

スコア・判定数・BEST COMBO・DJ POWER は Overmax から取得できないため、ブリッジがゲーム画面をキャプチャして数字を読み取ります。追加パッケージが必要です（Python 3.12 まで。OpenCV と onnxruntime を含めてインストール後に約 300 MB。OCR のモデルはパッケージに入っているので、初回起動時の追加ダウンロードはありません）。

```powershell
py -3 -m pip install -r requirements-ocr.txt
```

入れなくてもブリッジは動き、その場合は Overmax から取れる列だけを記録します（起動時に `OCR 無効` と表示されます）。exe 版には OCR が入っているので、この準備は要りません。

- ゲームは **1920×1080 のボーダーレス（またはウィンドウ）** を想定しています。ウィンドウ名 `DJMAX RESPECT V` を探してその画面をキャプチャし、見つからなければメインモニター全体を使います（`--ocr-window` で名前を変更できます）。16:9 であれば別の解像度でも読めるはずですが、確認しているのは 1920×1080 だけです
- キャプチャは画面に映っているものをそのまま読むので、**リザルト画面の上に他のウィンドウや OBS が重なっていると読めません**。Steam オーバーレイの FPS 表示などが数字に重なっていても読めなくなります
- 数字のカウントアップ演出が終わるのを待つため、リザルト画面に入ってから記録されるまで数秒かかります。0.5 秒ごとに画面を撮り、JUDGEMENT DETAILS が出て数字が止まってから読み取ります（最初に撮ってから 2 秒たっても止まらなければ、そのまま読み取ります）。読んだあとで数字の部分が変わっていないことを確かめて確定します（変わっていたら読み直します）
- OCR は CPU を 1 コアだけ使います（ゲームや OBS の動きを妨げないため）。読み取りは 1 回に 1〜2 秒ほどかかり、同じ画面を何度も読み直すことはしません。ブリッジの画面の `プレイ記録:` の行の最後に、確定までに読んだ回数と時間（`OCR 1 回・4.8 秒` など）が出ます
- CSV を Excel で開いたままだと書き込めないため、`play_records.pending.csv` に退避し、次に書けたときに元のファイルへ戻します
- 報酬の画面（GOT REWARDS）などが重なって読めないときは、閉じるまで待ってから読み取ります（リザルト画面を抜けるか、60 秒で打ち切ります）
- Excel で保存し直すときは「CSV UTF-8 (コンマ区切り)」を選んでください。「CSV (コンマ区切り)」で保存すると文字コードが変わり、続きを追記できません。そのときは、保存されていたファイルを `play_records.20261229_213045.csv` のような日時つきの名前に変えて残し、`play_records.csv` を新しく作って記録を続けます

### 動作確認（`--ocr-test`）

リザルト画面のスクリーンショットを読ませて、読めた値と検証結果を確認できます。

```powershell
py -3 overmax_obs_bridge.py --ocr-test "C:\path\to\result.jpg"
.\overmax_obs_bridge.exe --ocr-test "C:\path\to\result.jpg"   # exe 版
```

### 保存しないとき

`--no-record` でプレイ記録を保存しません。`--no-ocr` で OCR だけ止められます。保存先は `--records-csv` で変えられます。

## セッションの累計

リザルト画面の JUDGEMENT DETAILS を OCR で読み取るたびに足していき、ブリッジを起動してから叩いたノート数と、判定ごとの割合、累計の RATE を出します。[OCR の準備](#ocr-の準備)が要ります（exe 版は不要）。

| `obs_text/` のファイル | 内容 | 例 |
| --- | --- | --- |
| `session_plays.txt` | 累計に入れたプレイの数 | `41` |
| `session_notes.txt` | 叩いたノート数（BREAK を除く） | `62,020` |
| `session_rate.txt` | 累計の RATE（全プレイの判定を合わせて計算） | `99.44%` |
| `session_judge.txt` | 判定ごとの数と割合。MAX 100% から BREAK まで 12 行 | `MAX 100%: 60,713 (97.75%)` |

`/state.json` では `session` に入っています。

| キー | 内容 |
| --- | --- |
| `enabled` | 累計できるか（OCR が使えないときは `false` で、数は 0 のまま） |
| `started_ms` | セッションの開始日時（ブリッジを起動した日時。UNIX 時間のミリ秒） |
| `plays` `missed` | 累計に入れたプレイの数と、読み取れずに入っていないプレイの数 |
| `total_notes` `hit_notes` | 判定の合計と、そこから BREAK を除いた数 |
| `rate` | 累計の RATE（%）。まだ 1 プレイも無いときは `null` |
| `judge` `judge_percent` | 判定ごとの数と、`total_notes` に対する割合（%）。キーはプレイ記録の列と同じ（`max_100`〜`max_1`、`break`） |

- セッションは、ブリッジを起動してから終了するまでです。ブリッジを起動し直すと 0 に戻ります（それまでの分はプレイ記録の CSV に残っています）
- RATE はゲームと同じ計算（判定数の加重平均。MAX 90% なら 90 として数え、BREAK は 0）で、曲ごとの RATE の平均ではなく、ノート数の多い曲ほど重くなります。RATE と割合は、ゲームの RATE と同じく小数第 3 位以下を切り捨てます
- 数えるのは、リザルト画面まで進んだプレイだけです。途中でやめたり、やり直したりした分は入りません
- リザルト画面を読み取れなかったプレイ（プレイ記録の `ocr_status` が `failed:…` になるもの）は累計に入りません。`missed` で数を確認できます
- 更新されるのは、リザルト画面に入って数秒後（プレイ記録が保存されるとき）です。ブリッジの画面にも `セッションの累計:` の行が出ます
- `--no-ocr` と `--no-record` では OCR を使わないので、累計も取れません

### 累計のパネル（`session.html`）

叩いたノート数（NOTES）・累計の RATE・判定の割合を 1 枚で表示します。見出しにはプレイ数が出ます（`SESSION - 41 PLAYS`）。判定は、MAX 100%・MAX 1～90%・BREAK の 3 つにまとめます（12 段階の内訳は `session_judge.txt` と `/state.json` にあります）。

左のリングは、ゲームのリザルト画面と同じ描き方の判定の内訳です。12 時の位置から反時計回りに MAX 100%（黄から赤へのグラデーション）、MAX 1～90%（ピンク）の順で、BREAK の分は空きます。中央の数字は累計の RATE です。RATE は判定ごとに重みをつけた値なので、MAX 100% の割合（リングの黄の部分）とは一致しません。

- OBS: ブラウザソース URL `http://127.0.0.1:30250/session`、幅 440・高さ 216
- 大きさは [DJ CLASS パネル](#dj-classdjclasshtml)と同じです。枠は背景画像側にあり、このパネルには描かれません
- Aero ガラス版と Windows 95/98・XP・Vista 風の横画面では、チャットの枠を縮めて DJ CLASS の上に累計の枠を足した背景画像（ファイル名の末尾が `_session`）を使います。位置は X1449・Y626 です。チャットのソースは、位置（X1456・Y339）と幅 440 はそのままで、高さを 496 から 270 に変えてください
- 枠の無い背景画像では、DJ CLASS と同じ位置（既定の見た目は X1456・Y840、`theme` をつけたときは X1449・Y852）に置いて、OBS の表示・非表示で切り替えられます
- 1 プレイも終えていないときは NOTES が 0、RATE と判定は「—」です。OCR が使えないときは、すべて「—」になります

| パラメータ | 内容 |
| --- | --- |
| `judge=count` | 判定の割合（%）の代わりに、数を表示 |
| `palette=pop` / `lime` / `pink` / `cyan` | 配色（レイアウトの palette と同じものを指定。既定 `pop`） |
| `accent=C5F04A` | アクセント色を直接指定（`#` なし） |
| `colors=0` | 判定を色分けしない（リングは白の濃淡になる） |
| `theme=aero` | [Aero ガラス版の配信レイアウト](#aero-ガラス版の配信レイアウトthemeaero)用の見た目にする（幅 454・高さ 216） |
| `theme=win9x` / `winxp` / `winvista` | [Windows 95/98・XP・Vista 風の配信レイアウト](#windows-9598xpvista-風の配信レイアウトthemewin9x--winxp--winvista)用の見た目にする（幅 454・高さ 216） |
| `debug=1` | 値が無い理由と、読み取れなかったプレイの数を表示 |
| `poll=400` | ブリッジに状態を確認する間隔（ミリ秒。既定 400、最小 150） |

判定の色は、ゲームのリザルト画面のリングと、その周りに出る数字の色に合わせてあり、`colors.css` で変えられます。

## NEW RECORD のスクリーンショット

自己ベストを更新したプレイ（[NEW RECORD の判定](#new-record-の判定)に当てはまるか、画面に NEW RECORD の表示が出ているとき）では、リザルト画面を `screenshots/`（ブリッジと同じフォルダ）に PNG で保存します。設定は要りません。

- ファイル名は `20261201_213045_曲名_8B_SC_99.12.png`（リザルト画面に入った日時・曲名・ボタン数・難易度・RATE）。日時はプレイ記録の `played_at` と同じなので、CSV の行と突き合わせられます。曲名のうちファイル名に使えない文字（`\ / : * ? " < > |`）は `_` になります
- リザルト画面を認識した直後から 0.2 秒ごとに撮り続け、左の JUDGEMENT DETAILS まで出そろった最新の画面を使います。抜ける直前の暗転途中の画面は、他に撮れていれば使いません
- 報酬の画面（GOT REWARDS）などが重なって JUDGEMENT DETAILS が見えないときは、見えるようになるまで待ってから保存します（リザルト画面を抜けるか、60 秒で打ち切ります）
- JUDGEMENT DETAILS の写った画面を撮れないままリザルト画面を抜けたときは、それまでに撮れた画面を保存します（NEW RECORD の帯が写っている画面を優先します）。リザルト画面に入ってから 3 秒以内に抜けたときは保存しません。Overmax の画面認識が途切れている間は、ゲームが前面にあるときだけ撮ります。Overmax がリザルト画面を認識する前に抜けたときは撮れず、ブリッジの画面に `NEW RECORD のリザルト画面は保存できませんでした（リザルト画面を認識している間に撮れませんでした）` と出ます
- 撮る範囲は OCR と同じで、ウィンドウ名 `DJMAX RESPECT V` のゲーム画面（見つからなければメインモニター全体）です。画面に映っているものをそのまま撮るので、他のウィンドウやオーバーレイが重なっていればそれも写ります
- 撮影は追加パッケージ無しでできます（OCR の準備をしていなくても、`--no-ocr` でも撮ります）
- 古いファイルは自動では消しません。要らなくなったものは手で消してください

保存先は `--screenshot-dir` で変えられます。`--no-screenshot` で撮らなくなります。`--no-record` でプレイ記録を止めても、スクリーンショットは撮ります（このときは OCR を使わず、Overmax の結果で NEW RECORD を判定します）。

## ジャケット画像

- V-Archive（`https://v-archive.net/s3/images/jackets/{song_id}.jpg`）から曲ごとに 1 回だけ取得し、`jacket_cache/` に保存します。
- `jackets/{song_id}.jpg` を置くと、その画像が優先されます。曲 ID は `http://127.0.0.1:30250/state.json` の `song_id` で確認できます。
- 取得できない曲は空枠になり、`jacket.jpg` は削除されます。通信の失敗（タイムアウトなど）は 3 秒後から間隔を広げて（最大 2 分）、取得元に画像が無いときは 10 分ごとに取り直し、取れたらその時点でパネル・`jacket.jpg` に反映されます。

## コマンドラインオプション

| オプション | 内容 |
| --- | --- |
| `--overmax-dir DIR` | overmax.exe のあるフォルダ（`bridge.ini` の `overmax_dir` より優先）。どちらも無ければ `%LOCALAPPDATA%\Overmax` などを自動探索。Overmax が起動していなければ、ここの overmax.exe を起動する（→「[Overmax を一緒に起動する](#overmax-を一緒に起動する)」） |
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
| `--no-record` | プレイ記録を保存しない |
| `--no-ocr` | リザルト画面の OCR をしない（Overmax から取れる列だけ記録） |
| `--ocr-window TITLE` | OCR とスクリーンショットでキャプチャするゲームのウィンドウ名（既定 `DJMAX RESPECT V`） |
| `--ocr-test IMAGE` | スクリーンショットを OCR して結果を表示し、終了する |
| `--screenshot-dir DIR` | NEW RECORD のリザルト画面の保存先（既定 `screenshots`） |
| `--no-screenshot` | NEW RECORD のときにリザルト画面のスクリーンショットを保存しない |
| `--varchive-config PATH` | DJ CLASS・DJ POWER の設定ファイル（既定 `varchive.json`） |
| `--varchive-nickname NAME` | V-Archive のニックネーム（`varchive.json` より優先） |
| `--varchive-token TOKEN` | V-Archive Open API の照会トークン（`varchive.json` より優先） |
| `--djclass-interval 秒` | DJ CLASS・DJ POWER を問い合わせ直す間隔（最小 60、既定 60） |
| `--no-djclass` | DJ CLASS と譜面ごとの DJ POWER を取得しない |

## HTTP エンドポイント

| パス | 内容 |
| --- | --- |
| `/` | オーバーレイ HTML |
| `/panel` | 配信レイアウト用パネル |
| `/panel-vertical` | 縦画面レイアウト用パネル |
| `/djclass` | 今のボタン数の DJ CLASS |
| `/djclass-vertical` | 今のボタン数の DJ CLASS（縦画面レイアウト用） |
| `/session` | セッションの累計（ノート数・RATE・判定の割合） |
| `/colors.css` | 色分けの設定（両方の HTML が読み込む） |
| `/themes.css` | Windows 風の配信レイアウト用の見た目（パネルの HTML が読み込む） |
| `/state.json` | 現在の状態（接続・シーン・楽曲・リザルト・DJ CLASS・セッションの累計） |
| `/jacket/{song_id}.jpg` | 曲ごとのジャケット |
| `/jacket/current.jpg` | 現在の曲のジャケット |
| `/emblem/{ランク}.png` | DJ CLASS のエンブレム（`djclass_emblems/` に置いたもの） |

## うまく表示されないとき

### リザルト画面で RESULT / NEW RECORD に切り替わらない

Overmax がリザルト画面を認識できていない可能性があります。Overmax は画面に映っているものをそのまま取り込んで判定するため、ゲーム画面の上に重なって描かれるものがあると、その部分を読めません。

- **Steam オーバーレイの FPS 表示**が原因になることがあります。リザルト画面では画面上部の色の帯とジャケットで判定しているので、FPS 表示がそこに重なると認識できなくなります。Steam の設定（ゲーム中）で FPS カウンターの表示位置を変えるか、オフにしてください
- 同じように、パフォーマンス表示や配信コメント表示などのオーバーレイがゲーム画面に重なっていないかも確認してください
- 選曲画面の曲情報は表示されるのにリザルトだけ切り替わらない場合は、まずこれを疑ってください

認識できているかは、ブリッジの画面に `リザルト: 99.30% → NEW RECORD（…）` のような行が出るか、`bridge_events.log` に `"scene": "ResultFreestyle"` が記録されるかで確認できます。

### プレイ記録の行が `failed:…` になる

ブリッジの画面に出る `読み取り失敗時の画面:` のパスの画像（`ocr_failed/` に最新 30 枚まで残ります）を開いてください。

- リザルト画面ではない映像（暗転・他のウィンドウ）が映っている → ゲームが他のウィンドウに隠れていないか、ウィンドウ名が合っているか（`--ocr-window`）を確認してください
- 数字に Steam の FPS 表示などが重なっている → オーバーレイをオフにしてください
- 画像はリザルト画面なのに読めない → その画像を `--ocr-test` に渡して、どの値が読めていないか確認できます

### OBS でパネルがつぶれて表示される

ブラウザソースを追加したあとにドラッグで大きさを変えると、縦横で違う倍率がかかったまま残ります。ソースを右クリック →「変換」→「変換をリセット」（Ctrl+R）で等倍に戻し、「変換の編集」（Ctrl+E）で位置を指定し直してください。

## 動作確認について

Overmax v0.4.2 と同じ IPC サーバーコードをソースからビルドし、テスト用の楽曲データで通しの動作（検出・リザルト・自己ベスト・再接続・ジャケット取得とキャッシュ）を確認しています。実際の DJMAX と Windows 環境での確認、および V-Archive の実際の画像 URL からの取得は未確認です。

プレイ記録の OCR は、8B・SC・1920×1080 のリザルト画面のスクリーンショット 2 枚で、スコア・全 12 行の判定・BEST COMBO・DJ POWER・DJ CLASS・SPEED・NEW RECORD を正しく読めることを確認しています。画面キャプチャを含む通しの動作は、キャプチャだけをスクリーンショットに差し替えたテストで確認しました（実際のプレイ中のキャプチャは未確認）。

リングの周りの数字（MAX 100%・MAX 1~90%・BREAK・BEST COMBO）は判定数の割合で位置が変わるため、見出しの文字を探してその上の数字を読みます。この読み方は、4B・NORMAL・1920×1080 のスクリーンショット 1 枚と、その画像の見出しを別の位置に動かした画像で確認しています（8B の 2 枚はこの読み方に変える前の確認で、変えたあとは未確認）。5B / 6B や他の解像度、NEW RECORD が出ないリザルト画面は未確認です。exe 版（OCR 入り）は、スクリーンショットの `--ocr-test` の結果が Python 版と一致することと、起動時に OCR が有効になることを確認しています。

NEW RECORD のスクリーンショットは、Overmax の代わりにブリッジの状態を直接動かすテストで、NEW RECORD のときだけ保存されること、撮る前にリザルト画面を抜けたときや画面認識が途切れたときの動作、OCR あり・なしの両方を確認しています。撮った画像は、OCR が使う mss で撮った画像と同じになることを確認しました。JUDGEMENT DETAILS が出そろったかの判定は、実際に保存された 1920×1080 のスクリーンショット 93 枚（出ていない・暗転しているもの 10 枚を含む）と、それを 1280×720〜2560×1440 に拡大縮小した画像で、すべて正しく見分けられることを確認しています。撮影のタイミングは、その画像と実際のログに合わせたテストで確認しました（変更後の実際のゲームでの確認はまだです）。

セッションの累計は、実際のプレイ記録 105 プレイ分で、判定数から計算した RATE がすべてゲームの画面の RATE と一致することを確認しています。読み取れなかったプレイ・RATE 80% 未満のプレイ・画面認識の途切れを含む連続したプレイで、累計がプレイ記録の CSV の合計と一致することも、キャプチャをスクリーンショットに差し替えたテストで確認しました。

報酬の画面が閉じるまで待って読み取る動作・Overmax から結果が届かないときに OCR の値を表示する動作・数字が止まるまで読み取らない動作は、実際のプレイで保存された画像でキャプチャを差し替えたテストで確認しています（実際のゲームでの確認はまだです）。

OCR の CPU 使用量は、合成したリザルト画面（カウントアップ演出を再現した連続画像）でキャプチャを差し替えたテストで確認しています（Linux・4 コア）。1 プレイの CPU 時間は 19 秒（4 回読み取り、全コアを使用）から 2 秒（1 回、1 コア）に、読み取りに失敗し続ける画面では 36 秒から 3 秒に減りました。`--ocr-test` の読み取り結果が変更前と一致することも確かめています。実際のゲーム画面での確認はまだです。

Overmax の自動起動は、Overmax の代わりのテスト用プログラム（`overmax.exe` という名前にしたもの）で、Python 版・exe 版の両方について、起動していないときだけ起動すること、ブリッジを止めても Overmax が残ること、exe 版の一時フォルダが DLL の検索先として Overmax に引き継がれないこと、起動後 30 秒は接続の警告を出さないことを確認しています。実際の Overmax の起動は未確認です。

DJ CLASS は、V-Archive Open API の Wiki にある応答の形を再現したテスト用のサーバーで、ボタン数の切り替え・リザルト後の取り直し・CLASS UP の表示・NO DATA・取得失敗時に前回の値を残すこと・旧パスへの切り替え・ニックネームが見つからないときの表示を確認しています。実際の V-Archive からの取得は、トークンを設定した状態で、DJ CLASS と譜面ごとの DJ POWER の両方を確認しています。

譜面ごとの DJ POWER は、プレイ記録の CSV にあるゲーム画面の値と 59 譜面で比べ、57 譜面で一致し、残りの 2 譜面は V-Archive の自己ベストのほうが高い値でした。新しい記録だけの取得・取得に失敗したときの動作・NEW RECORD のあとの取り直しは、テスト用のサーバーで確認しています。リザルト画面から読み取った値を表示する動作は、実際のプレイでは未確認です。スコアと DJ POWER を同時に切り替える動作は、Overmax のイベント・OCR・V-Archive を模したテストで、OCR に失敗したとき・途中でリザルト画面を抜けたとき・OCR や V-Archive の設定が無いときも含めて確認しています（こちらも実際のプレイでは未確認）。

## 謝辞

- [Overmax](https://github.com/orphera/overmax)（楽曲の認識と IPC）
- [V-Archive](https://v-archive.net)（楽曲データ・ジャケット画像・DJ CLASS・DJ POWER。[Open API](https://github.com/djmax-in/openapi/wiki)）
