#!/usr/bin/env python3
"""
Overmax -> OBS ブリッジ（起動用のスクリプト。本体は bridge/、配信する HTML・CSS は web/ にある）

Overmax のローカル IPC (SSE `GET /events` + JSON-RPC `POST /rpc`) を受信し、
OBS で使える形に変換して出力します。

  1. ブラウザソース用:  http://127.0.0.1:30250/          (web/overlay.html を配信)
                        http://127.0.0.1:30250/state.json (現在の楽曲情報 JSON)
                        http://127.0.0.1:30250/jacket/<song_id>.jpg (ジャケット画像)
  2. テキストソース用:  obs_text/*.txt                    (変更時のみ上書き)
  3. 画像ソース用:      obs_text/jacket.jpg               (現在の曲のジャケット)

ジャケット画像は V-Archive から曲ごとに 1 回だけダウンロードし、jacket_cache/ に保存します。
jackets/<song_id>.jpg を置くと、その画像が優先されます（V-Archive に無い曲の差し替え用）。

Overmax の IPC は SSE 応答に CORS ヘッダーを付けないため、OBS のブラウザソースから
直接 /events に接続するとブラウザ側でブロックされます。このスクリプトが同一オリジンで
HTML と JSON を配信することでその問題を回避します。

  4. プレイ記録:        play_records.csv                  (リザルト画面に入るたびに 1 プレイ 1 行で追記)
  5. スクリーンショット: screenshots/*.png                (NEW RECORD のときのリザルト画面)
  6. DJ CLASS:          http://127.0.0.1:30250/djclass    (今のボタン数の DJ CLASS。V-Archive Open API から取得。
                                                           varchive.json にニックネームを書いたときだけ。
                                                           縦画面用は /djclass-vertical)
  7. 譜面ごとの DJ POWER: 楽曲情報のパネルに表示             (V-Archive Open API から取得。DJ CLASS と同じ設定で有効になる)
  8. セッションの累計:  http://127.0.0.1:30250/session    (起動してから叩いたノート数・累計の RATE・判定ごとの割合。OCR が使えるときだけ)

必要なもの: Python 3.8 以降（追加パッケージ不要）
プレイ記録にスコア・判定数・DJ POWER を入れる場合のみ requirements-ocr.txt のパッケージが必要

使い方:
  python overmax_obs_bridge.py
  python overmax_obs_bridge.py --overmax-port 30110                  # ポートを直接指定

設定ファイル: bridge.ini（無ければ起動時にひな形を作る）の overmax_dir に overmax.exe のあるフォルダを書くと、
              Overmax が起動していないときにブリッジが起動する
"""

import sys

from bridge.app import main
from bridge.paths import FROZEN

if __name__ == "__main__":
    code = main()
    if FROZEN and code != 0:
        # exe をダブルクリックで起動したとき、エラーを読む前にウィンドウが閉じないようにする（start_bridge.bat の pause の代わり）
        try:
            input("Enter キーで終了します")
        except (EOFError, KeyboardInterrupt):
            pass
    sys.exit(code)
