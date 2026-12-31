# DJ CLASS と DJ POWER

## DJ CLASS（`djclass.html`）

今プレイしているボタン数（4B / 5B / 6B / 8B）の DJ CLASS を、[V-Archive](https://v-archive.net) の Open API から取得して表示します。選曲画面でボタン数を切り替えると、表示もそのボタン数に切り替わります。

「DJMAX Twitch配信レイアウト」（ネオブルータリズム版）の右下にある DJ CLASS パネル（440 × 216）と同じデザインで、仮のテキスト部分を実際の値に置き換えます。[配信レイアウト用パネル](panels.md#配信レイアウト用パネルpanelhtml)と同じく、パネルの内側は不透明で、外枠の線と色付きの影は背景画像側のものが見えます。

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

- 起動したときに 4 つのボタン数をすべて取得し、その後は 600 秒ごと（`--djclass-interval`）に取り直します。ボタン数を切り替えたときは手元の値をすぐ表示します
- 自己ベストを更新した（NEW RECORD の）リザルト画面から選曲画面に戻ったら、そのボタン数をすぐ取り直します。V-Archive への登録が遅れることがあるので、そのあと 5 分間は、そのボタン数だけ 60 秒ごとに取り直します。記録を更新しなかったプレイでは取り直しません。NEW RECORD の判定は楽曲情報パネルと同じです（RATE 80% 未満のリザルトなど、判定できないときは取り直しません）
- リザルト画面から選曲画面に戻らずに次のプレイを始めたときは、すぐには取り直しません（次の定期の問い合わせで反映されます）
- このブリッジは V-Archive に記録を登録しません。V-Archive に記録を登録して DJ POWER が変わると、表示が変わります。選曲画面に戻った時点で V-Archive にまだ記録が反映されていなければ、そのあとの取り直しで反映されます
- V-Archive は個人が運営しているサービスです。負荷をかけないよう、`--djclass-interval` は必要以上に短くしないでください
- V-Archive は同時に呼ぶと 429 を返すことがあるので、1 件ずつ順番に呼びます。429 が返ったら 60 秒止めます
- 取得に失敗しても、前回の値を表示し続けます（60 秒後に再試行）

### 表示

- 左にエンブレム（置いたときだけ）、右の上の段にボタン数のバッジ（色は [colors.css](customize.md#色分けcolorscss) のボタン数の色）、右の中の段に DJ CLASS、下の段の右端に DJ POWER を出します。DJ POWER の数値は V-Archive の `djPowerConversion`（TOP 100 の合計から換算した値。最大 10,000）で、小数第 4 位まで表示します（小数点以下は少し小さく暗く。色は `djclass.html` の `--sub`）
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
| `theme=aero` | [Aero ガラス版の配信レイアウト](panels.md#aero-ガラス版の配信レイアウトthemeaero)用の見た目にする |
| `theme=win9x` / `winxp` / `winvista` | [Windows 95/98・XP・Vista 風の配信レイアウト](panels.md#windows-9598xpvista-風の配信レイアウトthemewin9x--winxp--winvista)用の見た目にする |
| `frame=1` | `theme` と一緒に指定すると、[窓の枠と地も描く](panels.md#窓の枠と地も描くframe1)（背景画像が要らなくなる） |
| `debug=1` | 未設定・未取得のときに状態を表示 |
| `poll=400` | ブリッジからの通知（WebSocket）を使えないとき、状態を確認する間隔（ミリ秒。既定 400、最小 150） |

## 縦画面レイアウト用の DJ CLASS パネル（`djclass_vertical.html`）

縦画面の上の段、楽曲情報パネルの右隣にある DJ CLASS パネル（300 × 300、位置 X760・Y20）を置き換えます。表示する内容・CLASS UP! / +DJ POWER の演出・エンブレム・色分け・URL パラメータは [DJ CLASS](#dj-classdjclasshtml)（`djclass.html`）と同じで、[設定](#設定)も共通です。

- OBS（縦キャンバス）: ブラウザソース URL `http://127.0.0.1:30250/djclass-vertical`、幅 300・高さ 320、位置 X760・Y0
- **縦・見出しレイヤーより上に置いてください。** 楽曲情報パネルと同じく、ソースは枠より 20px 上（Y0）から始まり、見出しレイヤーの「DJ CLASS」を覆って、同じ位置に DJ CLASS / CLASS UP! のタグを出します
- 上からボタン数のバッジ、DJ CLASS、DJ POWER の順です。DJ CLASS は 2 行まで折り返し、入りきらないときは 34px から 18px まで縮小します。エンブレムを置いたときは、DJ CLASS の左に 88 × 77 で出します

## 譜面ごとの DJ POWER

表示中の譜面（曲・ボタン数・難易度）の DJ POWER を、V-Archive に登録されている自分の記録から取得して表示します。`varchive.json` の[設定](#設定)は DJ CLASS と共通で、DJ CLASS のパネルを使わない場合も設定が必要です。

- 表示する場所は、`/panel` では自己ベストの欄の上、`/panel-vertical` では自己ベストの左、`/`（楽曲カード）では自己ベストの右です。`theme=aero`（`win9x` などの Windows 風も同じ）では、どちらのパネルも自己ベストの左に、バーと並べて出します。テキストソースでは `obs_text\dj_power.txt` を読み込みます
- ゲームのリザルト画面と同じく、小数第 4 位まで表示します（1 譜面の最大は 100 前後）。DJ CLASS パネルの DJ POWER（TOP 100 の合計から換算した値）とは別の値です
- V-Archive に記録の無い譜面（未プレイなど）は「—」になります。RATE が低く、V-Archive が DJ POWER を 0 としている記録は「0.0000」と出ます
- 表示するのは自己ベストの DJ POWER です。リザルト画面でも、今回のプレイの値ではありません
- 起動したときに 4 つのボタン数の記録をすべて取得し、その後は [DJ CLASS](#いつ取得するか) と同じタイミングで、新しく更新された記録だけを取得します
- 自己ベストを更新したときは、V-Archive に記録が登録されると表示が変わります。[プレイ記録の OCR](records.md#ocr-の準備) が使えるときは、登録を待たず、リザルト画面から読み取った DJ POWER を表示します
- OCR が使えるときは、NEW RECORD のスコアと DJ POWER を同時に切り替えます（→「[スコアと DJ POWER を同時に出す](records.md#スコアと-dj-power-を同時に出す)」）
- その譜面の DJ POWER の最大値は、`/state.json` の `song.dj_power_max` で確認できます。最大値は SC かどうかとレベルで決まるので、記録の無い譜面でも、同じレベルの記録がどれかの譜面にあれば分かります
- 表示しないときは、ブラウザソースの URL に `?power=0` をつけます
