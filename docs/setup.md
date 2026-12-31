# 起動と設定

使い始めるまでの手順は [README](../README.md#使い方) にあります。

## exe で動かす

Python を入れていない PC でも、1 つにまとめた exe で動かせます。新しくするときは、ブリッジを終了してから exe だけを上書きします（設定やプレイ記録はそのまま残ります）。オプションはショートカットのリンク先の後ろに付けます（→「[コマンドラインオプション](reference.md#コマンドラインオプション)」）。

- `obs_text/`・`jacket_cache/`・`jackets/`・`bridge_events.log`・`play_records.csv`・`screenshots/` は exe と同じフォルダに作られます（読み込みもここから）。Overmax の場所を書く設定ファイル `bridge.ini` も、最初に起動したときに exe と同じフォルダに作られます。DJ CLASS の設定ファイル `varchive.json` とエンブレム画像のフォルダ `djclass_emblems/` も exe と同じフォルダに置きます
- [プレイ記録](records.md#プレイ記録csv)用の OCR も exe に入っています（そのため exe は約 100 MB あります）。Python や追加パッケージを入れなくても、スコア・判定数・DJ POWER まで記録されます。起動時に `OCR 無効（この exe には OCR が入っていません）` と出るときは、OCR を入れられずにビルドされた exe なので、Python 3.8〜3.12 のある PC でビルドし直してください
- ウイルス対策ソフトが PyInstaller 製の exe を誤検知することがあります。その場合は `start_bridge.bat` で Python から動かしてください
- exe に入っているライブラリのライセンスは、リリースの `LICENSES.txt` にまとめてあります。exe をほかの人に渡すときは、このファイルも一緒に渡してください

## Python で動かす

1. Python 3.8 以降を入れる
2. このリポジトリを `git clone` するか、「Code」→「Download ZIP」でダウンロードして展開する
3. `start_bridge.bat` を実行する

- OBS に表示するだけなら、追加パッケージは要りません。プレイ記録にスコア・判定数・DJ POWER を入れたい場合だけ必要です（[OCR の準備](records.md#ocr-の準備)を参照。Python 3.12 まで）
- 設定ファイル（`bridge.ini`・`varchive.json`）、`djclass_emblems/`・`jackets/`、出力されるファイルは、`start_bridge.bat` と同じフォルダに置かれます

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
