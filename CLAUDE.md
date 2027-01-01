# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## 概要

Overmax（DJMAX RESPECT V の画面認識ツール）のローカル IPC を受信し、OBS 向けに HTML・JSON・テキスト・画像として再配信するブリッジ。Overmax の SSE 応答には CORS ヘッダーが無く OBS ブラウザソースから直接読めないため、同一オリジンで配信し直すのが存在理由。

```text
Overmax (127.0.0.1:30110, SSE GET /events + JSON-RPC POST /rpc)
  → overmax_obs_bridge.py (127.0.0.1:30250)
  → OBS（ブラウザソース / テキスト(GDI+) / 画像ソース）
```

- Python 3.8 以降・標準ライブラリのみ（`from __future__ import annotations` で 3.8 互換を保つ。外部パッケージは追加しない）
  - 例外はプレイ記録の OCR（`bridge/ocr/`）だけで、任意機能として `requirements-ocr.txt` のパッケージ（mss・Pillow・rapidocr-onnxruntime。Python 3.12 まで）を使う。パッケージが無くてもブリッジは動き、プレイ記録は Overmax から取れる列だけになる。OCR 以外の機能には外部パッケージを使わない（NEW RECORD のスクリーンショットも、mss・Pillow ではなく ctypes の GDI と zlib で撮って PNG にしている）
- lint・自動テストは無い（GitHub Actions は exe のビルドとリリースだけ。「自動リリース」を参照）。Python の変更は pyright の型チェックを必ず通す（「型チェック」を参照）。コメント・ログ・UI 文言はすべて日本語

## コマンド

```sh
py -3 overmax_obs_bridge.py                 # 起動（start_bridge.bat も同じ。py が無ければ python）
py -3 overmax_obs_bridge.py --ocr-test a.jpg # リザルト画面のスクショを OCR して、読めた値と検証結果を表示（要 requirements-ocr.txt）
py -3 -m compileall -q overmax_obs_bridge.py bridge  # 構文チェック（テストの代わり）
npx --yes pyright                           # 型チェック（要 Node.js）。0 errors, 0 warnings にする
build_exe.bat                               # dist\overmax_obs_bridge.exe をビルド（PyInstaller と OCR のパッケージを build\venv に入れて使う）
curl http://127.0.0.1:30250/state.json      # 現在の状態を確認
```

- `web/` の HTML・CSS はリクエストのたびに読み直すので、編集は OBS ソースの「更新」で反映される（再起動は不要）。Python 側の変更はブリッジの再起動が必要
- **exe 版**（`build_exe.bat`、PyInstaller の onefile）: `SCRIPT_DIR` は exe のあるフォルダ（`sys.frozen` のとき `sys.executable` 基準）で、出力ファイル・`jackets/`・`cache/` の探索はここ（スクリプトのときは `overmax_obs_bridge.py` のあるフォルダ。`bridge/paths.py` の 1 つ上なので、`paths.py` を別の階層に移すとずれる）。`web/` と `song_titles.json` は exe に同梱（`BUNDLE_DIR` = `sys._MEIPASS`）し、`resource_file("web/panel.html")` のように呼ぶと、exe の横にある同名ファイル（`web/` は付けない）を優先する。配信するファイルは `web/` に置いて `resource_file()` を通す（`web/` はフォルダごと同梱されるので `build_exe.bat` の変更は不要。`web/` の外に置くファイルは `--add-data` に追加する）。バッチは cmd の文字コードで化けないよう ASCII だけで書く。`build_exe.bat` は `build\venv` に `requirements-ocr.txt` も入れ、`--collect-all rapidocr_onnxruntime`（パッケージ内の OCR モデルと設定ファイル）をつけて OCR ごと exe に入れる（約 100 MB）。rapidocr-onnxruntime は Python 3.8〜3.12 なので、バッチは `py -3.12`〜`-3.8` を優先して venv を作る。パッケージの版は `constraints-build.txt` で固定する（Python 3.12 のときだけ効く。上げるときは書き換えて exe の OCR を確かめる）。opencv-python の FFmpeg の DLL（LGPL。動画用で OCR には使わない）は、PyInstaller の前に `build\venv` から消して exe に入れない。最後に `tools/collect_licenses.py` が、venv のパッケージのライセンス文書を `dist\LICENSES.txt` にまとめる（exe と一緒に配る）。OCR のパッケージを入れられなかったら警告を出して OCR なしでビルドし、その exe は起動時と `--ocr-test` で「この exe には OCR が入っていません」と案内する（`FROZEN` のときの分岐）。OCR 入りの exe の確認は、`--ocr-test` の出力が Python 版と一致するかで見る
- **自動リリース**（`.github/workflows/release.yml`）: `main` への push で `build_exe.bat` を実行し、`v日付-連番`（日本時間）のタグで GitHub のリリースに exe と `LICENSES.txt` を載せる。exe の中身に関わるファイルが変わったときだけ動くので、`web/`・`bridge/` の外に exe に入れるファイルを増やしたら、`--add-data` と一緒にワークフローの `paths` にも足す。`build_exe.bat` は OCR を入れられなくても成功で終わるため、ワークフロー側で exe の `--ocr-test` の終了コード（1 = OCR が動かない、2 = 動いたが検証 NG）と、起動して各ページを配信できることを確かめてからリリースする。`--ocr-test` の終了コード・配信するパス・`build\venv` の場所を変えたら、ワークフローも直す。変更内容にはコミットの件名がそのまま載る
- 動作確認には Overmax 本体（または IPC サーバー）が必要。届いたイベントは `bridge_events.log`（JSONL、1MB で `.1` にローテート）に記録されるので、イベントの形を確認するときや不具合を調べるときはまずこれを見る

