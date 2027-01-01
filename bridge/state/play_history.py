"""プレイ履歴（パネルの選曲中とリザルト画面の一覧）。1 件は record/history.py の history_entry の値"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from .chart import ChartKey, chart_key

# /state.json に入れる件数（パネルの一覧に出すのは、欄に入る分だけ）
HISTORY_SESSION_MAX = 10  # このセッションの分
HISTORY_CHART_MAX = 20    # 表示中の譜面の分（パネルは RATE の推移のグラフにすべて使う）


class PlayHistory:
    """必ず BridgeState のロックの中で使う"""

    def __init__(self) -> None:
        # どちらも古い順
        self._session: List[Dict[str, Any]] = []  # このセッションの分
        self._charts: Dict[ChartKey, List[Dict[str, Any]]] = {}  # 譜面ごと。CSV にある過去の分も含む
        self._last_seq = 0  # _session の最後のプレイの、リザルトの番号（BridgeState.result_seq）

    def _add_to_chart(self, entry: Dict[str, Any]) -> None:
        self._charts.setdefault(chart_key(entry) or (), []).append(entry)

    def load(self, entries: List[Dict[str, Any]]) -> None:
        """CSV にある過去のプレイを、譜面ごとの履歴に入れる"""
        for entry in sorted(entries, key=lambda e: e["played_ms"]):  # Excel で並べ替えられていても、古い順にそろえる
            self._add_to_chart(entry)

    def add(self, seq: int, entry: Dict[str, Any]) -> None:
        """seq 番のリザルトのプレイを足す"""
        self._session.append(entry)
        self._add_to_chart(entry)
        self._last_seq = seq

    def snapshot(self, key: Optional[ChartKey], seq: Optional[int]) -> Dict[str, Any]:
        """/state.json の history。key は表示中の譜面、seq は今のリザルトの番号（リザルト画面でなければ None）"""
        # 今のリザルト画面のプレイには current をつける（パネルが色を変える）
        current = self._session[-1] if self._session and seq == self._last_seq else None
        chart = self._charts.get(key or (), [])
        return {
            "session": [dict(e) for e in self._session[-HISTORY_SESSION_MAX:]],  # 古い順
            "chart": [dict(e, current=e is current) for e in reversed(chart[-HISTORY_CHART_MAX:])],  # 新しい順
        }
