"""判定（MAX 100% 〜 BREAK）の一覧と RATE の計算"""

from __future__ import annotations

from typing import Optional

JUDGE_COLUMNS = ["max_100", "max_90", "max_80", "max_70", "max_60", "max_50",
                 "max_40", "max_30", "max_20", "max_10", "max_1", "break"]
# 判定ごとの RATE の重み（MAX 90% なら 90、BREAK は 0）。RATE は判定数の加重平均になる
JUDGE_WEIGHTS = {name: 0 if name == "break" else int(name[len("max_"):]) for name in JUDGE_COLUMNS}

# これ未満の RATE は、Overmax がリザルトを無効として扱い、選曲画面の自己ベストも 0% として届ける（実ログで確認）。
# 自己ベストと比べられず、表示しても選曲画面に戻ると消えるので、OCR で読めても表示には使わない（docs/records.md の「NEW RECORD の判定」）。
# プレイ記録の NEW RECORD も、自己ベストとの比較では決めず、画面の NEW RECORD の帯だけで決める
MIN_VALID_RATE = 80.0


def floor_percent(part: int, whole: int) -> Optional[float]:
    """part / whole を % にして、小数第 2 位までで切り捨てる（ゲームの RATE と同じ。四捨五入だと、
    MAX 100% 以外があっても 100.00% になることがある）。whole が 0 なら None"""
    return part * 10000 // whole / 100 if whole else None
