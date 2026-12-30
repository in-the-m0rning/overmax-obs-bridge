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


def text_outputs(snap: Dict[str, Any]) -> Dict[str, str]:
    s = snap.get("song") or {}
    r = snap.get("result") or {}
    chart = " ".join(x for x in (s.get("mode"), s.get("diff")) if x)
    if s.get("level") is not None:
        chart += f" Lv.{s['level']}"
    best = fmt_rate(s.get("best_rate"))
    if best and s.get("is_max_combo"):
        best += " MAX COMBO"
    now = ""
    if s:
        now = s.get("title") or ""
        if s.get("composer"):
            now += f" / {s['composer']}"
        if chart:
            now += f"  [{chart}]"
    result = ""
    if r:
        result = fmt_rate(r.get("rate"))
        if r.get("is_max_combo"):
            result += " MAX COMBO"
        if r.get("is_pb"):
            result += " NEW RECORD"
    dc = snap.get("dj_class") or {}
    dj_class = ((dc.get("modes") or {}).get(dc.get("mode")) or {}).get("dj_class") or ""
    ses = snap["session"]
    return {
        "now_playing.txt": now,
        "title.txt": s.get("title") or "",
        "composer.txt": s.get("composer") or "",
        "chart.txt": chart,
        "level.txt": "" if s.get("level") is None else str(s["level"]),
        "floor.txt": s.get("floor_name") or "",
        "best_rate.txt": best,
        "dj_power.txt": fmt_power(s.get("dj_power"), ""),  # 今の譜面の DJ POWER（varchive.json を設定したときだけ）
        "dlc.txt": s.get("dlc_name") or s.get("dlc") or "",
        "result.txt": result,
        "scene.txt": snap.get("scene") or "",
        "dj_class.txt": dj_class,  # 今のボタン数の DJ CLASS（varchive.json を設定したときだけ）
        # セッションの累計（OCR が使えるときだけ。RATE と判定は 1 プレイ終わるまで空）
        "session_plays.txt": f"{ses['plays']:,}" if ses["enabled"] else "",
        "session_notes.txt": f"{ses['hit_notes']:,}" if ses["enabled"] else "",
        "session_rate.txt": fmt_rate(ses["rate"]),
        "session_judge.txt": session_judge_text(ses) if ses["total_notes"] else "",
    }


def text_writer_loop(state: BridgeState, out_dir: Path, stop: threading.Event) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    written: Dict[str, str] = {}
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
