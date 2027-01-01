"""1 回のリザルト画面の読み取り。画面を撮りながら、カウントアップ演出が終わって値が確定するまで続ける。

PlayRecorder が 1 プレイに 1 つ作り、リザルト画面にいる間、step() を next_wait() 秒ごとに呼ぶ。
OCR を使うときは OcrScan、使わないときは OvermaxScan（Overmax の結果が落ち着くのを待つだけ）。
"""

from __future__ import annotations

import time
from typing import Any, Dict, List, NamedTuple, Optional, Tuple

from ..judge import MIN_VALID_RATE
from ..ocr.capture import capture_game
from ..ocr.layout import RING_AREA, STILL_BOXES, Box, judge_panel_visible, regions_unchanged
from ..ocr.reconcile import reconcile, stable_key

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
OVERMAX_WAIT = 1.0  # OCR を使わないとき、Overmax の結果がこの秒数変わらなければ確定とみなす


class Reading(NamedTuple):
    """検証に通った読み取り結果（ocr/reconcile.py の reconcile の値）"""
    rec: Dict[str, Any]
    status: str


class OvermaxScan:
    """OCR を使わないとき。Overmax の結果が出て、しばらく変わらなければ確定とする"""

    def __init__(self) -> None:
        self._started = time.time()
        self._seen: Optional[Tuple[Any, ...]] = None
        self._seen_at = 0.0

    def step(self, result: Optional[Dict[str, Any]]) -> bool:
        seen = tuple(v for k, v in result.items() if k != "ts_ms") if result else None
        if seen != self._seen:
            self._seen, self._seen_at = seen, time.time()
            return False
        return seen is not None and time.time() - self._seen_at >= OVERMAX_WAIT

    def expired(self) -> bool:
        return time.time() - self._started > MAX_WAIT

    def next_wait(self) -> float:
        return INTERVAL