## 型チェック（pyright / Pylance）

- Python のファイルを変更したら、作業を終える前とコミットの前に `npx --yes pyright` を実行し、`0 errors, 0 warnings` にする。基準は `pyrightconfig.json`（`basic`、直下の `*.py` と `bridge/`）で、VSCode の Pylance も同じファイルを読む
- OCR のパッケージの有無で出るエラーが変わる（Pillow の型情報があるときだけ出るものがある）。`build\venv` があれば `npx --yes pyright --pythonpath build/venv/Scripts/python.exe` も実行し、両方で 0 件にする
- エラーは動作を変えずに直す。呼び出し側の分岐で None にならないと保証されている箇所では、使う前に `assert … is not None` を書く。None になりうる箇所は assert ではなく分岐で扱う
- `# pyright: ignore[ルール名]` は、任意のパッケージの import やパッケージの型情報の不足など、コードでは直せないものだけに使い、ルール名と理由を書く。`pyrightconfig.json` の基準を緩めたり、対象からファイルを外したりしてエラーを消さない

## フォルダ構成

- import の向きは `paths`・`util`・`judge`・`djclass` → `config`・`state` → `overmax/`・`varchive/`・`output/`・`ocr/` → `record/` → `cli`・`app`。`state/` から各サブパッケージを import しない（循環する）
- `state/` の中は、`core.py` の `BridgeState` が窓口で、ほかのファイルは役割ごとの部品（一覧は `state/__init__.py` の先頭）。部品はロックを持たず、`BridgeState` のロックの中だけで使う。ほかのパッケージからは `from ..state import …` で使い、部品を直接 import しない
- 動いているスレッドの一覧は `app.py` の先頭にある
- パッケージの中は相対 import で書く。起動ファイルの名前（`overmax_obs_bridge.py`）と、ユーザーが編集・配置するファイル（`bridge.ini`・`varchive.json`・`song_titles.json` など）の場所は、ショートカットや手順書が参照しているので変えない

## 関数とファイルの長さ

- 関数とファイルを長くしすぎない。目安は、関数が 50 行、Python と JS のファイルが 300 行まで。コードを足して超えそうなときは、足す作業の中で分ける（あとでまとめて分けようとしない）
  - 今超えているのは `bridge/state/core.py`（約 430 行。`BridgeState` の窓口のメソッドが並ぶため）と、`web/state.js` の `watchState`（55 行）だけ。`core.py` に判定や計算を足すときは、`state/` の部品の方に書く
  - HTML と CSS のファイルには行数の目安を設けない。HTML の中の `<script>` は短く保ち、2 つ以上の HTML で使う処理は共通の JS に置く（`.claude/rules/frontend.md`）
- 分けるときは行数ではなく役割で区切り、何をするものかが名前で分かる関数・ファイルにする。行数を減らすために、コメントを削ったり、複数の文を 1 行に詰めたり、1 か所でしか使わない数行を意味なく切り出したりしない
- 流れの長い処理は、全体の順番が読める短い関数（`PlayRecorder._record_play` など）と、各段階の関数に分ける。順番に理由があるところと、分けたファイルの役割は、コメントに書く
- ファイルを分けたり移したりしたら、`docs/development.md` の表と、`CLAUDE.md`・`.claude/rules/` に書いてある名前も直す

