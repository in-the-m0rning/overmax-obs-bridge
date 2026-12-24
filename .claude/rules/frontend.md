---
paths:
  - "*.html"
  - "colors.css"
  - "themes.css"
---

# フロントエンド（`overlay.html` / `panel.html` / `panel_vertical.html` / `djclass.html` / `djclass_vertical.html`）

- フレームワーク・ビルドは無く、JS はそれぞれのファイルで完結している。共有しているのは `colors.css`（`<link href="/colors.css">`）と、パネル 4 つの Windows 風の見た目 `themes.css` だけ。設定は URL パラメータで受け取る（一覧は各ファイル先頭のコメントと README）
- `djclass.html` は配信レイアウトの右下の DJ CLASS パネル（440×216・X1456/Y840）を置き換える固定サイズのパネルで、`state.dj_class.modes[state.dj_class.mode]` を出す（`mode=6B` で固定）。作りは `panel.html` と同じ（内側を不透明に塗り、外枠と影は背景画像側。`palette`/`accent` も同じ。pop ではこのパネルはライム）。値が無いときも隠さず「—」を出す（背景の仮テキストを覆うため）。左上のタグは見出しレイヤーと同じ位置で、CLASS UP! のときだけ `--hot` で揺れるので、OBS では見出しレイヤーより上に置く。`/state.json` のポーリングと `ink`/`paint` は他の HTML と同じものを持っている
- 3 つのファイルには同じ処理が重複している（`/state.json` のポーリング、`setJacket` の先読み、リザルトを出す条件 `opt.result && r && inResult && 譜面一致`、色分けの `paint`/`ink`）。1 つを変えたら残りも合わせる。`panel_vertical.html` の JS は `panel.html` と同じもの（違うのは曲名の大きさの定数 `TITLE_MAX`/`TITLE_MIN` だけ）で、CSS の大きさと、パネルの中の並び（`#upper` / `#lower`。BEST 欄は下の段の右端）だけが違う
- **色分け**: JS は要素に `data-mode` / `data-diff` / `data-dlc`（V-Archive の DLC コード `s.dlc`。表示名の `dlc_name` ではない）をつけるだけ。`colors.css` が属性セレクタでカスタムプロパティ `--c` を決め、ボタン数・難易度は各 HTML が `background: var(--c)` で塗る。`ink()` は塗ったあとの `backgroundColor` から、黒か白の文字色を選ぶ。色を JS に書かないこと
- **収録DLC のバッジ**は、色だけでなく形も `colors.css` にまとめてある（`#pack` / `#dlc` の側で決めるのは高さ `--dlc-h` だけ。`ink()` は通さない）。ゲームの選曲画面に合わせた 2 種類で、値はスクリーンショット（1920×1080）の実測
  - タグ（`[data-dlc]` の既定。コラボ・PLI と、未知のパック）: ジャケットの BPM の下の作品名。`--dlc-line` が枠（`border-image`）、`--dlc-text` が文字（`background-clip: text`）で、どちらもグラデーションを渡す。1 色なら `--c` だけでよい
  - 帯（`:is(...)` の一覧にあるオリジナルDLC）: 画面上部のパック名のタブ。`--dlc-art` が地、`--dlc-ink` が文字色（VE5 だけ白）。柄は 184×40（タブの実寸）の座標で描いた SVG を帯の幅に合わせて伸ばす。ゲームの画像は使わない
  - 規則はどれも詳細度が同じで、後に書いたものが勝つ（既定 → 帯 → 個別の行の順）。HTML 側で `#pack` / `#dlc` に直接書いたプロパティは `colors.css` より優先されてしまうので、`colors=0` 用の見た目は `:not([data-dlc])` に書く
  - 新しいパックが出たら、`DLC_FULL_NAMES`（表示名）と `colors.css`（色。オリジナルDLC は帯の一覧にも。`VE`・`VL`・`VS` で始まるコードは前方一致なので不要）の両方に追加する
