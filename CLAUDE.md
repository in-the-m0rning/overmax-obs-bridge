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
  - 例外はプレイ記録の OCR（`result_ocr.py`）だけで、任意機能として `requirements-ocr.txt` のパッケージ（mss・Pillow・rapidocr-onnxruntime。Python 3.12 まで）を使う。パッケージが無くてもブリッジは動き、プレイ記録は Overmax から取れる列だけになる。OCR 以外の機能には外部パッケージを使わない（NEW RECORD のスクリーンショットも、mss・Pillow ではなく ctypes の GDI と zlib で撮って PNG にしている）
- ビルド・lint・自動テストは無い。コメント・ログ・UI 文言はすべて日本語

## コマンド

```sh
py -3 overmax_obs_bridge.py                 # 起動（start_bridge.bat も同じ。py が無ければ python）
py -3 overmax_obs_bridge.py --overmax-port 30110 --no-jacket-download --no-text
py -3 overmax_obs_bridge.py --ocr-test a.jpg # リザルト画面のスクショを OCR して、読めた値と検証結果を表示（要 requirements-ocr.txt）
py -3 -m py_compile overmax_obs_bridge.py result_ocr.py  # 構文チェック（テストの代わり）
build_exe.bat                               # dist\overmax_obs_bridge.exe をビルド（PyInstaller と OCR のパッケージを build\venv に入れて使う）
curl http://127.0.0.1:30250/state.json      # 現在の状態を確認
```

- `overlay.html` / `panel.html` / `panel_vertical.html` / `djclass.html` / `djclass_vertical.html` / `colors.css` はリクエストのたびに読み直すので、編集は OBS ソースの「更新」で反映される（再起動は不要）。Python 側の変更はブリッジの再起動が必要
- **exe 版**（`build_exe.bat`、PyInstaller の onefile）: `SCRIPT_DIR` は exe のあるフォルダ（`sys.frozen` のとき `sys.executable` 基準）で、出力ファイル・`jackets/`・`cache/` の探索はここ。HTML・CSS は exe に同梱（`BUNDLE_DIR` = `sys._MEIPASS`）し、`resource_file()` が exe の横の同名ファイルを優先する。配信するファイルを増やしたら `resource_file()` を通し、`build_exe.bat` の `--add-data` にも追加する。バッチは cmd の文字コードで化けないよう ASCII だけで書く。`build_exe.bat` は `build\venv` に `requirements-ocr.txt` も入れ、`--collect-all rapidocr_onnxruntime`（パッケージ内の OCR モデルと設定ファイル）をつけて OCR ごと exe に入れる（約 100 MB）。rapidocr-onnxruntime は Python 3.8〜3.12 なので、バッチは `py -3.12`〜`-3.8` を優先して venv を作る。入れられなかったら警告を出して OCR なしでビルドし、その exe は起動時と `--ocr-test` で「この exe には OCR が入っていません」と案内する（`FROZEN` のときの分岐）。OCR 入りの exe の確認は、`--ocr-test` の出力が Python 版と一致するかで見る
- 動作確認には Overmax 本体（または IPC サーバー）が必要。届いたイベントは `bridge_events.log`（JSONL、1MB で `.1` にローテート）に記録されるので、イベントの形を確認するときや不具合を調べるときはまずこれを見る

## アーキテクチャ（`overmax_obs_bridge.py`）

スレッド 7 本（`--no-record` と `--no-screenshot` の両方のときは 6 本。DJ CLASS が有効なら 1 本増える）が `BridgeState`（ロック付きの共有状態）を介してやり取りする。

