"""プレイ記録の 1 行（1 プレイ分の値）を作る。CSV とプレイ履歴の両方に使う"""

from __future__ import annotations

import time
from typing import Any, Dict, Optional, Tuple

from ..judge import JUDGE_COLUMNS, MIN_VALID_RATE
from ..state import chart_key


def local_time(entered_ms: int) -> time.struct_time:
    """リザルト画面に入った時刻（分からなければ今）"""
    return time.localtime((entered_ms or time.time() * 1000) / 1000)


def _compare_best(snap: Dict[str, Any], rec: Optional[Dict[str, Any]], rate: Any) -> Tuple[bool, Optional[float]]:
    """(NEW RECORD か, プレイ前の自己ベストの RATE)。自己ベストは、分からなければ None、未プレイなら 0"""
    base, result = snap["baseline"], snap["result"] or {}
    prev_best: Optional[float] = None
    if base and base.get("key") == chart_key(snap["song"] or {}) and base.get("best_known"):
        prev_best = float(base.get("best_rate") or 0.0)
    better = (prev_best is not None and isinstance(rate, (int, float))
              and rate >= MIN_VALID_RATE and rate > prev_best + 1e-6)
    is_new = bool(result.get("is_pb")) or bool(rec and rec["new_record_band"]) or better
    # Overmax の自己ベストが 0% のときは、未プレイか、80% 未満の記録しか無いかを区別できない。
    # 更新していれば画面の差（▲）から計算した値を使い、更新していなければ分からないので空欄にする
    if rec and not prev_best:
        if rec["prev_best_rate"] is not None:
            prev_best = rec["prev_best_rate"]
        elif not is_new:
            prev_best = None
    return is_new, prev_best


def build_row(snap: Dict[str, Any], rec: Optional[Dict[str, Any]], status: str, entered_ms: int) -> Dict[str, Any]:
    """writer.RECORD_COLUMNS の各列の値。snap は BridgeState.record_snapshot、rec は OCR で読めた値（無ければ None）"""
    song, result = snap["song"] or {}, snap["result"] or {}
    ocr = rec or {}
    judge = ocr.get("judge") or {}
    rate = rec["rate"] if rec else result.get("rate")
    is_new, prev_best = _compare_best(snap, rec, rate)
    gain = round(rate - prev_best, 2) if isinstance(rate, (int, float)) and prev_best is not None else None
    row: Dict[str, Any] = {
        "played_at": time.strftime("%Y-%m-%d %H:%M:%S", local_time(entered_ms)),
        "rate": f"{rate:.2f}" if isinstance(rate, (int, float)) else None,
        "is_max_combo": bool(result.get("is_max_combo")) or judge.get("break") == 0,
        "is_new_record": is_new,
        "prev_best_rate": f"{prev_best:.2f}" if prev_best is not None else None,
        "rate_gain": f"{gain:.2f}" if gain is not None else None,
        "ocr_status": status,
    }
    for name in ("song_id", "title", "composer", "dlc_name", "mode", "diff", "level", "floor_name"):
        row[name] = song.get(name)
    for name in ("score", "total_notes", "best_combo", "dj_power", "dj_class_point", "speed"):
        row[name] = ocr.get(name)
    for name in JUDGE_COLUMNS:
        row[name] = judge.get(name)
    return row


def describe_row(row: Dict[str, Any], ocr_note: str) -> str:
    """保存した 1 行の要約（コンソール用）。ocr_note は読み取りの回数と時間（CSV には入れない）"""
    parts = [f"プレイ記録: {row['title']} [{row['mode']} {row['diff']}]"]
    if row["rate"] is not None:
        parts.append(f"{row['rate']}%")
    for name, label in (("score", "SCORE"), ("break", "BREAK"), ("dj_power", "DJ POWER")):
        if row[name] is not None:
            parts.append(f"{label} {row[name]}")
    status = row["ocr_status"] + (f"、{ocr_note}" if ocr_note else "")
    return " / ".join(parts) + (" NEW RECORD" if row["is_new_record"] else "") + f"（{status}）"
