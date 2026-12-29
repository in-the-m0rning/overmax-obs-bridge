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
- ビルド・lint・自動テストは無い。Python の変更は pyright の型チェックを必ず通す（「型チェック」を参照）。コメント・ログ・UI 文言はすべて日本語

## コマンド

```sh
py -3 overmax_obs_bridge.py                 # 起動（start_bridge.bat も同じ。py が無ければ python）
py -3 overmax_obs_bridge.py --overmax-port 30110 --no-jacket-download --no-text
py -3 overmax_obs_bridge.py --ocr-test a.jpg # リザルト画面のスクショを OCR して、読めた値と検証結果を表示（要 requirements-ocr.txt）
py -3 -m compileall -q overmax_obs_bridge.py bridge  # 構文チェック（テストの代わり）
npx --yes pyright                           # 型チェック（要 Node.js）。0 errors, 0 warnings にする
build_exe.bat                               # dist\overmax_obs_bridge.exe をビルド（PyInstaller と OCR のパッケージを build\venv に入れて使う）
curl http://127.0.0.1:30250/state.json      # 現在の状態を確認
```

- `web/` の HTML・CSS はリクエストのたびに読み直すので、編集は OBS ソースの「更新」で反映される（再起動は不要）。Python 側の変更はブリッジの再起動が必要
- **exe 版**（`build_exe.bat`、PyInstaller の onefile）: `SCRIPT_DIR` は exe のあるフォルダ（`sys.frozen` のとき `sys.executable` 基準）で、出力ファイル・`jackets/`・`cache/` の探索はここ（スクリプトのときは `overmax_obs_bridge.py` のあるフォルダ。`bridge/paths.py` の 1 つ上なので、`paths.py` を別の階層に移すとずれる）。`web/` と `song_titles.json` は exe に同梱（`BUNDLE_DIR` = `sys._MEIPASS`）し、`resource_file("web/panel.html")` のように呼ぶと、exe の横にある同名ファイル（`web/` は付けない）を優先する。配信するファイルは `web/` に置いて `resource_file()` を通す（`web/` はフォルダごと同梱されるので `build_exe.bat` の変更は不要。`web/` の外に置くファイルは `--add-data` に追加する）。バッチは cmd の文字コードで化けないよう ASCII だけで書く。`build_exe.bat` は `build\venv` に `requirements-ocr.txt` も入れ、`--collect-all rapidocr_onnxruntime`（パッケージ内の OCR モデルと設定ファイル）をつけて OCR ごと exe に入れる（約 100 MB）。rapidocr-onnxruntime は Python 3.8〜3.12 なので、バッチは `py -3.12`〜`-3.8` を優先して venv を作る。入れられなかったら警告を出して OCR なしでビルドし、その exe は起動時と `--ocr-test` で「この exe には OCR が入っていません」と案内する（`FROZEN` のときの分岐）。OCR 入りの exe の確認は、`--ocr-test` の出力が Python 版と一致するかで見る
- 動作確認には Overmax 本体（または IPC サーバー）が必要。届いたイベントは `bridge_events.log`（JSONL、1MB で `.1` にローテート）に記録されるので、イベントの形を確認するときや不具合を調べるときはまずこれを見る

## 型チェック（pyright / Pylance）

- Python のファイルを変更したら、作業を終える前とコミットの前に `npx --yes pyright` を実行し、`0 errors, 0 warnings` にする。基準は `pyrightconfig.json`（`basic`、直下の `*.py` と `bridge/`）で、VSCode の Pylance も同じファイルを読む
- OCR のパッケージの有無で出るエラーが変わる（Pillow の型情報があるときだけ出るものがある）。`build\venv` があれば `npx --yes pyright --pythonpath build/venv/Scripts/python.exe` も実行し、両方で 0 件にする
- エラーは動作を変えずに直す。呼び出し側の分岐で None にならないと保証されている箇所では、使う前に `assert … is not None` を書く。None になりうる箇所は assert ではなく分岐で扱う
- `# pyright: ignore[ルール名]` は、任意のパッケージの import やパッケージの型情報の不足など、コードでは直せないものだけに使い、ルール名と理由を書く。`pyrightconfig.json` の基準を緩めたり、対象からファイルを外したりしてエラーを消さない