| スレッド | 役割 |
| --- | --- |
| `OvermaxClient.run_forever` | SSE を受信して `handle_event` で状態を更新。30 秒無音（Overmax は 15 秒ごとに ping）か切断で 2 秒後に再接続し、接続先も毎回解決し直す |
| `OvermaxClient.info_loop` | RPC `get_song_info` で楽曲情報を取る。`song_info()` がキャッシュに無い曲を頼み（最後に頼まれた 1 曲だけを追う）、取れたら `_fill_current_song` で表示中の曲の項目を埋める。失敗したら 0.5 秒から倍にして最大 10 秒間隔で再試行 |
| `text_writer_loop` | 0.2 秒ごとに `version` を見て、変わった `obs_text/*.txt` だけを書き換える |
| `jacket_file_loop` | 曲が変わったら `obs_text/jacket.jpg` を差し替える。取れなかったら同じ曲のあいだ 0.2 秒ごとに `JacketStore.get` を呼び直す（実際に取りにいく間隔は `JacketStore` が決める） |
| `phase_loop` | 0.5 秒ごとに `update_phase()` を呼ぶ。時間の経過だけで変わる `phase`（Unknown が続いたらプレイ中）を反映して `version` を進める |
| `PlayRecorder.run` | `result_seq` が変わったら（リザルト画面に入ったら）画面を OCR して、1 プレイ 1 行を `play_records.csv` に追記する。NEW RECORD ならリザルト画面を `screenshots/` に保存する。`--no-record` と `--no-screenshot` の両方のときは起動しない |
| `DjClassFetcher.run` | `varchive.json`（または `--varchive-nickname`/`--varchive-token`）があるときだけ起動。V-Archive Open API から 4B〜8B の DJ CLASS を取って `set_dj_class` で入れる |
| メイン（`ThreadingHTTPServer`） | `/`・`/panel`・`/panel-vertical`・`/djclass`・`/djclass-vertical`・`/colors.css`・`/state.json`・`/jacket/{id\|current}.jpg`・`/emblem/{tier}.png` |

- **変更検知は `version` カウンタ**: 状態が変わると `_touch()` で増える。HTML 側は `/state.json` を約 400ms ごとにポーリングし（`poll` パラメータで変更可、最小 150）、`version` が変わったときだけ描画する
- **接続先の解決**: `endpoint_candidates()` が `overmax_dirs()`（`--overmax-dir`、`OVERMAX_DATA_DIR`、`%LOCALAPPDATA%\Overmax`、スクリプトのフォルダ、カレント）の `cache/ipc_endpoint.json` を候補にし、更新日時が一番新しいものを使う。ポータブル版の Overmax（overmax.exe の横に cache/ がある）は `--overmax-dir` を指定しないと見つからない（接続は既定ポート 30110 で成功してしまうので気づきにくい）
- **Overmax の起動**: `main()` はポートを開けたあと、他のスレッドを動かす前に `start_overmax_if_needed()` を呼ぶ。`overmax.exe` のプロセスが無ければ（System32 の `tasklist` で確認。IPC に接続できるかでは判断しない。Overmax 側で連携をオフにしていると二重に起動してしまうため）、`overmax_dirs()` の順に探した `overmax.exe` を `DETACHED_PROCESS` で起動する（ブリッジを閉じても残る）。exe 版はブートローダーが `SetDllDirectoryW(_MEIPASS)` と `_PYI_*` の環境変数を設定していて、どちらも子プロセスに引き継がれる（実験で確認）ので、`launch_overmax` は起動する間だけ DLL の検索先を外し、`_PYI_*` を除いた環境変数で起動する。DLL の検索先はプロセス全体の設定なので、他のスレッドが動き出す前に呼ぶこと。起動したら `OVERMAX_START_WAIT` 秒は `run_forever` が「接続できません」の警告を出さない。`--no-overmax-launch` で無効。動作確認は `overmax.exe` という名前のダミー（作業用フォルダで `csc.exe` でビルド）で行い、ブリッジは Git Bash の `timeout` ではなく PowerShell の `Stop-Process` で止める（`timeout` は起動した Overmax ごと止めてしまう）
- **DLC の表示名**: `build_song` の `dlc_name` は `DLC_FULL_NAMES`（コード → 省略しない正式名の対応表）→ `cache/dlcs.json`（`endpoint_candidates()` と同じ候補から読む）→ コードの順で決める。V-Archive の名前は一部が省略形（`EMOTIONAL S.` など）なので、対応表が優先。新しいパックが出たら対応表に追加する
- **曲名の置き換え**: Overmax の曲データは V-Archive の songs.json そのもので、曲名は韓国語の表記しか無い（Overmax の言語設定は UI だけ）。`build_song` は `SongTitles.apply` で `song_titles.json`（`resource_file()` 経由。exe に同梱、横に置けば優先）の対応表を引き、`title` を置き換える（元の表記は `title_original`）。キーは曲名（NFC・空白をそろえて比較）か song_id の文字列、値は文字列か `{title, composer}`。更新日時を 2 秒ごとに見て読み直す。対応の無いハングルの曲名は song_id ごとに 1 回ログに出す
- **楽曲情報**: SSE の context（`song_id`/`mode`/`diff`/`rate` など）に RPC `get_song_info` の結果（曲名・作曲者・dlc・`patterns[]` の level と `floor_name`）を `build_song` で合わせる（情報から決まる項目は `_info_fields`）。RPC 結果は song_id ごとにキャッシュ。Overmax は RPC エラーを HTTP 500 + JSON で返す
  - SSE のスレッドでは RPC を呼ばない（Overmax の応答待ちで画面の切り替わりの処理まで止まり、失敗した曲はパック・作曲者・レベルが次のイベントまで空のままだった）。キャッシュに無ければ空の項目で表示し、`info_loop` が取れた時点で `BridgeState.update_song` で埋める（譜面 `(song_id, mode, diff)` が変わっていれば何もしない）
  - 曲の組み立てから `set_song` までと、`info_loop` のキャッシュ登録から反映までは `_song_lock` で順番に行う（組み立てた直後に反映され、そのあと空の曲で上書きされるのを防ぐ）。ロックの順は `_song_lock` → `BridgeState._lock`
