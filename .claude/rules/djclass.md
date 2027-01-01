---
paths:
  - "bridge/varchive/**"
  - "bridge/djclass.py"
  - "bridge/state/**"
  - "bridge/record/recorder.py"
  - "web/djclass*"
---

# DJ CLASS（`bridge/varchive/` の `DjClassFetcher` / `VArchiveClient`）

- 取得元は V-Archive Open API の「유저 DJ CLASS 조회 API V2」（https://github.com/djmax-in/openapi/wiki）。ニックネームなら `GET /api/v2/archive/{nickname}/djClass/{button}`、トークンなら `GET /api/v2/open-token/archive/djClass/{button}`（`Authorization` ヘッダー）。どちらも `Content-Type: application/json` が必須。Wiki の curl の例は v2 の無い旧パスなので、V2 が JSON を返さなければ旧パスも試し、通じた方を以降使う（`_path_index`）
- エラーも JSON（`success: false`・`errorCode`）。`101` ニックネームなし、`111` そのボタンの DJ CLASS なし（`no_data`。「NO DATA」と表示）。同時に呼ぶと 429 になりうるので必ず 1 件ずつ、429 のあとは 60 秒すべて止める
- `DjClassFetcher` は DJ CLASS（`fetch_mode`）と譜面ごとの DJ POWER（`fetch_powers`）を 1 つのスレッドで順番に取る。429 のときだけ `_hold_until` で全体を止め、それ以外の失敗はその問い合わせだけを待たせる（片方の API が失敗し続けても、もう片方と他のボタン数は取れるようにするため）
- 起動時に全ボタン、その後は `--djclass-interval`（既定 600 秒）ごと。V-Archive は個人が運営しているサービスで、使う人が増えると 1 人あたりの回数がそのまま負荷になるので、既定を短くしない。今のボタン数（`last_mode`）を先に取る。NEW RECORD（`result.is_pb`）のリザルトから選曲画面に戻ったら、そのボタン数をすぐ取り直し、登録の遅れに備えて `PB_CHECK_FOR`（300 秒）のあいだは、そのボタン数だけ `PB_CHECK_SEC`（60 秒）ごとに取り直す。合図は `set_scene` がリザルトを消す直前に `is_pb` を見て増やす `pb_return_seq`（とそのボタン数 `pb_return_mode`）で、`DjClassFetcher` は `pb_return()` で見る。リザルトから選曲画面を通らずに次のプレイへ進んだとき（`phase` が `play` になってリザルトが消える）は合図を出さない。失敗しても前回値を消さず、`error` だけつける（`set_dj_class_error`）
- `last_mode` は `set_song` で更新する「最後に見た譜面のボタン数」。曲が消えても DJ CLASS の表示を続けるため、`song.mode` ではなくこれを使う
- 値が変わったら `changed_ms`・`prev_class`・`prev_power_conversion`・`prev_power_sum` をつける（初めて取れたときはつけない）。`djclass.html` はこれで CLASS UP! / +DJ POWER を 15 秒出す（同じ `changed_ms` では一度だけ）
- `tier` は `dj_class_tier()` が DJ CLASS の名前から決めるランクのキー（`high-class` など。`DJCLASS_TIERS`）。英字以外を除いた大文字で、ランク名で始まるかを長い名前から順に見る（`PRO DJ` と `PROFESSIONAL` を取り違えないため）。`djclass.html` は `data-tier` をつけ、`colors.css` の `--tier`（LORD は `--tier-gradient` の縦グラデーション）で文字色を決める。色はゲームの DJ CLASS EMBLEMS の一覧画像のランク名の色
- エンブレムは `SCRIPT_DIR/djclass_emblems/{tier}.png` をユーザーが置く（ゲームの画像なので同梱せず `.gitignore` 済み）。`/emblem/{tier}.png` で配る。キーは `DJCLASS_TIERS` にあるものだけ受け付ける（パスに使うため）。HTML は読み込めたときだけ左に 117×102 で出し、無ければ `no-emblem` でクラス名を横いっぱいにする
- 表示する DJ POWER は `power_conversion`（API の `djPowerConversion`。最大 10,000）で、小数第 4 位まで（`djclass.js` の `fmtPower` とログの `fmt_power`）。+DJ POWER の差分もこれ。`power_sum`・`max_power` は `state.json` に残しているが表示には使っていない（ゲージは削除した）
- ニックネームは日本語・韓国語のことがあり bat に書くと化けるので、`SCRIPT_DIR/varchive.json`（UTF-8、BOM 可で `utf-8-sig`）から読む。トークンを書くことがあるので `.gitignore` 済み。見本は `varchive.example.json`
- 外部通信なので `JacketStore` と同じく `urllib.request.build_opener()`（システムのプロキシに従う）。`OPENER` は使わない
- 動作確認用に `--varchive-api`（ヘルプには出さない）で取得元を差し替えられる

