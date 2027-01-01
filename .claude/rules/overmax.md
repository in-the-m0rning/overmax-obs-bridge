---
paths:
  - "bridge/overmax/**"
  - "bridge/app.py"
  - "bridge/config.py"
  - "song_titles.json"
---

# Overmax との連携（`bridge/overmax/`）

- **接続先の解決**: `endpoint_candidates()` が `overmax_dirs()`（`args.overmax_dir`、`OVERMAX_DATA_DIR`、`%LOCALAPPDATA%\Overmax`、スクリプトのフォルダ、カレント）の `cache/ipc_endpoint.json` を候補にし、更新日時が一番新しいものを使う。ポータブル版の Overmax（overmax.exe の横に cache/ がある）は `bridge.ini` の `overmax_dir` か `--overmax-dir` を指定しないと見つからない（接続は既定ポート 30110 で成功してしまうので気づきにくい）
- **Overmax の起動**: `main()` はポートを開けたあと、他のスレッドを動かす前に `start_overmax_if_needed()` を呼ぶ。`overmax.exe` のプロセスが無ければ（System32 の `tasklist` で確認。IPC に接続できるかでは判断しない。Overmax 側で連携をオフにしていると二重に起動してしまうため）、`overmax_dirs()` の順に探した `overmax.exe` を `DETACHED_PROCESS` で起動する（ブリッジを閉じても残る）。exe 版はブートローダーが `SetDllDirectoryW(_MEIPASS)` と `_PYI_*` の環境変数を設定していて、どちらも子プロセスに引き継がれる（実験で確認）ので、`launch_overmax` は起動する間だけ DLL の検索先を外し、`_PYI_*` を除いた環境変数で起動する。DLL の検索先はプロセス全体の設定なので、他のスレッドが動き出す前に呼ぶこと。起動したら `OVERMAX_START_WAIT` 秒は `run_forever` が「接続できません」の警告を出さない。`--no-overmax-launch` で無効。動作確認は `overmax.exe` という名前のダミー（作業用フォルダで `csc.exe` でビルド）で行い、ブリッジは Git Bash の `timeout` ではなく PowerShell の `Stop-Process` で止める（`timeout` は起動した Overmax ごと止めてしまう）
- **DLC の表示名**: `SongBuilder`（`song_info.py`）の `dlc_name` は `DLC_FULL_NAMES`（コード → 省略しない正式名の対応表）→ `cache/dlcs.json`（`endpoint_candidates()` と同じ候補から読む）→ コードの順で決める。V-Archive の名前は一部が省略形（`EMOTIONAL S.` など）なので、対応表が優先。新しいパックが出たら、対応表（`bridge/overmax/dlc.py`）と `colors.css`（色）の両方に追加する
- **曲名の置き換え**: Overmax の曲データは V-Archive の songs.json そのもので、曲名は韓国語の表記しか無い（Overmax の言語設定は UI だけ）。`SongBuilder` は `SongTitles.apply` で `song_titles.json`（`resource_file()` 経由。exe に同梱、横に置けば優先）の対応表を引き、`title` を置き換える（元の表記は `title_original`）。キーは曲名（NFC・空白をそろえて比較）か song_id の文字列、値は文字列か `{title, composer}`。更新日時を 2 秒ごとに見て読み直す。対応の無いハングルの曲名は song_id ごとに 1 回ログに出す
- **楽曲情報**: SSE の context（`song_id`/`mode`/`diff`/`rate` など）に RPC `get_song_info` の結果（曲名・作曲者・dlc・`patterns[]` の level と `floor_name`）を `SongBuilder.build` で合わせる（情報から決まる項目は `_info_fields`）。RPC 結果は song_id ごとにキャッシュ。Overmax は RPC エラーを HTTP 500 + JSON で返す
  - SSE のスレッドでは RPC を呼ばない（Overmax の応答待ちで画面の切り替わりの処理まで止まり、失敗した曲はパック・作曲者・レベルが次のイベントまで空のままだった）。キャッシュに無ければ空の項目で表示し、`info_loop` が取れた時点で `BridgeState.update_song` で埋める（譜面 `(song_id, mode, diff)` が変わっていれば何もしない）
  - 曲の組み立てから `set_song` までと、`info_loop` のキャッシュ登録から反映までは `SongBuilder.lock` で順番に行う（組み立てた直後に反映され、そのあと空の曲で上書きされるのを防ぐ）。ロックの順は `SongBuilder.lock` → `BridgeState._lock`