- **譜面の同一性**は `(song_id, mode, diff)`（`chart_key`）。別の譜面に移るとリザルトを消す
- **ログ**は `log()`（print）。出力をファイルやパイプにリダイレクトすると cp932 になり、⚙ などで `UnicodeEncodeError` が出てログを出したスレッドごと止まる（Overmax に再接続しなくなった）ので、`main()` の最初の `make_output_safe()` で表せない文字を `?` にしている。exe は環境変数 `PYTHONUTF8` を無視するので、exe で確かめるときも cp932 になる

### 画面とリザルト判定（壊しやすいところ）

- `scene` は Overmax の生の値、`display_scene` は最後に認識できた Unknown 以外の画面。リザルト中かどうかは常に `display_scene.startswith("Result")` で判断する（認識が一瞬 Unknown になっても表示を保つため）。Python と HTML の両方で同じ条件を使っている
- `phase`（`select`/`play`/`result`/`unknown`）は見出し用の大まかな状態（`_compute_phase`）。panel は `select` のとき見出しを CHOOSING にする。`Gameplay`/`Paused` ならすぐ `play`。Unknown は、直前が選曲画面なら `select_grace` 秒（`--select-grace`、既定 60、0 で無効）続いたら `play` にする。ユーザー環境ではプレイ画面を認識できないプレイがある一方、選曲画面でも 10〜60 秒認識が途切れることがある（実ログで確認）ので、短くすると選曲中に見出しが切り替わる
- `phase` が `play` になった時点で前回のリザルトを消し、そのときの自己ベストを `baseline` として保存する。リザルトから選曲画面に戻ったときもリザルトと `baseline` を消す（プレイ画面を認識できなかった同じ譜面の再プレイに、前回の NEW RECORD を持ち越さないため）
- リザルト画面で届く `rate` は**今回の結果**で、自己ベストではない。`_keep_previous_best` で BEST 欄を前の値のまま保つ。選曲画面で読んだ値には `best_known=True` をつける（0% は未プレイと分かっている）
- `play_verified` は選曲画面でも届くので、リザルト画面のものだけを結果として扱う。`song_detected`/`context_updated` の rate もリザルト画面では結果として記録する（`play_verified` が来なくても RESULT を出すため）
- NEW RECORD は次のどれかで成立する（`record_result`）: Overmax の `is_pb`、`baseline` より高い rate、同じリザルト画面で一度成立済み。更新したら `song.best_rate` も書き換える。判定理由はコンソールに出る
- Overmax は RATE 80% 未満（`MIN_VALID_RATE`）のリザルトを無効として扱い、リザルト画面で曲や rate を送らない（画面の切り替わりだけ届く）。そのため HTML 側は、譜面一致の結果が無くてもリザルト画面にいる間は RESULT を出す（`resultNoData`。panel は RATE 欄を「—」、overlay は「RESULT —」）。NEW RECORD の判定はできない

