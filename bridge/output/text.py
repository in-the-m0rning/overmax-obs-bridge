"""テキストファイル出力（OBS「テキスト (GDI+)」の「ファイルから読み取り」用）"""

from __future__ import annotations

import threading
from pathlib import Path
from typing import Any, Dict

from ..judge import JUDGE_COLUMNS, JUDGE_WEIGHTS
from ..state import BridgeState
from ..util import atomic_write, fmt_power, fmt_rate


def session_judge_text(ses: Dict[str, Any]) -> str:
    """セッションの判定ごとの数と割合を 1 行に 1 つずつ（リザルト画面の JUDGEMENT DETAILS と同じ順）"""
    lines = []
    for name in JUDGE_COLUMNS:
        label = "BREAK" if name == "break" else f"MAX {JUDGE_WEIGHTS[name]}%"
        lines.append(f"{label}: {ses['judge'][name]:,} ({fmt_rate(ses['judge_percent'][name])})")
    return "\n".join(lines)


def chart_text(song: Dict[str, Any]) -> str:
    """譜面（8B SC Lv.15）"""
    text = " ".join(x for x in (song.get("mode"), song.get("diff")) if x)
    return text if song.get("level") is None else f"{text} Lv.{song['level']}"


def now_playing_text(song: Dict[str, Any]) -> str:
    """曲名 / 作曲者  [譜面]"""
    text = song.get("title") or ""
    if song.get("composer"):
        text += f" / {song['composer']}"
    chart = chart_text(song)
    return f"{text}  [{chart}]" if chart else text


def best_text(song: Dict[str, Any]) -> str:
    """自己ベストの RATE。MAX COMBO ならそれも"""
    best = fmt_rate(song.get("best_rate"))
    return f"{best} MAX COMBO" if best and song.get("is_max_combo") else best


def result_text(result: Dict[str, Any]) -> str:
    """今回の結果（リザルト画面だけ。空なら空文字）"""
    return (fmt_rate(result.get("rate")) + (" MAX COMBO" if result.get("is_max_combo") else "")
            + (" NEW RECORD" if result.get("is_pb") else ""))


def dj_class_text(dj_class: Dict[str, Any]) -> str:
    """今のボタン数の DJ CLASS"""
    mode = (dj_class.get("modes") or {}).get(dj_class.get("mode")) or {}
    return mode.get("dj_class") or ""


def text_outputs(snap: Dict[str, Any]) -> Dict[str, str]:
    """ファイル名 → 中身。snap は /state.json と同じ内容（BridgeState.snapshot）"""
    s = snap.get("song") or {}
    ses = snap["session"]
    return {
        "now_playing.txt": now_playing_text(s),
        "title.txt": s.get("title") or "",
        "composer.txt": s.get("composer") or "",
        "chart.txt": chart_text(s),
        "level.txt": "" if s.get("level") is None else str(s["level"]),
        "floor.txt": s.get("floor_name") or "",
        "best_rate.txt": best_text(s),
        "dj_power.txt": fmt_power(s.get("dj_power"), ""),  # 今の譜面の DJ POWER（varchive.json を設定したときだけ）
        "dlc.txt": s.get("dlc_name") or s.get("dlc") or "",
        "result.txt": result_text(snap.get("result") or {}),
        "scene.txt": snap.get("scene") or "",
        "dj_class.txt": dj_class_text(snap.get("dj_class") or {}),  # varchive.json を設定したときだけ
        # セッションの累計（OCR が使えるときだけ。RATE と判定は 1 プレイ終わるまで空）
        "session_plays.txt": f"{ses['plays']:,}" if ses["enabled"] else "",
        "session_notes.txt": f"{ses['hit_notes']:,}" if ses["enabled"] else "",
        "session_rate.txt": fmt_rate(ses["rate"]),
        "session_judge.txt": session_judge_text(ses) if ses["total_notes"] else "",
    }


def text_writer_loop(state: BridgeState, out_dir: Path, stop: threading.Event) -> None:
    """状態が変わるたびに、中身の変わったファイルだけを書き直すスレッド"""
    out_dir.mkdir(parents=True, exist_ok=True)
    written: Dict[str, str] = {}  # 書き出した中身
    last_version = -1
    while not stop.is_set():
        snap = state.snapshot()
        if snap["version"] != last_version:
            done = True
            for name, text in text_outputs(snap).items():
                if written.get(name) == text:
                    continue
                if atomic_write(out_dir / name, text):
                    written[name] = text
                else:
                    done = False
            if done:  # 書けなかったファイル（OBS が開いているなど）があれば、状態が変わらなくても次の回に書き直す
                last_version = snap["version"]
        if snap["version"] == last_version:
            state.wait_change(last_version, 1.0)  # 変わったらすぐ書く（timeout は stop を見るためだけ）
        else:
            stop.wait(0.2)
