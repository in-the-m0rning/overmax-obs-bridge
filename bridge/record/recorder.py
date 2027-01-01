"""プレイ記録（リザルト画面を 1 プレイ 1 行で CSV に追記する）"""

from __future__ import annotations

import threading
import time
from pathlib import Path
from typing import Any, Dict, Optional, Union

from ..judge import MIN_VALID_RATE
from ..state import RESULT_HOLD_LEFT, BridgeState
from ..util import fmt_rate, log
from .history import history_entry
from .row import build_row, describe_row
from .scan import FIRST_DELAY, OcrScan, OvermaxScan, Reading
from .shooter import ResultShooter, save_shot
from .writer import PlayRecordWriter

FAILED_KEEP = 30  # 読み取りに失敗したときの画像を残す枚数


def session_summary(ses: Dict[str, Any]) -> str:
    """セッションの累計を 1 行で（コンソール用）"""
    text = f"{ses['plays']} プレイ / {ses['hit_notes']:,} ノート（BREAK {ses['judge']['break']:,}）"
    if ses["rate"] is not None:
        text += f" / RATE {fmt_rate(ses['rate'])} / MAX 100% の割合 {fmt_rate(ses['judge_percent']['max_100'])}"
    if ses["missed"]:
        text += f" / 読み取れなかったプレイ {ses['missed']}"
    return text


