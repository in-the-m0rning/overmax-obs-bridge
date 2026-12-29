"""プレイ記録の CSV（play_records.csv）への追記"""

from __future__ import annotations

import csv
import io
import os
import time
from pathlib import Path
from typing import Any, Dict, Optional

from ..judge import JUDGE_COLUMNS
from ..util import log

RECORD_COLUMNS = (
    ["played_at", "song_id", "title", "composer", "dlc_name", "mode", "diff", "level", "floor_name",
     "rate", "score"]
    + JUDGE_COLUMNS
    + ["total_notes", "best_combo", "is_max_combo", "is_new_record", "prev_best_rate", "rate_gain",
       "dj_power", "dj_class_point", "speed", "ocr_status"]
)


class PlayRecordWriter:
    """play_records.csv に 1 行ずつ追記する。Excel で開きっぱなしで書けないときは .pending.csv に退避し、
    次に書けたときにまとめて戻す"""

    def __init__(self, path: Path) -> None:
        self.path = path
        self.pending_path = path.with_name(path.stem + ".pending" + path.suffix)

    @staticmethod
    def _cell(v: Any) -> Any:
        if v is None:
            return ""
        if isinstance(v, bool):
            return "1" if v else "0"
        return v

    def _read_pending(self) -> list:
        try:
            with self.pending_path.open("r", encoding="utf-8-sig", newline="") as f:
                rows = list(csv.reader(f))
        except (OSError, UnicodeDecodeError):
            return []
        return rows[1:] if rows and rows[0] == RECORD_COLUMNS else []

    @staticmethod
    def _unusable_reason(path: Path) -> str:
        """既存のファイルに追記できない理由（ファイル名に続ける文。追記できるなら空）。Excel で「CSV (コンマ区切り)」として保存し直すと Shift-JIS になる。
        先頭行は英字だけなので、先頭行だけを見ても文字コードの違いは分からない。ファイル全体が UTF-8 で読めるかを確かめる"""
        try:
            text = path.read_bytes().decode("utf-8-sig")
        except UnicodeDecodeError:
            return " が UTF-8 以外の文字コードで保存されていた"
        first = next(csv.reader(io.StringIO(text, newline="")), None)
        return "" if first == RECORD_COLUMNS else " の列構成が変わっていた"

    @classmethod
    def _append_rows(cls, path: Path, rows: list) -> None:
        new_file = not path.exists() or path.stat().st_size == 0
        reason = "" if new_file else cls._unusable_reason(path)
        if reason:  # 古いファイルは別名で残して新しく始める
            backup = path.with_name(f"{path.stem}.{time.strftime('%Y%m%d_%H%M%S')}{path.suffix}")
            os.replace(path, backup)
            log(f"{path.name}{reason}ため、古いファイルを {backup.name} に移しました")
            new_file = True
        with path.open("a", encoding="utf-8-sig", newline="") as f:  # BOM 付きで Excel でも文字化けしない
            writer = csv.writer(f)
            if new_file:
                writer.writerow(RECORD_COLUMNS)
            writer.writerows(rows)

    def append(self, row: Dict[str, Any]) -> Optional[Path]:
        """1 行追記して、書き込んだファイルを返す（書けなかったら None）"""
        cells = [self._cell(row.get(c)) for c in RECORD_COLUMNS]
        pending = self._read_pending()
        try:
            self._append_rows(self.path, pending + [cells])
        except OSError as e:
            try:
                self._append_rows(self.pending_path, [cells])
            except OSError as e2:
                log(f"プレイ記録を書き込めませんでした: {e2}")
                return None
            log(f"{self.path.name} に書き込めないため {self.pending_path.name} に退避しました"
                f"（Excel などで開いたままではありませんか？）: {e}")
            return self.pending_path
        if pending:
            try:
                self.pending_path.unlink()
            except OSError:
                pass
            log(f"退避していた {len(pending)} 件のプレイ記録を {self.path.name} に書き戻しました")
        return self.path