### プレイ記録（`PlayRecorder` / `result_ocr.py`）

- `result_seq` は `set_scene` で、`display_scene` が Result 以外（Unknown を除く）から Result に変わったときだけ 1 増える。起動直後にすでにリザルト画面だった場合（プレイを見ていない）は数えず、リザルト中に認識が一瞬 Unknown になっても二重に数えない
- `PlayRecorder` は `record_snapshot()`（`seq`・楽曲・結果・`baseline` をロック内でまとめて取る）で状態を読む。リザルトから選曲画面に戻ると `result` と `baseline` が消えるので、記録にはリザルト画面にいる間に取ったスナップショットを使う（`prev_best_rate` は `baseline` から）
- カウントアップ演出の途中の値を拾わないよう、`reconcile` に通った読み取りが 2 回続けて同じ（`stable_key`）になるまで 0.5 秒ごとに読み直す（最大 12 秒）。1 回しか通らなければ `ocr_status` に `;single_read`、読めなければ `failed:…` をつけ、そのときの画面を `ocr_failed/` に残す（最新 30 枚）
- `result_ocr.py` の読み取り位置（`ROI` など）は 1920×1080 基準で、他の 16:9 の画面は拡大縮小して合わせる。
- リングの周りの数字（MAX 100% / MAX 1~90% / BREAK / BEST COMBO）は判定数の割合で位置が変わる。決まった位置で読むと別の見出しの数字を拾う（4B の画面で MAX 100% の位置に MAX 1~90% があった）ので、`RING_AREA` を文字検出（`use_det=True`）して見出しを探し（`_find_ring_labels`、RATE の `91.90%` などと取り違えないよう小数点を含む文字は除く）、見出しのすぐ上の色のついた列だけを読む（`_number_above`。1 桁の数字は広い範囲のままだと読めない）。見出しが見つからない値は None にして突き合わせを省く。BEST COMBO だけは必須の値なので、見つからなければ決まった位置（`ROI["best_combo"]`）で読む
- `reconcile` は画面上の重複する値（MAX 100% と BREAK は左の判定欄とリングの周りの 2 か所に出る、MAX 90%〜1% の合計は「MAX 1~90%」）で突き合わせ、1 つだけ読めない値はこの関係から補う。RATE・SCORE は判定の数から計算でき、食い違ったら記録は残して `warn:` をつける
- **NEW RECORD のスクリーンショット**: `PlayRecorder.run` は `wait_result_seq`（`set_scene` が `result_seq` を増やすと `_result_cond` で起きる）で待ち、`_record_play` の最初に `ResultShooter` のスレッドを起こす。OCR は 1 回に数秒かかり、読み終わってから撮るとすぐに抜けたときに撮れなかったため、撮影は OCR と切り離して検知直後から 0.2 秒ごとに撮り続ける。OCR の読み取りが済んだ（または抜けた）ら `finish()` で止め、NEW RECORD の帯が写っている最新の画面（`result_ocr.band_is_new_record_bgra`）→ 無ければ最新の画面を選ぶ（抜ける直前の暗転途中を避けるため）。`build_row` の `is_new_record`（CSV と同じ判定）が立ったときだけ `_save_shot` で PNG にして保存する。`display_scene` は認識が途切れてもリザルトのままなので、暗転などを撮らないよう生の `scene` が Result のときだけ撮る（`record_snapshot` の `scene`、撮った後にも確かめる）。撮影は `result_ocr.grab_game`（ctypes の GDI。mss と同じ BitBlt）、PNG 化は `result_ocr.encode_png`（zlib）で、OCR のパッケージが無くても `--no-ocr` でも動く。`--no-record` のときは `writer` が None で、OCR も使わずにスクリーンショットだけ撮る
- `result_ocr.py` は標準ライブラリだけで import できるようにしておく（外部パッケージは関数の中で import し、そろっているかは `available()` が `importlib.util.find_spec` で確かめる）。トップレベルで import すると、パッケージが無いときに `result_ocr` ごと import に失敗し、「未インストール」ではなく「result_ocr.py が見つかりません」と表示されてしまう

