"""セッション（ブリッジを起動してから終了するまで）の判定数の累計。PlayRecorder が OCR で読んだ値を足していく"""

from __future__ import annotations

import time
from typing import Any, Dict, Optional

from ..judge import JUDGE_COLUMNS, JUDGE_WEIGHTS, floor_percent


class SessionTotals:
    """必ず BridgeState のロックの中で使う"""

    def __init__(self) -> None:
        self.enabled = False  # OCR の準備ができているか（できていなければ判定数が分からない）
        self._started_ms = int(time.time() * 1000)
        self._plays = 0   # 累計に入れたプレイの数
        self._missed = 0  # リザルト画面を読み取れず、累計に入っていないプレイの数
        self._judge: Dict[str, int] = {name: 0 for name in JUDGE_COLUMNS}

    def add(self, judge: Optional[Dict[str, int]]) -> None:
        """1 プレイ分の判定数を足す。None なら、読み取れなかったプレイとして数だけ数える"""
        if judge is None:
            self._missed += 1
            return
        self._plays += 1
        for name in JUDGE_COLUMNS:
            self._judge[name] += judge[name]

    def snapshot(self) -> Dict[str, Any]:
        """/state.json の session。RATE は曲ごとの平均ではなく、判定数の加重平均"""
        judge = dict(self._judge)
        total = sum(judge.values())
        return {
            "enabled": self.enabled,
            "started_ms": self._started_ms,
            "plays": self._plays,
            "missed": self._missed,
            "total_notes": total,
            "hit_notes": total - judge["break"],  # 叩けたノート（BREAK を除く）
            "rate": floor_percent(sum(JUDGE_WEIGHTS[name] * n for name, n in judge.items()), total * 100),
            "judge": judge,
            "judge_percent": {name: floor_percent(n, total) for name, n in judge.items()},
        }