## アーキテクチャ（`bridge/`）

- **変更検知は `version` カウンタ**: 状態が変わると `_touch()` で増える。待つ側は `wait_change(version, timeout)` を使う（`_touch()` が `_change_cond` で起こすので、`_touch()` は必ずロックの中で呼ぶ）。1 つのイベントで続けて何度か変わる（曲 → 結果など）ので、`CHANGE_SETTLE`（10ms）待ってから `snapshot()` を取り、途中の状態を表示しない
  - HTML には WebSocket（`/ws`、`bridge/output/websocket.py`）で `/state.json` と同じ内容を送る。受け取る処理は `web/state.js` の `watchState` で、`version` が変わったときだけ描画する。つながらないあいだは `/state.json` を約 400ms ごとにポーリングする（`poll` パラメータで変更可、最小 150）。イベントが届いてから表示まで約 20ms（実測。ポーリングだけのときは平均 200ms・最大 400ms）
  - SSE やロングポーリングに変えない。Chromium は同じホストへの HTTP 接続を 6 本に制限していて、12 ページで試すと SSE は 6 ページしかつながらなかった（WebSocket は全ページ）。OBS のブラウザソースも Chromium なので、ソースが多いと止まる
  - `BaseHTTPRequestHandler` は HTTP/1.0 で応答するので、WebSocket の応答（HTTP/1.1 101）だけは `send_response` を使わずに書いている
  - `web_version`（配信する HTML・CSS・JS の中身のハッシュ。起動時に 1 回だけ計算）が、ページを読み込んだときの値から変わったら、`state.js` がページごと読み直す。OBS のソースは「更新」するまで古いページのまま動くので、exe を新しくしても、古い HTML の表示が残っていた（見出しは HISTORY なのに中身が曲情報、2026-12-30）。ブリッジを起動したまま `web/` を編集したときは変わらない（ソースの「更新」が必要）
  - テキストと `jacket.jpg` のスレッドも `wait_change` で待つ。書けなかった・取れなかったときだけ 0.2 秒ごとにやり直す