### DJ CLASS（`DjClassFetcher` / `VArchiveClient`）

- 取得元は V-Archive Open API の「유저 DJ CLASS 조회 API V2」（https://github.com/djmax-in/openapi/wiki）。ニックネームなら `GET /api/v2/archive/{nickname}/djClass/{button}`、トークンなら `GET /api/v2/open-token/archive/djClass/{button}`（`Authorization` ヘッダー）。どちらも `Content-Type: application/json` が必須。Wiki の curl の例は v2 の無い旧パスなので、V2 が JSON を返さなければ旧パスも試し、通じた方を以降使う（`_path_index`）
- エラーも JSON（`success: false`・`errorCode`）。`101` ニックネームなし、`111` そのボタンの DJ CLASS なし（`no_data`。「NO DATA」と表示）。同時に呼ぶと 429 になりうるので必ず 1 件ずつ、429 のあとは 60 秒すべて止める
- 起動時に全ボタン、その後は `--djclass-interval`（既定 60 秒）ごと。今のボタン数（`last_mode`）を先に取る。NEW RECORD（`result.is_pb`）のリザルトから選曲画面に戻ったら、そのボタン数をすぐ取り直す。合図は `set_scene` がリザルトを消す直前に `is_pb` を見て増やす `pb_return_seq`（とそのボタン数 `pb_return_mode`）で、`DjClassFetcher` は `pb_return()` で見る。リザルトから選曲画面を通らずに次のプレイへ進んだとき（`phase` が `play` になってリザルトが消える）は合図を出さない。失敗しても前回値を消さず、`error` だけつける（`set_dj_class_error`）
- `last_mode` は `set_song` で更新する「最後に見た譜面のボタン数」。曲が消えても DJ CLASS の表示を続けるため、`song.mode` ではなくこれを使う
- 値が変わったら `changed_ms`・`prev_class`・`prev_power_conversion`・`prev_power_sum` をつける（初めて取れたときはつけない）。`djclass.html` はこれで CLASS UP! / +DJ POWER を 15 秒出す（同じ `changed_ms` では一度だけ）
- `tier` は `dj_class_tier()` が DJ CLASS の名前から決めるランクのキー（`high-class` など。`DJCLASS_TIERS`）。英字以外を除いた大文字で、ランク名で始まるかを長い名前から順に見る（`PRO DJ` と `PROFESSIONAL` を取り違えないため）。`djclass.html` は `data-tier` をつけ、`colors.css` の `--tier`（LORD は `--tier-gradient` の縦グラデーション）で文字色を決める。色はゲームの DJ CLASS EMBLEMS の一覧画像のランク名の色
- エンブレムは `SCRIPT_DIR/djclass_emblems/{tier}.png` をユーザーが置く（ゲームの画像なので同梱せず `.gitignore` 済み）。`/emblem/{tier}.png` で配る。キーは `DJCLASS_TIERS` にあるものだけ受け付ける（パスに使うため）。HTML は読み込めたときだけ左に 117×102 で出し、無ければ `no-emblem` でクラス名を横いっぱいにする
- 表示する DJ POWER は `power_conversion`（API の `djPowerConversion`。最大 10,000）で、小数第 4 位まで（`djclass.html` の `fmt` とログの `fmt_power`）。+DJ POWER の差分もこれ。`power_sum`・`max_power` は `state.json` に残しているが表示には使っていない（ゲージは削除した）
- ニックネームは日本語・韓国語のことがあり bat に書くと化けるので、`SCRIPT_DIR/varchive.json`（UTF-8、BOM 可で `utf-8-sig`）から読む。トークンを書くことがあるので `.gitignore` 済み。見本は `varchive.example.json`
- 外部通信なので `JacketStore` と同じく `urllib.request.build_opener()`（システムのプロキシに従う）。`OPENER` は使わない
- 動作確認用に `--varchive-api`（ヘルプには出さない）で取得元を差し替えられる

### ジャケット（`JacketStore`）

`jackets/{id}.jpg`（手動で置く差し替え）→ `jacket_cache/` → V-Archive からダウンロード の順に探す。取得に失敗した曲は、タイムアウトなど一時的な失敗なら `JACKET_RETRY_BASE`（3 秒）から倍にして最大 `JACKET_RETRY_MAX`（120 秒）、403/404/410（画像が無い）なら `JACKET_MISSING_RETRY`（600 秒）のあいだ取りにいかない。中身はマジックバイトで画像か確認する。