## 譜面ごとの DJ POWER（`fetch_powers` / `state/dj_tables.py` の `DjPowerTable`）

- 取得元は「유저 기록 조회 API V2」（`GET /api/v2/archive/{nickname}/button/{button}`、トークンなら `/api/v2/open-token/archive/button/{button}`）。`records[]` の `title` は曲名ではなく song_id、`pattern` は難易度コード。`djpower` はゲームのリザルト画面の DJ POWER と同じ値で、`maxDjpower` はその譜面の最大値。プレイした譜面しか返らない
- 1 回目は全件、2 回目からは `since`（取れた `updatedAt` の最大値）で差分だけ取る。`since` は指定した時刻ちょうどの記録も返すので、`_seen` と比べて変わった記録だけを反映する
- `song` には持たせず、`snapshot()` で `dj_powers` から `song.dj_power`・`song.dj_power_max` を入れる（曲より後に取れても反映されるようにするため）。表示中の譜面の値が変わったときだけ `_touch()` する
- 最大値（`dj_power_max`）は SC かどうかとレベルだけで決まる（2026-12-24 に実際の記録で、全レベルについて確認。例外なし）。記録の無い譜面と、OCR の値を先に反映した初クリアの譜面では、取れた記録から集めた `DjPowerTable` の `limits` で補う
- NEW RECORD のときは、`PlayRecorder` が OCR で読んだ DJ POWER を `set_dj_power_from_result` で先に反映する（V-Archive に登録されるまで、BEST だけが新しくなるのを防ぐ）。手元の値より低い値と最大値を超える値は、読み間違いとみなして使わない
- **NEW RECORD のスコアの保留（`state/hold.py` の `ResultHold`）**: スコアは Overmax からすぐ届くが、DJ POWER は OCR を待つので数秒遅れる。同時に切り替えるため、`record_result` が呼ぶ `ResultHold.on_result` で保留し、DJ POWER が分かったときに同じ `_touch()` で両方を見せる
  - 保留中も `self.song`・`self.result` は新しい値で、`snapshot()` が `ResultHold.shown` で前の値に置き換えるだけ（`record_snapshot`・`baseline`・`pb_return_seq` には新しい値が要るため）。表示に使う値は必ず `snapshot()` から取る。HTML では `result` が null のリザルト画面になるので、`resultView` の `noData` と同じ「RESULT・—」になる
  - 保留するのは NEW RECORD のときと、まだ判定できないとき（`play_verified` の前など）。更新なしと分かったらすぐ出す。`PlayRecorder` の OCR の準備ができていて（`enable_result_hold`）、DJ CLASS の設定があるときだけ働く
  - 終わるのは、OCR（`set_dj_power_from_result`）か V-Archive（`merge_dj_powers`）で DJ POWER が分かったとき、`PlayRecorder` が読み終えた・諦めたとき（`end_result_hold`。読めないままリザルト画面を抜けていれば、V-Archive からの取り直しを `RESULT_HOLD_LEFT` 秒待つ）、`RESULT_HOLD_MAX` 秒の時間切れ（`update_phase`）のどれか。Overmax の結果が届かず OCR の値を表示に出すとき（`_show_ocr_result`）も、DJ POWER を反映してからすぐ `end_result_hold` を呼び、同時に切り替える。`_record_play` に途中で戻る経路を足すときは、必ず `end_result_hold` を呼ぶ
  - 同じ結果はリザルト画面にいる間に何度も届くので、一度出したリザルトは `ResultHold` の `_done_seq` に番号を入れて、もう保留しない（入れないと、出したスコアがまた隠れる）
- HTML は `st.dj_class.enabled` が false なら欄ごと出さない
