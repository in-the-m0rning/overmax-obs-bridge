"""ブリッジ全体で共有する状態。

本体は BridgeState（core.py）。Overmax のイベント・OCR・V-Archive の各スレッドが書き込み、HTTP サーバー・テキスト・ジャケットの
各スレッドが、変わるのを待って（wait_change）まとめて読む（snapshot）。ほかのファイルは、BridgeState が持つ部品:

- chart.py         譜面の同一性（chart_key）
- scene.py         画面の種類と、見出し用の大まかな状態（phase）の決め方
- new_record.py    NEW RECORD の判定
- hold.py          NEW RECORD のスコアの保留（DJ POWER と同時に出すため）
- dj_tables.py     V-Archive から取った DJ CLASS と、譜面ごとの DJ POWER
- session.py       起動してからの判定数の累計
- play_history.py  プレイ履歴

部品はロックを持たない。必ず BridgeState のロックの中で使う。
"""

from .chart import ChartKey, chart_key
from .core import BridgeState
from .dj_tables import DjPower
from .hold import RESULT_HOLD_LEFT
from .scene import DEFAULT_SELECT_GRACE

__all__ = ["DEFAULT_SELECT_GRACE", "RESULT_HOLD_LEFT", "BridgeState", "ChartKey", "DjPower", "chart_key"]