- HTML の `setJacket` も、読み込みに失敗したら曲が変わるまで 1〜5 秒間隔で読み直す（`loadJacket`。URL に `?retry=n` をつける）。3 つの HTML で同じ処理

- localhost 向けの `OPENER` はプロキシを無効にしている（Windows のシステムプロキシ対策）が、ジャケット取得はシステムのプロキシ設定に従う。この 2 つを混ぜない
- OBS の画像ソースは更新日時（秒単位）の変化で再読み込みするため、`jacket.jpg` の mtime を必ず 1 秒以上進める。画像が無い曲では `jacket.jpg` を削除する

### ファイル書き込み

`atomic_write` / `atomic_write_bytes` は一時ファイル + `os.replace` で書き、失敗したら最大 5 回やり直す（OBS がファイルを開いていると Windows で置換に失敗するため）。出力ファイルは必ずこの関数で書く。

例外は追記していく `play_records.csv` で、`PlayRecordWriter` が UTF-8（BOM 付き。Excel で文字化けしないため）で追記する。Excel で開いたままで書けないときは `play_records.pending.csv` に退避し、次に書けたときに元のファイルへ戻す。先頭行が `RECORD_COLUMNS` と違う既存のファイルは、日時つきの別名に移して新しく始める。

## フロントエンド（`overlay.html` / `panel.html` / `panel_vertical.html` / `djclass.html` / `djclass_vertical.html`）