## フォルダ構成

```text
overmax_obs_bridge.py   起動用のスクリプト（bridge.app.main を呼ぶだけ。exe もこれをビルドする）
bridge/                 本体
  app.py                main()。各スレッドと HTTP サーバーの開始、phase_loop
  cli.py                コマンドラインオプション
  config.py             bridge.ini・varchive.json の読み込み
  paths.py              SCRIPT_DIR・BUNDLE_DIR・resource_file
  state.py              BridgeState（共有状態。画面・リザルト判定・スコアの保留・セッションの累計）
  judge.py / djclass.py 判定の一覧と RATE の計算 / DJ CLASS のボタン数とランク
  util.py               log、atomic_write、数値の書式
  overmax/              endpoint（接続先の解決）、launcher（Overmax の起動）、client（SSE・RPC）、dlc（DLC の表示名）、titles（曲名の置き換え）
  varchive/             client（Open API）、fetcher（DjClassFetcher）
  output/               server（HTTP）、text（obs_text/）、jacket（ジャケット）
  record/               recorder（PlayRecorder）、writer（CSV）、shooter（NEW RECORD のスクリーンショット）
  ocr/                  capture（画面キャプチャ・PNG 化）、layout（読み取り位置と画素の判定）、reader（OCR と検証）、ocr_test（--ocr-test）
web/                    配信する HTML・CSS
song_titles.json        曲名の対応表（ユーザーが編集するので直下に置く）
```

- import の向きは `paths`・`util`・`judge`・`djclass` → `config`・`state` → `overmax/`・`varchive/`・`output/`・`ocr/` → `record/` → `cli`・`app`。`state.py` から各サブパッケージを import しない（循環する）
- パッケージの中は相対 import で書く。起動ファイルの名前（`overmax_obs_bridge.py`）と、ユーザーが編集・配置するファイル（`bridge.ini`・`varchive.json`・`song_titles.json` など）の場所は、ショートカットや手順書が参照しているので変えない

## アーキテクチャ（`bridge/`）

