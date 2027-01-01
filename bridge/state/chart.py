"""譜面の同一性"""

from __future__ import annotations

from typing import Any, Dict, Optional, Tuple

CHART_KEYS = ("song_id", "mode", "diff")
ChartKey = Tuple[Any, ...]  # (song_id, ボタン数, 難易度)


def chart_key(d: Optional[Dict[str, Any]]) -> Optional[ChartKey]:
    """楽曲・結果・履歴などの dict が、どの譜面のものか。これが同じなら同じ譜面とみなす"""
    return tuple(d.get(k) for k in CHART_KEYS) if d else None