class OcrScan:
    """OCR で読むとき。

    OCR は 1 回に CPU を 1〜2 秒使うので、結果の変わらない読み取りはしない（CPU 使用率がリザルト画面で跳ね上がっていた）:
    ・判定欄が出て数字が止まる（前に撮った画面と STILL_BOXES の画素が同じになる）までは、演出の途中なので読まない
    ・前回の読み取りから、読んだ範囲の画素が変わっていなければ読み直さない。前回が検証に通っていれば、
      同じ値を 2 回続けて読めたのと同じなので確定し、通っていなければ同じ失敗になるので画面が変わるまで待つ
    ・読み直すときも、画素が変わった範囲だけを読む（read_result の prev）
    """

    def __init__(self, reader: Any, window_title: str) -> None:
        self._reader, self._window_title = reader, window_title  # reader は ocr.reader.ResultReader
        self._started = time.time()  # リザルト画面に入った時刻
        self._first_shot: Optional[float] = None  # 最初に撮った時刻
        self._prev_img: Any = None  # 前に撮った画面（数字が止まったかを見る）
        self.last_img: Any = None   # 最後に読んだ画面。読めなかったときに残す

        # 最後の読み取り
        self._reading: Optional[Dict[str, Any]] = None  # read_result の戻り値
        self._read_img: Any = None        # 読んだ画面と、変わっていないかを見る範囲
        self._read_boxes: List[Box] = []
        self._read_ok = False             # 検証に通ったか（すべての値が読めたか）
        self._settled = False             # 演出の途中を疑うところ（LATE_WAIT）が無いか
        self._status = ""                 # 状態の説明
        self._reads, self._read_at, self._first_read = 0, 0.0, 0.0  # 読んだ回数と、最後・最初に読んだ画面を撮った時刻

        # 検証に通った値（候補）。2 回続けて同じ値になったら確定
        self._candidate: Optional[Reading] = None
        self._candidate_key: Optional[Tuple[Any, ...]] = None
        self._candidate_at: Optional[float] = None  # 最初に検証に通った時刻
        self._confirmed: Optional[Reading] = None

    # ── 進める ──

    def step(self, result: Optional[Dict[str, Any]]) -> bool:
        """画面を 1 枚撮り、必要なら読む。値が確定したら True。result は Overmax から届いている結果（RATE の突き合わせに使う）"""
        shot_at = time.time()
        if self._first_shot is None:
            self._first_shot = shot_at
        try:
            img = capture_game(self._window_title)
        except Exception as e:  # noqa: BLE001
            self._status, self._candidate_key, self._read_img = f"failed:{type(e).__name__}:{e}", None, None
            return False
        if self.last_img is None:
            self.last_img = img

        if self._read_img is not None and regions_unchanged(self._read_img, img, self._read_boxes):
            if self._read_ok and self._can_confirm():
                self._confirmed = self._candidate
                return True
            need_read = False  # 読み直しても同じ結果になる
        else:
            need_read = self._worth_reading(img)
        self._prev_img = img
        return need_read and self._read(img, shot_at, (result or {}).get("rate"))

    def expired(self) -> bool:
        """もう待たないか（読めないまま時間切れか、検証に 1 回通ったあと確かめきれない）"""
        now = time.time()
        return now - self._started > MAX_WAIT or (
            self._candidate_at is not None and now - self._candidate_at > CONFIRM_WAIT)

    def next_wait(self) -> float:
        """次の step まで待つ秒数。読んだあとは CHECK_WAIT 空ける"""
        return max(INTERVAL, self._read_at + CHECK_WAIT - time.time())

    def _can_confirm(self) -> bool:
        return self._settled or time.time() - self._started >= LATE_WAIT

    def _worth_reading(self, img: Any) -> bool:
        """この画面を読む価値があるか（演出の途中や、報酬の画面などが重なっている画面は読まない）"""
        now = time.time()
        if self._first_shot is not None and now - self._first_shot < STILL_WAIT:
            return (self._prev_img is not None and regions_unchanged(self._prev_img, img, STILL_BOXES)
                    and judge_panel_visible(img))
        return judge_panel_visible(img) or (
            now - self._started < BLIND_WAIT and now - self._read_at >= BLIND_INTERVAL)

    def _read(self, img: Any, shot_at: float, overmax_rate: Optional[float]) -> bool:
        """OCR して検証する。値が確定したら True"""
        self.last_img = img
        self._reads, self._read_at, self._first_read = self._reads + 1, shot_at, self._first_read or shot_at
        self._read_img, self._read_boxes, self._read_ok = None, [], False
        try:
            reading = self._reading = self._reader.read_result(img, self._reading)
            _, self._status, rec = reconcile(reading, overmax_rate)
            self._read_boxes = self._watch_boxes(reading, self._status, rec)
            self._read_img = img
        except Exception as e:  # noqa: BLE001
            self._status, self._reading, rec = f"failed:{type(e).__name__}:{e}", None, None
        if rec is None:  # 検証に通らなかった
            self._candidate_key = None
            return False
        return self._accept(Reading(rec, self._status))

    @staticmethod
    def _watch_boxes(reading: Dict[str, Any], status: str, rec: Optional[Dict[str, Any]]) -> List[Box]:
        """次に撮った画面で、変わっていなければ読み直さなくてよい範囲"""
        if rec is None or rec["best_combo"] is None:
            # 読めなかったときは、見出しを探す範囲（光の演出で隠れることがある）が変わっても読み直す
            return reading["read_boxes"] + [RING_AREA]
        if "inferred" in status:  # リングの周りの数字から補った値がある
            return reading["read_boxes"]
        return reading["value_boxes"]  # 突き合わせは済んだので、リングの周りの数字に光る星が重なっただけなら読み直さない

    def _accept(self, reading: Reading) -> bool:
        """検証に通った値を候補にする。前回と同じ値なら確定して True"""
        rec, status = reading
        self._candidate_at = self._candidate_at or time.time()
        if rec["best_combo"] is None:
            # BEST COMBO だけ読めていない。確定せずに CONFIRM_WAIT まで読み直し、
            # それでも読めなければ BEST COMBO を空欄にして記録する
            self._candidate_key = None
            if self._candidate is None or self._candidate.rec["best_combo"] is None:
                self._candidate = reading
            return False
        self._read_ok = True
        # DJ POWER は、RATE が MIN_VALID_RATE 未満なら画面に出ない
        self._settled = status.startswith("ok") and (rec["rate"] < MIN_VALID_RATE or (
            rec["dj_power"] is not None and rec["dj_class_point"] is not None))
        key = stable_key(rec)
        if key == self._candidate_key and self._can_confirm():
            self._confirmed = reading
            return True
        self._candidate, self._candidate_key = reading, key
        return False

    # ── 結果 ──

    def best(self) -> Optional[Reading]:
        """記録に使う値。確定していなければ、検証に 1 回だけ通った値。1 回も通っていなければ None"""
        return self._confirmed or self._candidate

    def status(self) -> str:
        """CSV の ocr_status"""
        if self._confirmed is not None:
            return self._confirmed.status
        if self._candidate is not None:  # 2 回続けて同じ値は確認できなかった
            return self._candidate.status + ";single_read"
        return self._status or "failed:left_result_screen"

    def note(self) -> str:
        """読み取りの回数と時間（ログ用）"""
        now = time.time()
        still = f"数字が止まるまで {self._first_read - self._started:.1f} 秒・" if self._reads else ""
        return still + f"OCR {self._reads} 回・合計 {now - self._started:.1f} 秒"