- **変更検知は `version` カウンタ**: 状態が変わると `_touch()` で増える。HTML 側は `/state.json` を約 400ms ごとにポーリングし（`poll` パラメータで変更可、最小 150）、`version` が変わったときだけ描画する
- **接続先の解決**: `endpoint_candidates()` が `overmax_dirs()`（`args.overmax_dir`、`OVERMAX_DATA_DIR`、`%LOCALAPPDATA%\Overmax`、スクリプトのフォルダ、カレント）の `cache/ipc_endpoint.json` を候補にし、更新日時が一番新しいものを使う。ポータブル版の Overmax（overmax.exe の横に cache/ がある）は `bridge.ini` の `overmax_dir` か `--overmax-dir` を指定しないと見つからない（接続は既定ポート 30110 で成功してしまうので気づきにくい）
- **設定ファイル `bridge.ini`**: `SCRIPT_DIR` に置く INI（`[bridge]` の `overmax_dir`）。`main()` は `--overmax-dir` が無いときだけ `load_bridge_config` で読み、`clean_overmax_dir` でフォルダのパスにそろえて `args.overmax_dir` に入れる（以降の処理は `args.overmax_dir` だけを見る）。ファイルが無ければひな形（`BRIDGE_CONFIG_TEMPLATE`）を作る。Windows のパスの `\` をそのまま書けるよう JSON にはせず、`%` を展開しないよう `interpolation=None` にしている。読み込みは起動時の 1 回だけ。PC ごとのパスを書くので `.gitignore` 済み
- **Overmax の起動**: `main()` はポートを開けたあと、他のスレッドを動かす前に `start_overmax_if_needed()` を呼ぶ。`overmax.exe` のプロセスが無ければ（System32 の `tasklist` で確認。IPC に接続できるかでは判断しない。Overmax 側で連携をオフにしていると二重に起動してしまうため）、`overmax_dirs()` の順に探した `overmax.exe` を `DETACHED_PROCESS` で起動する（ブリッジを閉じても残る）。exe 版はブートローダーが `SetDllDirectoryW(_MEIPASS)` と `_PYI_*` の環境変数を設定していて、どちらも子プロセスに引き継がれる（実験で確認）ので、`launch_overmax` は起動する間だけ DLL の検索先を外し、`_PYI_*` を除いた環境変数で起動する。DLL の検索先はプロセス全体の設定なので、他のスレッドが動き出す前に呼ぶこと。起動したら `OVERMAX_START_WAIT` 秒は `run_forever` が「接続できません」の警告を出さない。`--no-overmax-launch` で無効。動作確認は `overmax.exe` という名前のダミー（作業用フォルダで `csc.exe` でビルド）で行い、ブリッジは Git Bash の `timeout` ではなく PowerShell の `Stop-Process` で止める（`timeout` は起動した Overmax ごと止めてしまう）
- **DLC の表示名**: `build_song` の `dlc_name` は `DLC_FULL_NAMES`（コード → 省略しない正式名の対応表）→ `cache/dlcs.json`（`endpoint_candidates()` と同じ候補から読む）→ コードの順で決める。V-Archive の名前は一部が省略形（`EMOTIONAL S.` など）なので、対応表が優先。新しいパックが出たら、対応表（`bridge/overmax/dlc.py`）と `colors.css`（色）の両方に追加する
- **曲名の置き換え**: Overmax の曲データは V-Archive の songs.json そのもので、曲名は韓国語の表記しか無い（Overmax の言語設定は UI だけ）。`build_song` は `SongTitles.apply` で `song_titles.json`（`resource_file()` 経由。exe に同梱、横に置けば優先）の対応表を引き、`title` を置き換える（元の表記は `title_original`）。キーは曲名（NFC・空白をそろえて比較）か song_id の文字列、値は文字列か `{title, composer}`。更新日時を 2 秒ごとに見て読み直す。対応の無いハングルの曲名は song_id ごとに 1 回ログに出す
- **楽曲情報**: SSE の context（`song_id`/`mode`/`diff`/`rate` など）に RPC `get_song_info` の結果（曲名・作曲者・dlc・`patterns[]` の level と `floor_name`）を `build_song` で合わせる（情報から決まる項目は `_info_fields`）。RPC 結果は song_id ごとにキャッシュ。Overmax は RPC エラーを HTTP 500 + JSON で返す
  - SSE のスレッドでは RPC を呼ばない（Overmax の応答待ちで画面の切り替わりの処理まで止まり、失敗した曲はパック・作曲者・レベルが次のイベントまで空のままだった）。キャッシュに無ければ空の項目で表示し、`info_loop` が取れた時点で `BridgeState.update_song` で埋める（譜面 `(song_id, mode, diff)` が変わっていれば何もしない）
  - 曲の組み立てから `set_song` までと、`info_loop` のキャッシュ登録から反映までは `_song_lock` で順番に行う（組み立てた直後に反映され、そのあと空の曲で上書きされるのを防ぐ）。ロックの順は `_song_lock` → `BridgeState._lock`
- **二重起動の防止**: HTTP サーバーは `BridgeServer`（`bridge/output/server.py`）を使う。`ThreadingHTTPServer` のままだと `SO_REUSEADDR` が有効で、Windows では使用中のポートも開けてしまい、2 つのブリッジが動いてプレイ記録が二重に書かれる。2 つ目は `main()` でポートを開けずに終了コード 1 で終わる（Overmax の起動や各スレッドの開始より前）
- **譜面の同一性**は `(song_id, mode, diff)`（`chart_key`）。別の譜面に移るとリザルトを消す
- **ログ**は `log()`（print）。出力をファイルやパイプにリダイレクトすると cp932 になり、⚙ などで `UnicodeEncodeError` が出てログを出したスレッドごと止まる（Overmax に再接続しなくなった）ので、`main()` の最初の `make_output_safe()` で表せない文字を `?` にしている。exe は環境変数 `PYTHONUTF8` を無視するので、exe で確かめるときも cp932 になる

### 画面とリザルト判定（壊しやすいところ）

- `scene` は Overmax の生の値、`display_scene` は最後に認識できた Unknown 以外の画面。リザルト中かどうかは常に `display_scene.startswith("Result")` で判断する（認識が一瞬 Unknown になっても表示を保つため）。Python と HTML の両方で同じ条件を使っている
- `phase`（`select`/`play`/`result`/`unknown`）は見出し用の大まかな状態（`_compute_phase`）。panel は `select` と `unknown`（起動してからまだ画面を認識していない）のとき見出しを CHOOSING にする。`play` にするのは `Gameplay`/`Paused` を認識したときで、Unknown のあいだは最後に認識できた画面の `phase` を保つ。Overmax はゲームのウィンドウが非アクティブになると Unknown を送ってキャプチャを止める（v0.4.3 のソースと実ログで確認）ので、Unknown が長く続いてもプレイ中とは限らない。以前は選曲画面から Unknown が 60 秒続いたら `play` にしていたが、選曲画面のまま OBS などを操作すると NOW PLAYING になってしまい、実ログ（2026-11-30〜12-23）ではプレイ 65 回すべてで `Gameplay` を認識できていたため、既定で無効にした（`--select-grace 秒` で有効にできる）
- `phase` が `play` になった時点で前回のリザルトを消し、そのときの自己ベストを `baseline` として保存する。リザルトから選曲画面に戻ったときもリザルトと `baseline` を消す（プレイ画面を認識できなかった同じ譜面の再プレイに、前回の NEW RECORD を持ち越さないため）
- リザルト画面で届く `rate` は**今回の結果**で、自己ベストではない。`_keep_previous_best` で BEST 欄を前の値のまま保つ。選曲画面で読んだ値には `best_known=True` をつける（0% は未プレイと分かっている）
- `play_verified` は選曲画面でも届くので、リザルト画面のものだけを結果として扱う。`song_detected`/`context_updated` の rate もリザルト画面では結果として記録する（`play_verified` が来なくても RESULT を出すため）
- NEW RECORD は次のどれかで成立する（`record_result`）: Overmax の `is_pb`、`baseline` より高い rate、同じリザルト画面で一度成立済み。更新したら `song.best_rate` も書き換える。判定理由はコンソールに出る
- Overmax は RATE 80% 未満（`MIN_VALID_RATE`）のリザルトを無効として扱い、リザルト画面で曲や rate を送らない（画面の切り替わりだけ届く）。そのため HTML 側は、譜面一致の結果が無くてもリザルト画面にいる間は RESULT を出す（`resultNoData`。panel は RATE 欄を「—」、overlay は「RESULT —」）。NEW RECORD の判定はできない

### プレイ記録（`bridge/record/` / `bridge/ocr/`）

- `result_seq` は `set_scene` で、`display_scene` が Result 以外（Unknown を除く）から Result に変わったときだけ 1 増える。起動直後にすでにリザルト画面だった場合（プレイを見ていない）は数えず、リザルト中に認識が一瞬 Unknown になっても二重に数えない
- `PlayRecorder` は `record_snapshot()`（`seq`・楽曲・結果・`baseline` をロック内でまとめて取る）で状態を読む。リザルトから選曲画面に戻ると `result` と `baseline` が消えるので、記録にはリザルト画面にいる間に取ったスナップショットを使う（`prev_best_rate` は `baseline` から）
- カウントアップ演出の途中の値を拾わないよう、0.5 秒ごとに撮り、値が確定するまで続ける（最大 12 秒）。確定は、`reconcile` に通った読み取りのあとで、読んだ範囲（`read_result` の `read_boxes`）の画素が変わっていない（`regions_unchanged`）か、読み取りが 2 回続けて同じ（`stable_key`）とき。1 回しか通らなければ `ocr_status` に `;single_read`、読めなければ `failed:…` をつけ、そのときの画面を `ocr_failed/` に残す（最新 30 枚）
- **OCR の CPU 使用量（壊しやすいところ）**: OCR は 1 回に CPU を 1〜2 秒使う。以前は onnxruntime が全コアを使い（RapidOCR の既定）、演出中も同じ画面も読み直していたため、リザルト画面で CPU 使用率が 100% に張り付いていた。そこで `OCR_THREADS`（1）でスレッドを絞り、読み取りの回数も減らしている: 前に撮った画面と `STILL_BOXES` の画素が同じになる（数字が止まる）までは読まない（`STILL_WAIT` 秒を過ぎたら止まらなくても読む）、読み取りに失敗した画面は読んだ範囲と `RING_AREA` の画素が変わるまで読み直さない。読み取り回数と時間は `プレイ記録:` のログに出る（CSV には入れない）
- 読み取りの詳細（`ROI` の基準、リングの周りの数字の読み方、`reconcile` の突き合わせ）は `.claude/rules/result-ocr.md` にある（`bridge/ocr/` を扱うときに読み込まれる）
- **NEW RECORD のスクリーンショット**: `PlayRecorder.run` は `wait_result_seq`（`set_scene` が `result_seq` を増やすと `_result_cond` で起きる）で待ち、起きたらすぐ `ResultShooter` のスレッドを起こす。OCR は 1 回に数秒かかり、読み終わってから撮るとすぐに抜けたときに撮れなかったため、撮影は OCR と切り離して検知直後から 0.2 秒ごとに撮り続ける。`build_row` の `is_new_record`（CSV と同じ判定）が立ったときだけ、CSV を書いたあとに `finish()` で画面を受け取り、`_save_shot` で PNG にして保存する。
  - どの画面を使うかは `_score_shot` の点数で決める（同じ点数なら新しい方）: 判定欄（JUDGEMENT DETAILS）の 12 行が出そろった画面（`judge_panel_level_bgra`。暗転していないほど高い）→ NEW RECORD の帯だけ写っている画面（`band_is_new_record_bgra`）→ それ以外。判定欄は帯より 2〜3 秒遅れて出るので、帯だけで選ぶと判定欄の無い画面が残る。右側のパネル（PLAY POINT など）は判定欄と同時に出る
  - Overmax の `scene` は、リザルト画面が出たままでも `Unknown` に途切れる（約 2 秒ごとの判定に 1 回失敗しただけで途切れる。実ログでは入って 3 秒前後で途切れることが多く、そのまま選曲画面まで戻らないこともあった）。生の `scene` が Result の間だけ撮っていたときは、判定欄が出る前の画面しか残らないことがあった（93 枚中 8 枚）。そのため `Unknown` の間も、ゲームが前面なら撮る（`game_is_foreground`。前面でないと他のウィンドウが写り込む）。ただし帯も判定欄も写っていない画面は、暗転などを残さないよう、生の `scene` が Result のときだけ使う（`display_scene` は途切れてもリザルトのままなので使えない）
  - `finish()` は、判定欄まで出そろった画面が `FULL_SHOTS` 枚撮れるまで待つ（報酬の画面 GOT REWARDS が重なっていると、閉じるまで判定欄が見えない）。リザルト画面を抜けるか `MAX_WAIT` 秒で打ち切り、それまでで一番良い画面を使う。待っている間は `PlayRecorder` が止まるので、CSV の保存とスコアの保留の解除より後に呼ぶ
  - 撮影は `ocr/capture.py` の `grab_game`（ctypes の GDI。mss と同じ BitBlt）、PNG 化は `encode_png`（zlib）で、OCR のパッケージが無くても `--no-ocr` でも動く。`--no-record` のときは `writer` が None で、OCR も使わずにスクリーンショットだけ撮る
- **セッションの累計**: `_record_play` が OCR の結果（CSV に書くものと同じ `rec["judge"]`。読めなければ None）を `add_session_play` に渡し、`BridgeState` が起動してからの判定数を足していく。`snapshot()` の `session` と `obs_text/session_*.txt` に出る（表示用のパネルは `session.html`）。累計は CSV の行の合計と常に一致するようにする（1 プレイに 1 回だけ、曲が分からないときに CSV に書かずに戻る分岐より前で呼ぶ。曲が分からないプレイだけは CSV に無い）。RATE は曲ごとの平均ではなく判定数の加重平均（`JUDGE_WEIGHTS`）で、`floor_percent` で切り捨てる（実際の記録 105 件で、ゲームの RATE と一致することを確認）。OCR の準備ができていないと `enabled` は false
- `bridge/ocr/` は標準ライブラリだけで import できるようにしておく（外部パッケージは関数の中で import し、そろっているかは `available()` が `importlib.util.find_spec` で確かめる）。`app.py` などがトップレベルで `bridge/ocr/` を import しているので、外部パッケージをトップレベルで import すると、パッケージが無い環境でブリッジ自体が起動しなくなる

### DJ CLASS（`bridge/varchive/` の `DjClassFetcher` / `VArchiveClient`）

- 取得元は V-Archive Open API の「유저 DJ CLASS 조회 API V2」（https://github.com/djmax-in/openapi/wiki）。ニックネームなら `GET /api/v2/archive/{nickname}/djClass/{button}`、トークンなら `GET /api/v2/open-token/archive/djClass/{button}`（`Authorization` ヘッダー）。どちらも `Content-Type: application/json` が必須。Wiki の curl の例は v2 の無い旧パスなので、V2 が JSON を返さなければ旧パスも試し、通じた方を以降使う（`_path_index`）
- エラーも JSON（`success: false`・`errorCode`）。`101` ニックネームなし、`111` そのボタンの DJ CLASS なし（`no_data`。「NO DATA」と表示）。同時に呼ぶと 429 になりうるので必ず 1 件ずつ、429 のあとは 60 秒すべて止める
- `DjClassFetcher` は DJ CLASS（`fetch_mode`）と譜面ごとの DJ POWER（`fetch_powers`）を 1 つのスレッドで順番に取る。429 のときだけ `_hold_until` で全体を止め、それ以外の失敗はその問い合わせだけを待たせる（片方の API が失敗し続けても、もう片方と他のボタン数は取れるようにするため）
- 起動時に全ボタン、その後は `--djclass-interval`（既定 60 秒）ごと。今のボタン数（`last_mode`）を先に取る。NEW RECORD（`result.is_pb`）のリザルトから選曲画面に戻ったら、そのボタン数をすぐ取り直す。合図は `set_scene` がリザルトを消す直前に `is_pb` を見て増やす `pb_return_seq`（とそのボタン数 `pb_return_mode`）で、`DjClassFetcher` は `pb_return()` で見る。リザルトから選曲画面を通らずに次のプレイへ進んだとき（`phase` が `play` になってリザルトが消える）は合図を出さない。失敗しても前回値を消さず、`error` だけつける（`set_dj_class_error`）
- `last_mode` は `set_song` で更新する「最後に見た譜面のボタン数」。曲が消えても DJ CLASS の表示を続けるため、`song.mode` ではなくこれを使う
- 値が変わったら `changed_ms`・`prev_class`・`prev_power_conversion`・`prev_power_sum` をつける（初めて取れたときはつけない）。`djclass.html` はこれで CLASS UP! / +DJ POWER を 15 秒出す（同じ `changed_ms` では一度だけ）
- `tier` は `dj_class_tier()` が DJ CLASS の名前から決めるランクのキー（`high-class` など。`DJCLASS_TIERS`）。英字以外を除いた大文字で、ランク名で始まるかを長い名前から順に見る（`PRO DJ` と `PROFESSIONAL` を取り違えないため）。`djclass.html` は `data-tier` をつけ、`colors.css` の `--tier`（LORD は `--tier-gradient` の縦グラデーション）で文字色を決める。色はゲームの DJ CLASS EMBLEMS の一覧画像のランク名の色
- エンブレムは `SCRIPT_DIR/djclass_emblems/{tier}.png` をユーザーが置く（ゲームの画像なので同梱せず `.gitignore` 済み）。`/emblem/{tier}.png` で配る。キーは `DJCLASS_TIERS` にあるものだけ受け付ける（パスに使うため）。HTML は読み込めたときだけ左に 117×102 で出し、無ければ `no-emblem` でクラス名を横いっぱいにする
- 表示する DJ POWER は `power_conversion`（API の `djPowerConversion`。最大 10,000）で、小数第 4 位まで（`djclass.html` の `fmt` とログの `fmt_power`）。+DJ POWER の差分もこれ。`power_sum`・`max_power` は `state.json` に残しているが表示には使っていない（ゲージは削除した）
- ニックネームは日本語・韓国語のことがあり bat に書くと化けるので、`SCRIPT_DIR/varchive.json`（UTF-8、BOM 可で `utf-8-sig`）から読む。トークンを書くことがあるので `.gitignore` 済み。見本は `varchive.example.json`
- 外部通信なので `JacketStore` と同じく `urllib.request.build_opener()`（システムのプロキシに従う）。`OPENER` は使わない
- 動作確認用に `--varchive-api`（ヘルプには出さない）で取得元を差し替えられる

### 譜面ごとの DJ POWER（`fetch_powers` / `BridgeState.dj_powers`）

- 取得元は「유저 기록 조회 API V2」（`GET /api/v2/archive/{nickname}/button/{button}`、トークンなら `/api/v2/open-token/archive/button/{button}`）。`records[]` の `title` は曲名ではなく song_id、`pattern` は難易度コード。`djpower` はゲームのリザルト画面の DJ POWER と同じ値で、`maxDjpower` はその譜面の最大値。プレイした譜面しか返らない
- 1 回目は全件、2 回目からは `since`（取れた `updatedAt` の最大値）で差分だけ取る。`since` は指定した時刻ちょうどの記録も返すので、`_seen` と比べて変わった記録だけを反映する
- `song` には持たせず、`snapshot()` で `dj_powers` から `song.dj_power`・`song.dj_power_max` を入れる（曲より後に取れても反映されるようにするため）。表示中の譜面の値が変わったときだけ `_touch()` する
- 最大値（`dj_power_max`）は SC かどうかとレベルだけで決まる（2026-12-24 に実際の記録で、全レベルについて確認。例外なし）。記録の無い譜面と、OCR の値を先に反映した初クリアの譜面では、取れた記録から集めた `dj_power_limits` で補う
- NEW RECORD のときは、`PlayRecorder` が OCR で読んだ DJ POWER を `set_dj_power_from_result` で先に反映する（V-Archive に登録されるまで、BEST だけが新しくなるのを防ぐ）。手元の値より低い値と最大値を超える値は、読み間違いとみなして使わない
- **NEW RECORD のスコアの保留（`_hold`）**: スコアは Overmax からすぐ届くが、DJ POWER は OCR を待つので 5〜6 秒遅れる。同時に切り替えるため、`record_result` が呼ぶ `_update_hold_locked` で保留し、DJ POWER が分かったときに同じ `_touch()` で両方を見せる
  - 保留中も `self.song`・`self.result` は新しい値で、`snapshot()` が `_shown_locked()` で前の値に置き換えるだけ（`record_snapshot`・`baseline`・`pb_return_seq` には新しい値が要るため）。表示に使う値は必ず `snapshot()` から取る。HTML では `result` が null のリザルト画面になるので、`resultNoData` と同じ「RESULT・—」になる
  - 保留するのは NEW RECORD のときと、まだ判定できないとき（`play_verified` の前など）。更新なしと分かったらすぐ出す。`PlayRecorder` の OCR の準備ができていて（`enable_result_hold`）、`dj_class_enabled` のときだけ働く
  - 終わるのは、OCR（`set_dj_power_from_result`）か V-Archive（`merge_dj_powers`）で DJ POWER が分かったとき、`PlayRecorder` が読み終えた・諦めたとき（`end_result_hold`。読めないままリザルト画面を抜けていれば、V-Archive からの取り直しを `RESULT_HOLD_LEFT` 秒待つ）、`RESULT_HOLD_MAX` 秒の時間切れ（`update_phase`）のどれか。`_record_play` に途中で戻る経路を足すときは、必ず `end_result_hold` を呼ぶ
  - 同じ結果はリザルト画面にいる間に何度も届くので、一度出したリザルトは `_hold_done_seq` に番号を入れて、もう保留しない（入れないと、出したスコアがまた隠れる）
- HTML は `st.dj_class.enabled` が false なら欄ごと出さない

### ジャケット（`bridge/output/jacket.py` の `JacketStore`）

`jackets/{id}.jpg`（手動で置く差し替え）→ `jacket_cache/` → V-Archive からダウンロード の順に探す。取得に失敗した曲は、タイムアウトなど一時的な失敗なら `JACKET_RETRY_BASE`（3 秒）から倍にして最大 `JACKET_RETRY_MAX`（120 秒）、403/404/410（画像が無い）なら `JACKET_MISSING_RETRY`（600 秒）のあいだ取りにいかない。中身はマジックバイトで画像か確認する。

- HTML の `setJacket` も、読み込みに失敗したら曲が変わるまで 1〜5 秒間隔で読み直す（`loadJacket`。URL に `?retry=n` をつける）。3 つの HTML で同じ処理

- localhost 向けの `OPENER`（`bridge/overmax/client.py`）はプロキシを無効にしている（Windows のシステムプロキシ対策）が、ジャケット取得はシステムのプロキシ設定に従う。この 2 つを混ぜない
- OBS の画像ソースは更新日時（秒単位）の変化で再読み込みするため、`jacket.jpg` の mtime を必ず 1 秒以上進める。画像が無い曲では `jacket.jpg` を削除する

### ファイル書き込み

`atomic_write` / `atomic_write_bytes` は一時ファイル + `os.replace` で書き、失敗したら最大 5 回やり直す（OBS がファイルを開いていると Windows で置換に失敗するため）。出力ファイルは必ずこの関数で書く。

例外は追記していく `play_records.csv` で、`PlayRecordWriter` が UTF-8（BOM 付き。Excel で文字化けしないため）で追記する。Excel で開いたままで書けないときは `play_records.pending.csv` に退避し、次に書けたときに元のファイルへ戻す。先頭行が `RECORD_COLUMNS` と違う既存のファイルは、日時つきの別名に移して新しく始める。

## フロントエンド（`web/`）

HTML・CSS の決まり（HTML 間で重複している処理、色分けの仕組み、各パネルの寸法と配置など）は `.claude/rules/frontend.md` にある（`web/` のファイルを扱うときに読み込まれる）。

## 新しい項目を追加するとき

楽曲の項目は `OvermaxClient.build_song` → `/state.json` → 各 HTML の `render()` の順に流れる。テキストファイルを増やすときは `bridge/output/text.py` の `text_outputs()` の dict に追加するだけでよい。項目・URL パラメータ・コマンドラインオプションを増やしたら README の表も更新する。配信する HTML・CSS を増やすときは、`web/` に置いて `bridge/output/server.py` の `do_GET` にパスを追加する。

プレイ記録の列を増やすときは `RECORD_COLUMNS`（`bridge/record/writer.py`）と `PlayRecorder.build_row` に追加し、README の「記録される列」の表も更新する（列の構成が変わると、ユーザーの既存の CSV は別名に移される）。
