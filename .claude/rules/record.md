---
paths:
  - "bridge/record/**"
  - "bridge/ocr/**"
  - "bridge/state/**"
---

# プレイ記録（`bridge/record/` / `bridge/ocr/`）

- 1 プレイ分の流れは `recorder.py` の `PlayRecorder`（先頭のコメントに順番がある。順番には理由があるので入れ替えない）。リザルト画面を撮って値が確定するまで読むところは `scan.py` の `OcrScan`（OCR を使わないときは `OvermaxScan`）で、待ち時間の定数もここにある。CSV の 1 行を作るのは `row.py` の `build_row`
- `result_seq` は `set_scene` で、`display_scene` が Result 以外（Unknown を除く）から Result に変わったときだけ 1 増える。起動直後にすでにリザルト画面だった場合（プレイを見ていない）は数えず、リザルト中に認識が一瞬 Unknown になっても二重に数えない
- `PlayRecorder` は `record_snapshot()`（`seq`・楽曲・結果・`baseline` をロック内でまとめて取る）で状態を読む。リザルトから選曲画面に戻ると `result` と `baseline` が消えるので、記録にはリザルト画面にいる間に取ったスナップショットを使う（`prev_best_rate` は `baseline` から）
- カウントアップ演出の途中の値を拾わないよう、`INTERVAL`（0.25 秒）ごとに撮り、値が確定するまで続ける。1 回も読めないときは `MAX_WAIT`（60 秒）まで、検証に 1 回通ったあとは `CONFIRM_WAIT`（8 秒）まで。以前は 12 秒で諦めていて、報酬の画面（GOT REWARDS）を閉じる前に打ち切り、判定数などが欠けていた（実際の失敗 2 件はどちらもこれ）。確定は、`reconcile` に通った読み取りのあとで、`CHECK_WAIT`（1 秒）以上あとに撮った画面で、記録する値の範囲（`read_result` の `value_boxes`）の画素が変わっていない（`regions_unchanged`）か、読み取りが 2 回続けて同じ（`stable_key`）とき。突き合わせにだけ使うリングの周りの 3 つは、上を星が動いて読み直しが続くので、`value_boxes` には入れない（その数字から値を補ったとき（`inferred`）は `read_boxes` 全体で見る）。RATE 80% 以上なのに DJ POWER か DJ CLASS ポイントが読めていないとき（実際の記録では 80% 以上の 100 件すべてで表示されていた。80% 未満では DJ POWER は出ない）と `warn:` のときは、演出の途中かもしれないので `LATE_WAIT`（6 秒）までは確定しない。BEST COMBO だけ読めていないとき（`;no_best_combo`）は確定せずに `CONFIRM_WAIT` まで読み直し、だめなら BEST COMBO を空欄にして記録する（判定数などまで捨てない）。1 回しか通らなければ `ocr_status` に `;single_read`、読めなければ `failed:…` をつけ、最後に読んだ画面を `ocr_failed/` に残す（最新 30 枚）
- **OCR の CPU 使用量（壊しやすいところ）**: OCR は 1 回に CPU を 1〜2 秒使う（`OCR_WORKERS` で同時に読むので、かかる時間は 0.7 秒ほど）。以前は onnxruntime が全コアを使い（RapidOCR の既定）、演出中も同じ画面も読み直していたため、リザルト画面で CPU 使用率が 100% に張り付いていた。そこで `OCR_THREADS`（1）でスレッドを絞り、読み取りの回数も減らしている: 判定欄が出て（`judge_panel_visible`。色で見分けるので OCR は使わない）、前に撮った画面と `STILL_BOXES` の画素が同じになる（数字が止まる）までは読まない（最初に撮ってから `STILL_WAIT` 秒を過ぎたら待たずに読む。`FIRST_DELAY` を変えても効くよう、リザルト画面に入った時刻ではなく最初に撮った時刻から数える）、判定欄が見えないまま読むのは `BLIND_INTERVAL` 秒おきにし、リザルト画面に入って `BLIND_WAIT` 秒を過ぎたら判定欄が見えているときだけ読む（報酬の画面を何度も読まない）、読み直すときは画素が変わった範囲だけを読む（`read_result` の `prev`）、読み取りに失敗した画面は読んだ範囲と `RING_AREA` の画素が変わるまで読み直さない。数字が止まるまでの時間・読み取り回数・合計の時間は `プレイ記録:` のログに出る（CSV には入れない）
- 確定したあと、Overmax の結果（`is_pb` など）がまだなら最大 3 秒待ってから保存する。RATE 80% 未満の結果は届かないので待たない
- 読み取りの詳細（`ROI` の基準、リングの周りの数字の読み方、`reconcile` の突き合わせ）は `.claude/rules/result-ocr.md` にある（`bridge/ocr/` を扱うときに読み込まれる）
- **NEW RECORD のスクリーンショット**: `PlayRecorder.run` は `wait_result_seq`（`set_scene` が `result_seq` を増やすと `_result_cond` で起きる）で待ち、起きたらすぐ `ResultShooter` のスレッドを起こす。OCR は数字が止まるのを待って読むので数秒かかり、読み終わってから撮るとすぐに抜けたときに撮れなかったため、撮影は OCR と切り離して検知直後から 0.2 秒ごとに撮り続ける。`build_row` の `is_new_record`（CSV と同じ判定）が立ったときだけ、CSV を書いたあとに `finish()` で画面を受け取り、`save_shot` で PNG にして保存する。
  - どの画面を使うかは `_score_shot` の点数で決める（同じ点数なら新しい方）: 判定欄（JUDGEMENT DETAILS）の 12 行が出そろった画面（`judge_panel_level_bgra`。暗転していないほど高い）→ NEW RECORD の帯だけ写っている画面（`band_is_new_record_bgra`）→ それ以外。判定欄は帯より 2〜3 秒遅れて出るので、帯だけで選ぶと判定欄の無い画面が残る。右側のパネル（PLAY POINT など）は判定欄と同時に出る
  - Overmax の `scene` は、リザルト画面が出たままでも `Unknown` に途切れる（約 2 秒ごとの判定に 1 回失敗しただけで途切れる。実ログでは入って 3 秒前後で途切れることが多く、そのまま選曲画面まで戻らないこともあった）。生の `scene` が Result の間だけ撮っていたときは、判定欄が出る前の画面しか残らないことがあった（93 枚中 8 枚）。そのため `Unknown` の間も、ゲームが前面なら撮る（`game_is_foreground`。前面でないと他のウィンドウが写り込む）。ただし帯も判定欄も写っていない画面は、暗転などを残さないよう、生の `scene` が Result のときだけ使う（`display_scene` は途切れてもリザルトのままなので使えない）
  - `finish()` は、判定欄まで出そろった画面が `FULL_SHOTS` 枚撮れるまで待つ（報酬の画面 GOT REWARDS が重なっていると、閉じるまで判定欄が見えない）。リザルト画面を抜けるか `MAX_WAIT` 秒で打ち切り、それまでで一番良い画面を使う。待っている間は `PlayRecorder` が止まるので、CSV の保存とスコアの保留の解除より後に呼ぶ
  - 撮影は `ocr/capture.py` の `grab_game`（ctypes の GDI。mss と同じ BitBlt）、PNG 化は `encode_png`（zlib）で、OCR のパッケージが無くても `--no-ocr` でも動く。`--no-record` のときは `writer` が None で、OCR も使わずに、スクリーンショットとプレイ履歴だけを扱う
