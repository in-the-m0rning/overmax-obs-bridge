"""ファイルの場所（スクリプト・exe のどちらで動かしても同じ基準になるようにする）"""

from __future__ import annotations

import sys
from pathlib import Path

# exe（PyInstaller）で動かすときは __file__ が一時展開フォルダを指すので、exe のあるフォルダを基準にする。
# スクリプトで動かすときは overmax_obs_bridge.py のあるフォルダ（このパッケージの 1 つ上）。
# 出力ファイル（obs_text/ など）と jackets/・cache/ の探索はこのフォルダで行う
FROZEN = getattr(sys, "frozen", False)
SCRIPT_DIR = Path(sys.executable).resolve().parent if FROZEN else Path(__file__).resolve().parent.parent
# exe に同梱したファイル（web/ と song_titles.json）の場所（スクリプトで動かすときは SCRIPT_DIR と同じ）
BUNDLE_DIR = Path(getattr(sys, "_MEIPASS", SCRIPT_DIR))


def resource_file(name: str) -> Path:
    """配信する HTML・CSS（"web/panel.html" など）と song_titles.json。
    SCRIPT_DIR（exe の横）に同じ名前のファイルがあればそれを、無ければ同梱したものを使う（横に置くときは web/ に入れない）"""
    local = SCRIPT_DIR / Path(name).name
    return local if local.exists() else BUNDLE_DIR / name
