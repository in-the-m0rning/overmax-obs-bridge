"""NEW RECORD の判定"""

from __future__ import annotations

from typing import Any, Dict, NamedTuple, Optional


class NewRecord(NamedTuple):
    is_pb: bool    # 自己ベストを更新したか
    decided: bool  # 判定できたか（False なら、材料が無くて分からない）
    reason: str    # 判定理由（ログ用）


def judge_new_record(rate: Any, baseline: Dict[str, Any], overmax_pb: Optional[bool], already: bool) -> NewRecord:
    """Overmax の判定（overmax_pb。届いていなければ None）、プレイ前の自己ベスト（baseline）より高い rate、
    同じリザルト画面で一度更新と判定済み（already）、のどれかなら NEW RECORD"""
    best = baseline["best_rate"]
    better: Optional[bool] = None  # baseline より高いか（プレイ前の自己ベストか今回の RATE が分からなければ None）
    if baseline["best_known"] and isinstance(rate, (int, float)):
        better = rate > (best or 0.0) + 1e-6
    decided = better is not None or overmax_pb is not None
    if overmax_pb:
        return NewRecord(True, decided, "Overmax の判定")
    if better:
        return NewRecord(True, decided, f"前回ベスト {best:.2f}% から更新" if isinstance(best, (int, float)) else "初クリア")
    if already:
        return NewRecord(True, decided, "同じリザルト画面で更新済み")
    return NewRecord(False, decided, "更新なし" if decided else "判定材料なし（プレイ前の自己ベスト不明）")
