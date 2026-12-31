"""プレイ記録（リザルト画面を 1 プレイ 1 行で CSV に追記する）"""

from __future__ import annotations

import re
import threading
import time
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

from ..judge import JUDGE_COLUMNS
from ..ocr.capture import capture_game, encode_png
from ..ocr.layout import RING_AREA, STILL_BOXES, judge_panel_visible, regions_unchanged
from ..ocr.reader import reconcile, stable_key
from ..state import RESULT_HOLD_LEFT, BridgeState, chart_key
from ..util import atomic_write_bytes, fmt_rate, log
from .history import history_entry
from .shooter import ResultShooter
from .writer import PlayRecordWriter


# これ未満の RATE は、Overmax がリザルトを無効として扱い、選曲画面の自己ベストも 0% として届ける（実ログで確認）。
# 自己ベストと比べられず、表示しても選曲画面に戻ると消えるので、OCR で読めても表示には使わない（docs/records.md の「NEW RECORD の判定」）。
# プレイ記録の NEW RECORD も、自己ベストとの比較では決めず、画面の NEW RECORD の帯だけで決める
MIN_VALID_RATE = 80.0


def filename_part(text: str, limit: int = 80) -> str:
    """ファイル名に使えない文字（\\ / : * ? " < > | と制御文字）を _ にして、長すぎる分を切る"""
    return re.sub(r'[\\/:*?"<>|\x00-\x1f]', "_", text).strip()[:limit].strip()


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
    NEW RECORD ならそのリザルト画面のスクリーンショットを保存するスレッド"""

    FIRST_DELAY = 1.0   # リザルト画面に入ってから最初に撮るまでの待ち（秒）
    INTERVAL = 0.25     # 撮り直しの間隔（カウントアップ演出が終わるのを待つため、数字が止まったと確かめられるまで撮る）
    STILL_WAIT = 4.0    # 最初に撮ってから、判定欄が出て数字が止まるのをこの秒数まで待つ。過ぎたら待たずに毎回読む（背景の演出などで画素が揺れ続けるとき）
    CHECK_WAIT = 1.0    # 読んだ画面を撮ってから、変わっていないかを確かめる（変わっていれば読み直す）画面を撮るまでの間隔。
                        # 短くしすぎると、遅れて動き出す数字を確定してしまう
    LATE_WAIT = 6.0     # 出ているはずの DJ POWER などが読めない・RATE や SCORE が判定数と合わないときは、演出の途中かもしれないので、
                        # リザルト画面に入ってからこの秒数までは確定しない
    BLIND_WAIT = 12.0   # リザルト画面に入ってからこの秒数を過ぎたら、判定欄が見えているときだけ読む（報酬の画面などを何度も読まない）
    BLIND_INTERVAL = 2.0  # 判定欄が見えないまま読むときの間隔（読めないことが多いので、CPU を使いすぎないよう間を空ける）
    CONFIRM_WAIT = 8.0  # 検証に 1 回通ったあと、この秒数で確かめきれなければ、その値を使う
    MAX_WAIT = 60.0     # 1 回も読めないまま、この秒数を過ぎたら諦める。報酬の画面（GOT REWARDS）は閉じるまで判定欄が見えないので長くする
    FAILED_KEEP = 30    # 読み取りに失敗したときの画像を残す枚数

    def __init__(self, state: BridgeState, writer: Optional[PlayRecordWriter], reader: Any,
                 window_title: str, disabled_reason: str, failed_dir: Path,
                 shot_dir: Optional[Path]) -> None:
        self.state = state
        self.writer = writer  # --no-record のときは None（履歴とスクリーンショットだけ）
        self.reader = reader  # ocr.reader.ResultReader。OCR を使わないときは None
        self.window_title = window_title
        self.disabled_reason = disabled_reason
        self.failed_dir = failed_dir
        self.shot_dir = shot_dir  # NEW RECORD のスクリーンショットの保存先。撮らないときは None

    def run(self, stop: threading.Event) -> None:
        if self.reader is not None:
            try:
                self.reader.warmup()
            except Exception as e:  # noqa: BLE001
                log(f"OCR を初期化できませんでした（{e}）。Overmax から取れる列だけ記録します")
                self.reader, self.disabled_reason = None, f"init:{type(e).__name__}"
        if self.reader is not None:
            self.state.enable_session()
        # DJ POWER を読めるときだけ、NEW RECORD のスコアを DJ POWER が分かるまで待たせる
        seen = self.state.enable_result_hold() if self.reader is not None else self.state.record_snapshot()["seq"]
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

    def _record_play(self, seq: int, entered_ms: int, shooter: Optional[ResultShooter],
                     stop: threading.Event) -> None:
        started = time.time()
        last_snap: Optional[Dict[str, Any]] = None
        last_img = None
        last_status = ""
        candidate: Optional[Tuple[Dict[str, Any], str]] = None
        candidate_key = None
        confirmed: Optional[Tuple[Dict[str, Any], str]] = None
        overmax_sig, overmax_since = None, 0.0
        # OCR は 1 回に CPU を 1〜2 秒使うので、結果の変わらない読み取りはしない（CPU 使用率がリザルト画面で跳ね上がっていた）:
        # ・判定欄が出て数字が止まる（前に撮った画面と STILL_BOXES の画素が同じになる）までは、演出の途中なので読まない
        # ・前回の読み取りから、読んだ範囲の画素が変わっていなければ読み直さない。前回が検証に通っていれば、
        #   同じ値を 2 回続けて読めたのと同じなので確定し、通っていなければ同じ失敗になるので画面が変わるまで待つ
        # ・読み直すときも、画素が変わった範囲だけを読む（read_result の prev）
        prev_img = None
        read_img, read_boxes, read_ok = None, [], False  # 最後に OCR した画面・変わっていないかを見る範囲・検証に通ったか
        prev_reading: Optional[Dict[str, Any]] = None  # 最後の読み取り結果
        settled = False  # 最後の読み取りに、演出の途中を疑うところ（LATE_WAIT）が無いか
        reads, read_at, first_read = 0, 0.0, 0.0
        candidate_at: Optional[float] = None  # 最初に検証に通った時刻
        stop.wait(self.FIRST_DELAY)
        first_shot = time.time()
        while not stop.is_set():
            snap = self.state.record_snapshot()
            if snap["seq"] != seq or not snap["in_result"]:
                break  # リザルト画面を抜けた（次のプレイが始まった）
            last_snap = snap
            if self.reader is not None:
                shot_at = time.time()
                try:
                    img = capture_game(self.window_title)
                except Exception as e:  # noqa: BLE001
                    last_status, candidate_key, read_img = f"failed:{type(e).__name__}:{e}", None, None
                else:
                    if last_img is None:
                        last_img = img
                    if read_img is not None and regions_unchanged(read_img, img, read_boxes):
                        if read_ok and (settled or time.time() - started >= self.LATE_WAIT):
                            confirmed = candidate
                            break
                        do_read = False
                    else:
                        now = time.time()
                        if now - first_shot < self.STILL_WAIT:
                            do_read = (prev_img is not None and regions_unchanged(prev_img, img, STILL_BOXES)
                                       and judge_panel_visible(img))
                        else:
                            do_read = judge_panel_visible(img) or (
                                now - started < self.BLIND_WAIT and now - read_at >= self.BLIND_INTERVAL)
                    prev_img = img
                    if do_read:
                        last_img = img  # 読めなかったときに残すのは、最後に読んだ画面
                        reads, read_at, first_read = reads + 1, shot_at, first_read or shot_at
                        read_img, read_boxes, read_ok = None, [], False
                        try:
                            reading = prev_reading = self.reader.read_result(img, prev_reading)
                            ok, status, rec = reconcile(
                                reading, (snap["result"] or {}).get("rate"))
                            # 読めなかったときは、見出しを探す範囲（光の演出で隠れることがある）が変わっても読み直す
                            complete = rec is not None and rec["best_combo"] is not None
                            read_img = img
                            if not complete:
                                read_boxes = reading["read_boxes"] + [RING_AREA]
                            elif "inferred" in status:  # リングの周りの数字から補った値がある
                                read_boxes = reading["read_boxes"]
                            else:  # 突き合わせは済んだので、リングの周りの数字に光る星が重なっただけなら読み直さない
                                read_boxes = reading["value_boxes"]
                        except Exception as e:  # noqa: BLE001
                            ok, status, rec, prev_reading = False, f"failed:{type(e).__name__}:{e}", None, None
                        last_status = status
                        if ok and rec is not None and rec["best_combo"] is None:
                            # BEST COMBO だけ読めていない。確定せずに CONFIRM_WAIT まで読み直し、
                            # それでも読めなければ BEST COMBO を空欄にして記録する
                            candidate_key = None
                            if candidate is None or candidate[0]["best_combo"] is None:
                                candidate = (rec, status)
                            candidate_at = candidate_at or time.time()
                        elif ok and rec is not None:  # rec が None になるのは ok が False のときだけ
                            read_ok = True
                            # DJ POWER は、RATE が MIN_VALID_RATE 未満なら画面に出ない
                            settled = status.startswith("ok") and (rec["rate"] < MIN_VALID_RATE or (
                                rec["dj_power"] is not None and rec["dj_class_point"] is not None))
                            key = stable_key(rec)
                            if key == candidate_key and (settled or time.time() - started >= self.LATE_WAIT):
                                confirmed = (rec, status)
                                break
                            candidate, candidate_key = (rec, status), key
                            candidate_at = candidate_at or time.time()
                        else:
                            candidate_key = None
            else:
                # OCR を使わないときは、Overmax の結果が出て 1 秒変わらなければ確定
                r = snap["result"]
                sig = None if not r else tuple(v for k, v in r.items() if k != "ts_ms")
                if sig != overmax_sig:
                    overmax_sig, overmax_since = sig, time.time()
                elif sig is not None and time.time() - overmax_since >= 1.0:
                    break
            if time.time() - started > self.MAX_WAIT or (
                    candidate_at is not None and time.time() - candidate_at > self.CONFIRM_WAIT):
                break
            stop.wait(max(self.INTERVAL, read_at + self.CHECK_WAIT - time.time()))
        ocr_note = ""
        if self.reader is not None:
            ocr_note = (f"数字が止まるまで {first_read - started:.1f} 秒・" if reads else "") + (
                f"OCR {reads} 回・合計 {time.time() - started:.1f} 秒")

        snap = self.state.record_snapshot()  # 読み取っている間に届いた結果（is_pb など）も使う
        if snap["seq"] == seq and snap["in_result"]:
            last_snap = snap

        # 読み取りが済んだあとで Overmax の結果がまだ届いていなければ、先に OCR の値を表示に出し、
        # プレイ記録に使う曲と結果（is_pb など）は、もう少しだけ Overmax を待つ
        chosen = confirmed or candidate
        if chosen:
            self._show_ocr_result(seq, snap, *chosen)
            # RATE が MIN_VALID_RATE 未満の結果は届かないので待たない
            for _ in range(10 if chosen[0]["rate"] >= MIN_VALID_RATE else 0):
                snap = self.state.record_snapshot()
                if snap["seq"] != seq or not snap["in_result"] or snap["overmax_result"] or stop.is_set():
                    break
                stop.wait(0.3)
            if snap["seq"] == seq and snap["in_result"]:
                last_snap = snap

        if confirmed:
            rec, status = confirmed
        elif candidate:  # 1 回だけ検証を通った（2 回続けて同じ値は確認できなかった）
            rec, status = candidate[0], candidate[1] + ";single_read"
        else:
            rec = None
            status = last_status or ("disabled" if self.reader is None else "failed:left_result_screen")
        if self.reader is not None:  # 曲が分からなくても判定数は分かるので、楽曲情報の有無によらず累計に入れる
            self.state.add_session_play(rec["judge"] if rec else None)

        snap = last_snap or self.state.record_snapshot()
        if not snap["song"]:
            if self.writer is not None:
                log("リザルト画面を認識しましたが楽曲情報が無いため、プレイ記録は保存しませんでした")
            self.state.end_result_hold(seq)
            return
        saved_img = None
        if rec is None and last_img is not None:
            saved_img = self._save_failed(last_img)
        row = self.build_row(snap, rec, status, entered_ms)
        if row["is_new_record"] and row["dj_power"] is not None:
            self.state.set_dj_power_from_result(
                row["song_id"], row["mode"], row["diff"], row["level"], row["dj_power"])
        # DJ POWER を読めなかったときも、スコアは出す。リザルト画面を抜けていれば、NEW RECORD の取り直し（DjClassFetcher）で
        # V-Archive から取れることがあるので、少しだけ待つ
        now_snap = self.state.record_snapshot()
        left = now_snap["seq"] != seq or not now_snap["in_result"]
        self.state.end_result_hold(seq, RESULT_HOLD_LEFT if left and row["dj_power"] is None else 0.0)
        # 履歴には今回の RATE も出るので、保留していたスコアを出してから足す
        entry = history_entry(row)
        if entry is not None:
            self.state.add_history(seq, entry)
        if self.writer is not None:
            path = self.writer.append(row)
            if path is not None:
                self._log_saved(row, path, saved_img, ocr_note)
        if self.reader is not None:
            log(f"セッションの累計: {session_summary(self.state.session())}")
        # 判定欄が出るまで待つことがあるので、プレイ記録の保存とスコアの表示を済ませてから最後に行う
        if shooter is not None and row["is_new_record"]:
            shot, shot_error = shooter.finish()
            self._save_shot(shot, shot_error, row, entered_ms)

    def _show_ocr_result(self, seq: int, snap: Dict[str, Any], rec: Dict[str, Any], status: str) -> None:
        """リザルト画面が出ていても、Overmax が認識できずに結果を届けないことがある（実ログでは 42 プレイ中 2 回）。
        そのときは OCR で読んだ結果を表示に出す。NEW RECORD なら DJ POWER も同時に切り替える"""
        song = snap["song"]
        if snap["result"] or not song or not status.startswith("ok") or rec["rate"] < MIN_VALID_RATE:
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

    def _save_shot(self, shot: Optional[Tuple[int, int, bytes]], why: str, row: Dict[str, Any],
                   entered_ms: int) -> None:
        if shot is None:
            log(f"NEW RECORD のリザルト画面は保存できませんでした（{why}）")
            return
        assert self.shot_dir is not None  # shot があるのは、shot_dir があるときだけ
        stamp = time.strftime("%Y%m%d_%H%M%S", time.localtime((entered_ms or time.time() * 1000) / 1000))
        name = "_".join(str(v) for v in (stamp, filename_part(row["title"] or ""), row["mode"], row["diff"],
                                         row["rate"]) if v)
        path = self.shot_dir / f"{name}.png"
        if atomic_write_bytes(path, encode_png(*shot)):
            log(f"NEW RECORD のリザルト画面を保存しました: {path}")
        else:
            log(f"NEW RECORD のリザルト画面を保存できませんでした: {path}")

    def _save_failed(self, img: Any) -> Optional[Path]:
        try:
            self.failed_dir.mkdir(parents=True, exist_ok=True)
            p = self.failed_dir / f"{time.strftime('%Y%m%d_%H%M%S')}.png"
            img.save(p)
            for old in sorted(self.failed_dir.glob("*.png"))[:-self.FAILED_KEEP]:
                old.unlink()
            return p
        except OSError:
            return None

    @staticmethod
    def build_row(snap: Dict[str, Any], rec: Optional[Dict[str, Any]], status: str,
                  entered_ms: int) -> Dict[str, Any]:
        song = snap["song"] or {}
        result = snap["result"] or {}
        base = snap["baseline"]
        prev_best: Optional[float] = None
        if base and base.get("key") == chart_key(song) and base.get("best_known"):
            prev_best = float(base.get("best_rate") or 0.0)  # 未プレイなら 0
        rate = rec["rate"] if rec else result.get("rate")
        is_new = (bool(result.get("is_pb")) or bool(rec and rec["new_record_band"])
                  or bool(prev_best is not None and isinstance(rate, (int, float))
                          and rate >= MIN_VALID_RATE and rate > prev_best + 1e-6))
        # Overmax の自己ベストが 0% のときは、未プレイか、80% 未満の記録しか無いかを区別できない。
        # 更新していれば画面の差（▲）から計算した値を使い、更新していなければ分からないので空欄にする
        if rec and not prev_best:
            if rec["prev_best_rate"] is not None:
                prev_best = rec["prev_best_rate"]
            elif not is_new:
                prev_best = None
        gain = round(rate - prev_best, 2) if isinstance(rate, (int, float)) and prev_best is not None else None
        judge = rec["judge"] if rec else {}
        row: Dict[str, Any] = {
            "played_at": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime((entered_ms or time.time() * 1000) / 1000)),
            "song_id": song.get("song_id"), "title": song.get("title"), "composer": song.get("composer"),
            "dlc_name": song.get("dlc_name"), "mode": song.get("mode"), "diff": song.get("diff"),
            "level": song.get("level"), "floor_name": song.get("floor_name"),
            "rate": f"{rate:.2f}" if isinstance(rate, (int, float)) else None,
            "score": rec["score"] if rec else None,
            "total_notes": rec["total_notes"] if rec else None,
            "best_combo": rec["best_combo"] if rec else None,
            "is_max_combo": bool(result.get("is_max_combo")) or bool(rec and judge.get("break") == 0),
            "is_new_record": is_new,
            "prev_best_rate": f"{prev_best:.2f}" if prev_best is not None else None,
            "rate_gain": f"{gain:.2f}" if gain is not None else None,
            "dj_power": rec["dj_power"] if rec else None,
            "dj_class_point": rec["dj_class_point"] if rec else None,
            "speed": rec["speed"] if rec else None,
            "ocr_status": status,
        }
        for name in JUDGE_COLUMNS:
            row[name] = judge.get(name)
        return row

    def _log_saved(self, row: Dict[str, Any], path: Path, saved_img: Optional[Path], ocr_note: str = "") -> None:
        parts = [f"プレイ記録: {row['title']} [{row['mode']} {row['diff']}]"]
        if row["rate"] is not None:
            parts.append(f"{row['rate']}%")
        if row["score"] is not None:
            parts.append(f"SCORE {row['score']}")
        if row["break"] is not None:
            parts.append(f"BREAK {row['break']}")
        if row["dj_power"] is not None:
            parts.append(f"DJ POWER {row['dj_power']}")
        status = row["ocr_status"] + (f"、{ocr_note}" if ocr_note else "")  # OCR の回数と時間は確認用（CSV には入れない）
        msg = " / ".join(parts) + (" NEW RECORD" if row["is_new_record"] else "") + f"（{status}）"
        if saved_img is not None:
            msg += f" 読み取り失敗時の画面: {saved_img}"
        log(msg + f" → {path.name}")
