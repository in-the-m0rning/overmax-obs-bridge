"""判定（MAX 100% 〜 BREAK）の一覧と RATE の計算"""

from __future__ import annotations

from typing import Optional

JUDGE_COLUMNS = ["max_100", "max_90", "max_80", "max_70", "max_60", "max_50",
                 "max_40", "max_30", "max_20", "max_10", "max_1", "break"]
# 判定ごとの RATE の重み（MAX 90% なら 90、BREAK は 0）。RATE は判定数の加重平均になる
JUDGE_WEIGHTS = {name: 0 if name == "break" else int(name[len("max_"):]) for name in JUDGE_COLUMNS}


def floor_percent(part: int, whole: int) -> Optional[float]:
    """part / whole を % にして、小数第 2 位までで切り捨てる（ゲームの RATE と同じ。四捨五入だと、
    MAX 100% 以外があっても 100.00% になることがある）。whole が 0 なら None"""
    return part * 10000 // whole / 100 if whole else None