- フレームワーク・ビルドは無く、JS はそれぞれのファイルで完結している。共有しているのは `colors.css`（`<link href="/colors.css">`）だけ。設定は URL パラメータで受け取る（一覧は各ファイル先頭のコメントと README）
- `djclass.html` は配信レイアウトの右下の DJ CLASS パネル（440×216・X1456/Y840）を置き換える固定サイズのパネルで、`state.dj_class.modes[state.dj_class.mode]` を出す（`mode=6B` で固定）。作りは `panel.html` と同じ（内側を不透明に塗り、外枠と影は背景画像側。`palette`/`accent` も同じ。pop ではこのパネルはライム）。値が無いときも隠さず「—」を出す（背景の仮テキストを覆うため）。左上のタグは見出しレイヤーと同じ位置で、CLASS UP! のときだけ `--hot` で揺れるので、OBS では見出しレイヤーより上に置く。`/state.json` のポーリングと `ink`/`paint` は他の HTML と同じものを持っている
- 3 つのファイルには同じ処理が重複している（`/state.json` のポーリング、`setJacket` の先読み、リザルトを出す条件 `opt.result && r && inResult && 譜面一致`、色分けの `paint`/`ink`）。1 つを変えたら残りも合わせる。`panel_vertical.html` の JS は `panel.html` と同じもの（違うのは曲名の大きさの定数 `TITLE_MAX`/`TITLE_MIN` だけ）で、CSS の大きさと、パネルの中の並び（`#upper` / `#lower`。BEST 欄は下の段の右端）だけが違う
- **色分け**: JS は要素に `data-mode` / `data-diff` / `data-dlc`（V-Archive の DLC コード `s.dlc`。表示名の `dlc_name` ではない）をつけるだけ。`colors.css` が属性セレクタでカスタムプロパティ `--c` を決め、各 HTML が `background: var(--c)` で塗る。`ink()` は塗ったあとの `backgroundColor` から、黒か白の文字色を選ぶ。色を JS に書かないこと。DLC は `[data-dlc="VE5"]` の完全一致で 1 パック 1 行。先頭の `[data-dlc]`（灰色）が既定で、同じ詳細度なので後に書いた個別の行が勝つ。DJMAX のパックの色は、選曲画面のカテゴリ帯の実測値（Overmax の `docs/plans/2026-07-21-category-band-analysis-and-detection-spec.md`）。コラボと TRIBUTE・64514 はゲームでは共通色なので、パックごとに選んだ色にしている。新しいパックが出たら、`DLC_FULL_NAMES`（表示名）と `colors.css`（色）の両方に追加する
- panel の BEST / RATE 欄（`#best`）は、縁取りと影をボタン数・難易度のバッジと同じ（黒の縁取り・白い影・高さ 30px）にしている。表示中の値が 100.00% なら `data-best="pp"`、MAX COMBO なら `"mc"` をつけ、見出しの地を `--c`（`--best-pp` / `--best-mc`）で塗る。PERFECT PLAY が優先。どちらのときも `.crown` クラスで見出しの左に王冠（インライン SVG、`fill: currentColor` なので `ink()` の文字色になる）を出す。王冠は `colors=0` でも出る。resultNoData（「—」）や未プレイではどちらもつけない。overlay には同じ欄が無い
- `colors=0` の意味は 2 つの HTML で違う。panel は属性をつけず、変更前の見た目（アクセント色 1 色＋枠線）に戻る。overlay はボタン数と DLC だけを灰色に戻し、難易度は変更前と同じく色分けする
- `panel.html` は配信レイアウト背景の 692×216・位置 X24/Y840 に合わせた固定サイズ。Google Fonts を読み込み、`document.fonts.ready` のあとで `fitTitle`/`fitChart` をやり直す。`fitChart` は下の段がはみ出すと `.tight` で詰める
- `panel_vertical.html` は配信レイアウトの縦画面（1080×1920）の楽曲情報パネル（720×300・X20/Y20。上の段の左で、右隣が DJ CLASS）用で、ソースは 720×320・X20/Y0。縦画面の見出しタグは枠の上辺にまたがる（キャンバスの Y6）ので、ソースを 20px 上に広げ、上 17px をキャンバスの地（`--canvas` #161618）、次の 3px を枠の上辺の線で塗って、見出しレイヤーの静的な NOW PLAYING を覆う（OBS では見出しレイヤーより上に置く）。タグの位置・大きさは縦・見出しレイヤーと同じ（`top: 6px; left: 16px`、20px）。中は上の段（`#upper`: ジャケット 168×168 と曲情報・ボタン数・難易度・レベル）と下の段（`#lower`: 右寄せの BEST 欄。幅は中身に合わせる。背景画像の BEST / DJ POWER の 2 欄はパネルの地で覆う）。レイアウト側の寸法が変わったらここも合わせる
- `djclass_vertical.html` は縦画面の DJ CLASS パネル（300×300・X760/Y20）用で、ソースは 300×320・X760/Y0。上 20px の作りとタグの位置は `panel_vertical.html` と同じ。JS は `djclass.html` と同じもの（違うのは DJ CLASS を 2 行まで折り返して縮める `fitClass` と `CLASS_MAX`/`CLASS_MIN` だけ）で、片方を変えたらもう片方も合わせる
- 難易度コードは `NM`/`HD`/`MX`/`SC`、ボタン数は `4B`/`5B`/`6B`/`8B`。overlay のカード左の帯は、難易度バッジの `--c` を `--accent` に写したもの
- 見た目の確認には headless Chrome（`chrome.exe --headless=new --screenshot=... --window-size=692,216 --virtual-time-budget=6000 <URL>`）が使える。この環境の Edge は headless で起動直後に終了し、画像を保存しない

## 新しい項目を追加するとき

楽曲の項目は `build_song` → `/state.json` → 各 HTML の `render()` の順に流れる。テキストファイルを増やすときは `text_outputs()` の dict に追加するだけでよい。項目・URL パラメータ・コマンドラインオプションを増やしたら README の表も更新する。

プレイ記録の列を増やすときは `RECORD_COLUMNS` と `PlayRecorder.build_row` に追加し、README の「記録される列」の表も更新する（列の構成が変わると、ユーザーの既存の CSV は別名に移される）。

## その他

- `.gitattributes`: `*.bat` は CRLF、それ以外（py/html/md）は LF
- `obs_text/`・`jacket_cache/`・`bridge_events.log*`・`play_records*.csv`・`ocr_failed/`・`screenshots/` は実行時に、`build/`・`dist/` はビルドで作られるもので、`.gitignore` 済み。ユーザーの設定 `varchive.json` と、ユーザーが置くエンブレム画像 `djclass_emblems/` も `.gitignore` 済み
