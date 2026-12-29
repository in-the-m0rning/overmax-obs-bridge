"""プレイ履歴（楽曲情報パネルが選曲中とリザルト画面に出す一覧）の 1 件ずつの値を、プレイ記録の行から作る"""

from __future__ import annotations

import csv
import io
import math
import time
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional

from ..util import log

# 先頭がプレイ記録の書式。残りは、Excel で上書き保存したときに変わる書式
TIME_FORMATS = ("%Y-%m-%d %H:%M:%S", "%Y/%m/%d %H:%M:%S", "%Y/%m/%d %H:%M", "%Y-%m-%d %H:%M")
NEEDED_COLUMNS = {"played_at", "song_id", "title", "mode", "diff", "rate"}


def _number(v: Any) -> Optional[float]:
    try:
        n = float(v)
    except (TypeError, ValueError):
        return None
    return n if math.isfinite(n) else None


def _integer(v: Any) -> Optional[int]:
    n = _number(v)
    return None if n is None else int(n)


def _flag(v: Any) -> bool:
    return str(v).upper() in ("1", "TRUE")


def _played_ms(text: Any) -> Optional[int]:
    for fmt in TIME_FORMATS:
        try:
            return int(time.mktime(time.strptime(str(text), fmt)) * 1000)
        except (ValueError, OverflowError):
            pass
    return None


def history_entry(row: Mapping[str, Any]) -> Optional[Dict[str, Any]]:
    """プレイ記録の 1 行（build_row の戻り値か、CSV から読んだ文字列）を、履歴の 1 件にする。
    日時か譜面が分からない行は None"""
    played_ms, song_id = _played_ms(row.get("played_at")), _integer(row.get("song_id"))
    if played_ms is None or song_id is None or not row.get("mode") or not row.get("diff"):
        return None
    return {
        "played_ms": played_ms, "song_id": song_id, "title": row.get("title") or "",
        "mode": row["mode"], "diff": row["diff"], "level": _integer(row.get("level")),
        "rate": _number(row.get("rate")), "break": _integer(row.get("break")),
        "is_max_combo": _flag(row.get("is_max_combo")), "is_new_record": _flag(row.get("is_new_record")),
    }


def read_history(paths: List[Path]) -> List[Dict[str, Any]]:
    """プレイ記録の CSV（退避中の .pending.csv も）から過去の履歴を読む。読むだけで、ファイルは書き換えない"""
    entries: List[Dict[str, Any]] = []
    for path in paths:
        try:
            text = path.read_bytes().decode("utf-8-sig")
        except FileNotFoundError:
            continue
        except (OSError, UnicodeDecodeError) as e:
            log(f"{path.name} を読めないため、過去のプレイ履歴には出しません: {e}")
            continue
        reader = csv.DictReader(io.StringIO(text, newline=""))
        if not NEEDED_COLUMNS.issubset(reader.fieldnames or ()):
            if text.strip():
                log(f"{path.name} の列構成が違うため、過去のプレイ履歴には出しません")
            continue
        entries.extend(e for e in map(history_entry, reader) if e is not None)
    return entries