- **セッションの累計**: `_record_play` が OCR の結果（CSV に書くものと同じ `rec["judge"]`。読めなければ None）を `add_session_play` に渡し、`BridgeState` が起動してからの判定数を足していく。`snapshot()` の `session` と `obs_text/session_*.txt` に出る（表示用のパネルは `session.html`）。累計は CSV の行の合計と常に一致するようにする（1 プレイに 1 回だけ、曲が分からないときに CSV に書かずに戻る分岐より前で呼ぶ。曲が分からないプレイだけは CSV に無い）。RATE は曲ごとの平均ではなく判定数の加重平均（`JUDGE_WEIGHTS`）で、`floor_percent` で切り捨てる（実際の記録 105 件で、ゲームの RATE と一致することを確認）。OCR の準備ができていないと `enabled` は false
- **プレイ履歴**（`record/history.py`。panel の選曲中とリザルト画面の一覧）: `_record_play` が `build_row` の行を `history_entry` で変換して `add_history` に渡す（CSV に書く行と同じ値。`--no-record` でも渡すので、`PlayRecorder` は常に動かす）。過去の分は、起動時に `read_history` が `play_records.csv` と `.pending.csv` から読む（書き換えない。日時つきの別名に移した古い CSV は読まない）
  - 履歴には今回の RATE が出るので、`add_history` は `end_result_hold` より後に呼ぶ（先に呼ぶと、保留しているスコアが履歴から見えてしまう）
  - `snapshot()` の `history` は、`session`（起動してからの分。古い順）と `chart`（表示中の譜面の分。新しい順）で、それぞれ最新の `HISTORY_SESSION_MAX`・`HISTORY_CHART_MAX` 件。今のリザルト画面のプレイには `current` をつける
- `bridge/ocr/` は標準ライブラリだけで import できるようにしておく（外部パッケージは関数の中で import し、そろっているかは `available()` が `importlib.util.find_spec` で確かめる）。`app.py` などがトップレベルで `bridge/ocr/` を import しているので、外部パッケージをトップレベルで import すると、パッケージが無い環境でブリッジ自体が起動しなくなる