class PlayRecorder:
    """リザルト画面に入るたびに、画面を OCR して 1 プレイ分の記録を CSV に追記し、
    NEW RECORD ならそのリザルト画面のスクリーンショットを保存するスレッド。

    1 プレイ分の流れ（_record_play）:
      1. リザルト画面にいる間、値が確定するまで読む（_watch と scan.py）
      2. Overmax から結果が届いていなければ、OCR の値を先に表示に出して、少しだけ待つ
      3. セッションの累計に足す
      4. 1 行分の値を作る（row.py）
      5. DJ POWER を反映し、保留していた NEW RECORD のスコアを出す
      6. プレイ履歴に足し、CSV に書く
      7. NEW RECORD なら、スクリーンショットを保存する
    途中で戻る経路でも、必ず end_result_hold を呼ぶこと（呼ばないと、保留しているスコアが時間切れまで出ない）
    """

    def __init__(self, state: BridgeState, writer: Optional[PlayRecordWriter], reader: Any,
                 window_title: str, failed_dir: Path, shot_dir: Optional[Path]) -> None:
        self.state = state
        self.writer = writer  # --no-record のときは None（履歴とスクリーンショットだけ）
        self.reader = reader  # ocr.reader.ResultReader。OCR を使わないときは None
        self.window_title = window_title
        self.failed_dir = failed_dir  # 読み取りに失敗したときの画面の保存先
        self.shot_dir = shot_dir  # NEW RECORD のスクリーンショットの保存先。撮らないときは None

    def run(self, stop: threading.Event) -> None:
        seen = self._prepare()
        while not stop.is_set():
            # リザルト画面に入ったらすぐ起きる（timeout は stop を見るためだけ）
            if self.state.wait_result_seq(seen, 0.5) == seen:
                continue
            snap = self.state.record_snapshot()
            seen = snap["seq"]
            # スクリーンショットは OCR を待たずにすぐ撮り始める（保存するのは NEW RECORD と決まったときだけ）
            shooter = ResultShooter(self.state, seen, self.window_title).start() if self.shot_dir is not None else None
            try:
                self._record_play(seen, snap["entered_ms"], shooter, stop)
            except Exception as e:  # noqa: BLE001 - 記録の失敗でブリッジ本体を止めない
                log(f"プレイ記録の保存中にエラーが起きました: {e!r}")
                self.state.end_result_hold(seen)
            finally:
                if shooter is not None:
                    shooter.stop()

    def _prepare(self) -> int:
        """OCR の準備をする。戻り値は、もう終わっているリザルトの番号（次の番号から記録する）"""
        if self.reader is not None:
            try:
                self.reader.warmup()
            except Exception as e:  # noqa: BLE001
                log(f"OCR を初期化できませんでした（{e}）。Overmax から取れる列だけ記録します")
                self.reader = None
        if self.reader is None:
            return self.state.record_snapshot()["seq"]
        self.state.enable_session()
        # DJ POWER を読めるときだけ、NEW RECORD のスコアを DJ POWER が分かるまで待たせる
        return self.state.enable_result_hold()

    def _result_snapshot(self, seq: int) -> Optional[Dict[str, Any]]:
        """seq 番のリザルト画面にいれば、今の状態。抜けていれば（次のプレイが始まったときも）None"""
        snap = self.state.record_snapshot()
        return snap if snap["seq"] == seq and snap["in_result"] else None

    def _record_play(self, seq: int, entered_ms: int, shooter: Optional[ResultShooter],
                     stop: threading.Event) -> None:
        scan = OcrScan(self.reader, self.window_title) if self.reader is not None else None
        snap = self._watch(seq, scan or OvermaxScan(), stop)
        ocr_note = scan.note() if scan is not None else ""
        reading = scan.best() if scan is not None else None
        # 読み取っている間に届いた結果（is_pb など）も使う
        snap = self._result_snapshot(seq) or snap
        if reading is not None and snap is not None:
            self._show_ocr_result(seq, snap, reading)
            snap = self._wait_overmax_result(seq, reading, stop) or snap

        rec = reading.rec if reading is not None else None
        if scan is not None:  # 曲が分からなくても判定数は分かるので、楽曲情報の有無によらず累計に入れる
            self.state.add_session_play(rec["judge"] if rec else None)
        snap = snap or self.state.record_snapshot()
        if not snap["song"]:
            if self.writer is not None:
                log("リザルト画面を認識しましたが楽曲情報が無いため、プレイ記録は保存しませんでした")
            self.state.end_result_hold(seq)
            return

        saved_img = self._save_failed(scan.last_img) if scan is not None and rec is None else None
        row = build_row(snap, rec, scan.status() if scan is not None else "disabled", entered_ms)
        self._show_dj_power(seq, row)
        # 履歴には今回の RATE も出るので、保留していたスコアを出してから足す
        entry = history_entry(row)
        if entry is not None:
            self.state.add_history(seq, entry)
        path = self.writer.append(row) if self.writer is not None else None
        if path is not None:
            failed = f" 読み取り失敗時の画面: {saved_img}" if saved_img is not None else ""
            log(f"{describe_row(row, ocr_note)}{failed} → {path.name}")
        if scan is not None:
            log(f"セッションの累計: {session_summary(self.state.session())}")
        # 判定欄が出るまで待つことがあるので、プレイ記録の保存とスコアの表示を済ませてから最後に行う
        if shooter is not None and self.shot_dir is not None and row["is_new_record"]:
            save_shot(self.shot_dir, *shooter.finish(), row, entered_ms)

    def _watch(self, seq: int, scan: Union[OcrScan, OvermaxScan], stop: threading.Event) -> Optional[Dict[str, Any]]:
        """リザルト画面にいる間、値が確定するか時間切れになるまで読む。戻り値は、リザルト画面で最後に取った状態"""
        last: Optional[Dict[str, Any]] = None
        stop.wait(FIRST_DELAY)
        while not stop.is_set():
            snap = self._result_snapshot(seq)
            if snap is None:
                break
            last = snap
            if scan.step(snap["result"]) or scan.expired():
                break
            stop.wait(scan.next_wait())
        return last

    def _show_ocr_result(self, seq: int, snap: Dict[str, Any], reading: Reading) -> None:
        """リザルト画面が出ていても、Overmax が認識できずに結果を届けないことがある（実ログでは 42 プレイ中 2 回）。
        そのときは OCR で読んだ結果を表示に出す。NEW RECORD なら DJ POWER も同時に切り替える"""
        song, rec = snap["song"], reading.rec
        if snap["result"] or not song or not reading.status.startswith("ok") or rec["rate"] < MIN_VALID_RATE:
            return
        song_id, mode, diff = song.get("song_id"), song.get("mode"), song.get("diff")
        shown = self.state.record_ocr_result(seq, song_id, mode, diff, rec["rate"],
                                             rec["judge"]["break"] == 0, rec["new_record_band"])
        if shown is None:  # 届いた・リザルト画面を抜けた・別の譜面に変わった
            return
        if shown["is_pb"] and rec["dj_power"] is not None:
            self.state.set_dj_power_from_result(song_id, mode, diff, song.get("level"), rec["dj_power"])
        self.state.end_result_hold(seq)
        log(f"Overmax から結果が届かないので、OCR で読んだ結果を表示します: {fmt_rate(shown['rate'])}"
            f"{' MAX COMBO' if shown['is_max_combo'] else ''}{' → NEW RECORD' if shown['is_pb'] else ''}")

    def _wait_overmax_result(self, seq: int, reading: Reading, stop: threading.Event) -> Optional[Dict[str, Any]]:
        """プレイ記録に使う曲と結果（is_pb など）のために、Overmax の結果が届くのを最大 3 秒待つ。
        戻り値は、最後に見たときの状態（リザルト画面を抜けていれば None）"""
        snap: Optional[Dict[str, Any]] = None
        # RATE が MIN_VALID_RATE 未満の結果は届かないので待たない
        for _ in range(10 if reading.rec["rate"] >= MIN_VALID_RATE else 0):
            snap = self._result_snapshot(seq)
            if snap is None or snap["overmax_result"] or stop.is_set():
                break
            stop.wait(0.3)
        return snap

    def _show_dj_power(self, seq: int, row: Dict[str, Any]) -> None:
        """NEW RECORD なら、読めた DJ POWER を表示に出す。保留していたスコアも同時に出る"""
        power = row["dj_power"]
        if row["is_new_record"] and power is not None:
            self.state.set_dj_power_from_result(row["song_id"], row["mode"], row["diff"], row["level"], power)
        # DJ POWER を読めなかったときも、スコアは出す。リザルト画面を抜けていれば、NEW RECORD の取り直し（DjClassFetcher）で
        # V-Archive から取れることがあるので、少しだけ待つ
        left = self._result_snapshot(seq) is None
        self.state.end_result_hold(seq, RESULT_HOLD_LEFT if left and power is None else 0.0)

    def _save_failed(self, img: Any) -> Optional[Path]:
        """読み取りに失敗した画面を残す（最新の FAILED_KEEP 枚。撮れていなければ何もしない）"""
        if img is None:
            return None
        try:
            self.failed_dir.mkdir(parents=True, exist_ok=True)
            path = self.failed_dir / f"{time.strftime('%Y%m%d_%H%M%S')}.png"
            img.save(path)
            for old in sorted(self.failed_dir.glob("*.png"))[:-FAILED_KEEP]:
                old.unlink()
            return path
        except OSError:
            return None