- panel の BEST / RATE 欄（`#best`）は、縁取りと影をボタン数・難易度のバッジと同じ（黒の縁取り・白い影・高さ 30px）にしている。表示中の値が 100.00% なら `data-best="pp"`、MAX COMBO なら `"mc"` を左隣の `#mark` につけ（PERFECT PLAY が優先）、`colors.css` が `--mark` に入れた画像を背景に出す。`colors=0` でも出る。resultNoData（「—」）や未プレイではつけない。overlay には同じ欄が無い
  - マークはゲームの選曲画面（自己ベストの右）のスクリーンショットに合わせて描いた SVG で、ゲームの画像は使わない。data URI の SVG では Web フォントを使えないので、文字は Bebas Neue の字形をパスにしてある
  - `panel.html` の下の段は「`8B`・MAXIMUM・`Lv. 15 (15.2)`・PERFECT PLAY・100.00%」で `.tight` にしてちょうど収まる幅なので、`#mark` の大きさや余白を変えたらこの組み合わせで確かめる
- 譜面ごとの DJ POWER（`#power`。`s.dj_power`）は、`panel.html` では BEST 欄の真上（`#scores` の中に absolute で置き、下の段の高さと `fitChart` の計算に入れない。幅は BEST 欄にそろえる）、`panel_vertical.html` では BEST 欄（`#mark` があればその）左隣、overlay では `#bottom` の BEST の右に出す。`st.dj_class.enabled` が false か `power=0` なら `body.no-power` で消し、そのときの見た目は DJ POWER の欄が無かったときと同じにする
  - `panel.html` の DJ POWER の幅は、PERFECT PLAY・100.00% のときの BEST 欄（143px）に収まる大きさ。広げると `#mark` に重なる
  - overlay の `#bottom` は、RESULT・MAX COMBO・NEW RECORD・DJ POWER が並ぶとはみ出すので、`fitBottom` が `.tight` で詰める。`align=right` でも確かめる
- `colors=0` の意味は 2 つの HTML で違う。panel は属性をつけず、変更前の見た目（アクセント色 1 色＋枠線）に戻る。overlay はボタン数と DLC だけを灰色に戻し、難易度は変更前と同じく色分けする
- `panel.html` は配信レイアウト背景の 692×216・位置 X24/Y840 に合わせた固定サイズ。Google Fonts を読み込み、`document.fonts.ready` のあとで `fitTitle`/`fitChart` をやり直す。`fitChart` は下の段がはみ出すと `.tight` で詰める
- `panel_vertical.html` は配信レイアウトの縦画面（1080×1920）の楽曲情報パネル（720×300・X20/Y20。上の段の左で、右隣が DJ CLASS）用で、ソースは 720×320・X20/Y0。縦画面の見出しタグは枠の上辺にまたがる（キャンバスの Y6）ので、ソースを 20px 上に広げ、上 17px をキャンバスの地（`--canvas` #161618）、次の 3px を枠の上辺の線で塗って、見出しレイヤーの静的な NOW PLAYING を覆う（OBS では見出しレイヤーより上に置く）。タグの位置・大きさは縦・見出しレイヤーと同じ（`top: 6px; left: 16px`、20px）。中は上の段（`#upper`: ジャケット 168×168 と曲情報・ボタン数・難易度・レベル）と下の段（`#lower`: 右寄せで譜面ごとの DJ POWER と BEST 欄。幅は中身に合わせる。背景画像の BEST / DJ POWER の 2 欄はパネルの地で覆う）。レイアウト側の寸法が変わったらここも合わせる
- `djclass_vertical.html` は縦画面の DJ CLASS パネル（300×300・X760/Y20）用で、ソースは 300×320・X760/Y0。上 20px の作りとタグの位置は `panel_vertical.html` と同じ。JS は `djclass.html` と同じもの（違うのは DJ CLASS を 2 行まで折り返して縮める `fitClass` と `CLASS_MAX`/`CLASS_MIN` だけ）で、片方を変えたらもう片方も合わせる
- **`theme=aero`**（`panel` / `djclass` の横・縦の 4 つ。Aero ガラス版の配信レイアウト用）: JS は `<html>` に `theme-aero` をつけるだけで、見た目は各 HTML の `:root.theme-aero …` の CSS で上書きする。既定（ネオブルータリズム）の規則は変えないこと。直すときは、`theme` なしの表示が前と同じままかも確かめる
  - ソースの大きさは背景画像の窓の外形と同じ（横 706×216・454×216、縦 738×296・308×296）。枠とガラスは背景側なので地は塗らない。中身は枠（左右と下 7px、上は横 31px・縦 30px）の内側に収める。見出し（`#tag`）はタイトルバーに描き、左のアイコンは背景側にある。見出しはメイリオ（`--aero-head`。太さは標準の 400。背景画像の見出しと同じ）で、背景画像の見出しと文字の下端（ベースライン）をそろえる: 横はタイトルバーの上から 22px、縦は 23px。メイリオは文字が行の上寄りに出るので、行の高さと `top` で決めている（NEW RECORD! / CLASS UP! のボタンも同じ高さ）
  - 光沢は `--c` から `color-mix()` で作る（白 62% → 白 20% → 47%/50% の境 → 黒 16% → `--c`）。色は `colors.css` のまま。`ink()` は aero のときだけ境目を変え（中くらいの明るさでは白）、選んだ方を `data-ink` に入れて文字の影に使う
  - `panel` のバー（`.bar`）は aero だけで表示する。バーは DJ POWER の欄（`#power-bar`。`dj_power / dj_power_max`）につけ、DJ POWER を出さないとき（`body.no-power`）だけ BEST / RATE の欄（`#best-bar`。RATE の %）につける。DJ POWER のバーの中には割合（`#power-pct`）を出し、最大値のとき（小数第 4 位まで同じ）だけ `#power-bar` に `.full` をつけて金色にする。% は小数第 3 位を切り捨てる（最大値に届いていないのに 100.00% と出さないため）。`#best-bar` には % も金色もつけない（すぐ右に同じ数値が出るため）。`#mark` は曲情報の右下に重ねるので、出ているときは `:has()` で `#artist`・`.chart` の右を空ける
  - `djclass` は、ランクの色が明るいガラスの上では読めないので、`#body::before` の黒い板に載せる。縦は `#mid` を `display: contents` にして、`#body` の grid に並べ直している
