"""ログ・ファイルの書き込み・数値の書式など、どのモジュールからも使う小さな関数"""

from __future__ import annotations

import io
import os
import sys
import time
from pathlib import Path
from typing import Any, Optional


def log(msg: str) -> None:
    print(f"[{time.strftime('%H:%M:%S')}] {msg}", flush=True)


def make_output_safe() -> None:
    """出力をファイルやパイプにリダイレクトすると文字コードが cp932 などになり、⚙ のような文字で print が
    例外を出す（ログを出したスレッドごと止まり、Overmax に再接続しなくなる）。表せない文字は ? にして出力を続ける"""
    for stream in (sys.stdout, sys.stderr):
        if not isinstance(stream, io.TextIOWrapper):  # 出力先が無い（None）・reconfigure の無いストリーム
            continue
        try:
            stream.reconfigure(errors="replace")
        except (ValueError, OSError):
            pass


def atomic_write(path: Path, text: str) -> bool:
    tmp = path.with_suffix(path.suffix + ".tmp")
    try:
        tmp.write_text(text, encoding="utf-8")
    except OSError:
        return False
    for _ in range(5):  # OBS が読み込み中だと Windows で置換に失敗することがある
        try:
            os.replace(tmp, path)
            return True
        except OSError:
            time.sleep(0.05)
    return False


def atomic_write_bytes(path: Path, data: bytes) -> bool:
    tmp = path.with_suffix(path.suffix + ".tmp")
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp.write_bytes(data)
    except OSError:
        return False
    for _ in range(5):
        try:
            os.replace(tmp, path)
            return True
        except OSError:
            time.sleep(0.05)
    return False


def fmt_rate(v: Optional[float]) -> str:
    return f"{v:.2f}%" if isinstance(v, (int, float)) else ""


def fmt_power(v: Any, missing: str = "-") -> str:
    """DJ POWER（DJ CLASS の djPowerConversion と、譜面ごとの djpower）を小数第 4 位まで。各 HTML と同じ"""
    return f"{v:,.4f}" if isinstance(v, (int, float)) else missing