- **Overmax との連携**: 接続先の解決・Overmax の起動・DLC の表示名・曲名の置き換え・楽曲情報の詳細は `.claude/rules/overmax.md` にある（`bridge/overmax/` などを扱うときに読み込まれる。読み込まれていなければ、編集の前に読む）
- **設定ファイル `bridge.ini`**: `SCRIPT_DIR` に置く INI（`[bridge]` の `overmax_dir`）。`main()` は `--overmax-dir` が無いときだけ `load_bridge_config` で読み、`clean_overmax_dir` でフォルダのパスにそろえて `args.overmax_dir` に入れる（以降の処理は `args.overmax_dir` だけを見る）。ファイルが無ければひな形（`BRIDGE_CONFIG_TEMPLATE`）を作る。Windows のパスの `\` をそのまま書けるよう JSON にはせず、`%` を展開しないよう `interpolation=None` にしている。読み込みは起動時の 1 回だけ。PC ごとのパスを書くので `.gitignore` 済み
- **二重起動の防止**: HTTP サーバーは `BridgeServer`（`bridge/output/server.py`）を使う。`ThreadingHTTPServer` のままだと `SO_REUSEADDR` が有効で、Windows では使用中のポートも開けてしまい、2 つのブリッジが動いてプレイ記録が二重に書かれる。2 つ目は `main()` でポートを開けずに終了コード 1 で終わる（Overmax の起動や各スレッドの開始より前）
- **ほかのサイトからの読み取りを断る**: 127.0.0.1 で待ち受けていても、同じ PC のブラウザで開いた外部のサイトからは要求が届き、ニックネームやプレイの内容を読まれる。`is_own_page`（`bridge/output/server.py`）が Host と Origin を確かめ、違えば 403 を返す（WebSocket も含む）。CORS のヘッダー（`Access-Control-Allow-Origin`）はつけない。別のオリジンのページから読む機能を足すときも、`*` にはしない
- **譜面の同一性**は `(song_id, mode, diff)`（`chart_key`）。別の譜面に移るとリザルトを消す
- **ログ**は `log()`（print）。出力をファイルやパイプにリダイレクトすると cp932 になり、⚙ などで `UnicodeEncodeError` が出てログを出したスレッドごと止まる（Overmax に再接続しなくなった）ので、`main()` の最初の `make_output_safe()` で表せない文字を `?` にしている。exe は環境変数 `PYTHONUTF8` を無視するので、exe で確かめるときも cp932 になる

### 画面とリザルト判定（壊しやすいところ）

- `scene` は Overmax の生の値、`display_scene` は最後に認識できた Unknown 以外の画面。リザルト中かどうかは常に `display_scene.startswith("Result")` で判断する（認識が一瞬 Unknown になっても表示を保つため）。Python と HTML の両方で同じ条件を使っている
- `phase`（`select`/`play`/`result`/`unknown`）は見出し用の大まかな状態（`state/scene.py` の `compute_phase`）。panel は `select` と `unknown`（起動してからまだ画面を認識していないか、曲が届いていない）のとき見出しを HISTORY にする（曲情報を出しているときも同じ）。`play` にするのは、曲が届いていて `Gameplay`/`Paused` を認識したとき（Overmax がゲームの起動中の画面を `Gameplay` と誤認識することがあり、曲を見ないと選曲画面に入るまで NOW PLAYING になる）で、接続したときに届いた前回の曲しか無いとき（`song_old`。Overmax が先に起動していると、画面が Unknown でも前回の曲が届く）は、選曲画面かリザルト画面を認識するか、プレイ画面が `PLAY_CONFIRM`（5 秒）続くまで `play` にしない。Unknown のあいだは最後に認識できた画面の `phase` を保つ。Overmax はゲームのウィンドウが非アクティブになると Unknown を送ってキャプチャを止める（v0.4.3 のソースと実ログで確認）ので、Unknown が長く続いてもプレイ中とは限らない。以前は選曲画面から Unknown が 60 秒続いたら `play` にしていたが、選曲画面のまま OBS などを操作すると NOW PLAYING になってしまい、実ログ（2026-11-30〜12-23）ではプレイ 65 回すべてで `Gameplay` を認識できていたため、既定で無効にした（`--select-grace 秒` で有効にできる）
- `phase` が `play` になった時点で前回のリザルトを消し、そのときの自己ベストを `baseline` として保存する。リザルトから選曲画面に戻ったときもリザルトと `baseline` を消す（プレイ画面を認識できなかった同じ譜面の再プレイに、前回の NEW RECORD を持ち越さないため）
- リザルト画面で届く `rate` は**今回の結果**で、自己ベストではない。`_keep_previous_best` で BEST 欄を前の値のまま保つ。選曲画面で読んだ値には `best_known=True` をつける（0% は未プレイと分かっている）
- `play_verified` は選曲画面でも届くので、リザルト画面のものだけを結果として扱う。`song_detected`/`context_updated` の rate もリザルト画面では結果として記録する（`play_verified` が来なくても RESULT を出すため）
- RATE は `_record_result_locked` の最初で小数第 2 位に丸めてから比べる。Overmax の RATE は 32 ビットの小数（99.33 なら 99.33000183…）で届き、丸めないと自己ベストと同じ RATE でも更新したことになる
- NEW RECORD は次のどれかで成立する（`state/new_record.py` の `judge_new_record`）: Overmax の `is_pb`、`baseline` より高い rate、同じリザルト画面で一度成立済み。更新したら `song.best_rate` も書き換える。判定理由はコンソールに出る
- Overmax は RATE 80% 未満（`MIN_VALID_RATE`）のリザルトを無効として扱い、リザルト画面で曲や rate を送らない（画面の切り替わりだけ届く）。そのため HTML 側は、譜面一致の結果が無くてもリザルト画面にいる間は RESULT を出す（`web/common.js` の `resultView` の `noData`。panel は RATE 欄を「—」、overlay は「RESULT —」）。NEW RECORD の判定はできない（選曲画面の自己ベストも 0% で届くので、OCR で RATE が分かっても比べられない。CSV の `is_new_record` も、80% 未満では画面の NEW RECORD の帯だけで決め、`prev_best_rate` は画面の差から計算する）
- 80% 以上でも、認識が途切れて結果が届かないことがある（実ログで 42 プレイ中 2 回）。そのときは `PlayRecorder._show_ocr_result` が OCR の値を `record_ocr_result` で `result` に入れる。Overmax の結果が届いていれば何もせず、後から届けばそちらで上書きする。`result` がどちらのものかは `record_snapshot()` の `overmax_result` で分かる

### プレイ記録と DJ CLASS

- プレイ記録（`bridge/record/` / `bridge/ocr/`）の詳細は `.claude/rules/record.md`、DJ CLASS・譜面ごとの DJ POWER・NEW RECORD のスコアの保留の詳細は `.claude/rules/djclass.md` にある（該当するファイルと `bridge/state/` を扱うときに読み込まれる。読み込まれていなければ、編集の前に読む）

### ジャケット（`bridge/output/jacket.py` の `JacketStore`）

`jackets/{id}.jpg`（手動で置く差し替え）→ `jacket_cache/` → V-Archive からダウンロード の順に探す。取得に失敗した曲は、タイムアウトなど一時的な失敗なら `JACKET_RETRY_BASE`（3 秒）から倍にして最大 `JACKET_RETRY_MAX`（120 秒）、403/404/410（画像が無い）なら `JACKET_MISSING_RETRY`（600 秒）のあいだ取りにいかない。中身はマジックバイトで画像か確認する。

- HTML の `setJacket` も、読み込みに失敗したら曲が変わるまで 1〜5 秒間隔で読み直す（`web/common.js` の `loadJacket`。URL に `?retry=n` をつける）

- localhost 向けの `OPENER`（`bridge/overmax/client.py`）はプロキシを無効にしている（Windows のシステムプロキシ対策）が、ジャケット取得はシステムのプロキシ設定に従う。この 2 つを混ぜない
- OBS の画像ソースは更新日時（秒単位）の変化で再読み込みするため、`jacket.jpg` の mtime を必ず 1 秒以上進める。画像が無い曲では `jacket.jpg` を削除する

### ファイル書き込み

`atomic_write` / `atomic_write_bytes` は一時ファイル + `os.replace` で書き、失敗したら最大 5 回やり直す（OBS がファイルを開いていると Windows で置換に失敗するため）。出力ファイルは必ずこの関数で書く。

例外は追記していく `play_records.csv` で、`PlayRecordWriter` が UTF-8（BOM 付き。Excel で文字化けしないため）で追記する。Excel で開いたままで書けないときは `play_records.pending.csv` に退避し、次に書けたときに元のファイルへ戻す。先頭行が `RECORD_COLUMNS` と違う既存のファイルと、UTF-8 で読めないファイル（Excel で「CSV (コンマ区切り)」として保存し直すと Shift-JIS になる）は、日時つきの別名に移して新しく始める。

## フロントエンド（`web/`）

HTML・CSS・JS の決まり（共通の JS の分け方、色分けの仕組み、各パネルの寸法と配置など）は `.claude/rules/frontend.md` にある（`web/` のファイルを扱うときに読み込まれる）。

## 新しい項目を追加するとき

楽曲の項目は `SongBuilder.build`（`bridge/overmax/song_info.py`）→ `/state.json` → `panel.js` や各 HTML の `render()` の順に流れる。テキストファイルを増やすときは `bridge/output/text.py` の `text_outputs()` の dict に追加するだけでよい。項目・URL パラメータ・コマンドラインオプションを増やしたら `docs/` の表も更新する（下の「説明書」を参照）。配信する HTML・CSS・JS を増やすときは、`web/` に置いて `bridge/output/server.py` の `WEB_FILES` にパスを追加し、`release.yml` の起動確認のパスにも足す。

プレイ記録の列を増やすときは `RECORD_COLUMNS`（`bridge/record/writer.py`）と `build_row`（`bridge/record/row.py`）に追加し、`docs/records.md` の「記録される列」の表も更新する（列の構成が変わると、ユーザーの既存の CSV は別名に移される）。

## 説明書（`README.md` と `docs/`）

- `README.md` には、使い始めるのに必要なこと（用意するもの・手順・主な設定・よくある問題）だけを書き、100 行ほどに保つ。細かい動作・一覧表・開発者向けの話は `docs/` に書いて、README からはリンクする
- `docs/` の分け方: `setup.md`（起動と設定）、`panels.md`（パネルと楽曲カード・URL パラメータ・テーマ）、`djclass.md`（DJ CLASS・DJ POWER）、`records.md`（NEW RECORD の判定・プレイ記録・累計・スクリーンショット）、`customize.md`（曲名・色・ジャケット）、`reference.md`（コマンドラインオプション・出力ファイル・HTTP のパス・通信する相手）、`troubleshooting.md`、`development.md`（構成・ビルド・確認できていること）
- 見出しを変えたら、ほかのファイルからの `#見出し` のリンクも直す