- **`theme=win9x` / `winxp` / `winvista`**（Windows 95/98・XP・Vista 風の配信レイアウト用。同じ 4 つ）: JS（`WIN_THEMES`）が `<html>` に `theme-aero` と `theme-win9x` などの両方をつける。並びと大きさは各 HTML の `:root.theme-aero …` をそのまま使い、`themes.css` の `:root.theme-aero.theme-win9x …` が色・形・フォントだけを上書きする。aero の寸法を変えると 4 つの見た目すべてに効くので、全部で確かめる
  - ソースの大きさ・位置は aero と同じ。窓の枠・地・アイコンは背景画像側。`win9x`・`winxp` の地は不透明の灰色・ベージュ、`winvista` は暗いガラス（文字は白）
  - 見出しは背景画像の見出しと同じフォントで、文字の下端も aero と同じ高さ（横 22px・縦 23px）にそろえる。`win9x`（Microsoft Sans Serif）と `winxp`（Trebuchet MS）はメイリオより 1px 下に出るので `margin-top: -1px`
  - 縦画面のパネルだけの調整は `:root…:has(#above)` で分ける（`#above` は縦の 2 つにだけある）。`#power` は panel（ただの文字）と djclass（欄）で役割が違うので、djclass の方は `.bottom #power` で指定する
  - `win9x` の `#power-pct` は、バーの上で白・外で紺になるよう、`--pct`（JS が入れる割合）を境にしたグラデーションを文字の形に切り抜いている
- 難易度コードは `NM`/`HD`/`MX`/`SC`、ボタン数は `4B`/`5B`/`6B`/`8B`。overlay のカード左の帯は、難易度バッジの `--c` を `--accent` に写したもの
- 見た目の確認には headless Chrome（`chrome.exe --headless=new --screenshot=... --window-size=692,216 --virtual-time-budget=6000 <URL>`）が使える。この環境の Edge は headless で起動直後に終了し、画像を保存しない
