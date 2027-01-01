"""NEW RECORD のリザルト画面のスクリーンショット"""

from __future__ import annotations

import re
import threading
import time
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

from ..ocr.capture import encode_png, game_is_foreground, grab_game
from ..ocr.layout import band_is_new_record_bgra, judge_panel_level_bgra
from ..state import BridgeState
from ..util import atomic_write_bytes, log
from .row import local_time

Shot = Tuple[int, int, bytes]  # grab_game の画像（幅, 高さ, BGRA の画素）


def filename_part(text: str, limit: int = 80) -> str:
    """ファイル名に使えない文字（\\ / : * ? " < > | と制御文字）を _ にして、長すぎる分を切る"""
    return re.sub(r'[\\/:*?"<>|\x00-\x1f]', "_", text).strip()[:limit].strip()


def save_shot(folder: Path, shot: Optional[Shot], why: str, row: Dict[str, Any], entered_ms: int) -> None:
    """撮った画面を「日時_曲名_ボタン数_難易度_RATE.png」で保存する。shot が None なら、why（撮れなかった理由）をログに出す"""
    if shot is None:
        log(f"NEW RECORD のリザルト画面は保存できませんでした（{why}）")
        return
    stamp = time.strftime("%Y%m%d_%H%M%S", local_time(entered_ms))
    parts = (stamp, filename_part(row["title"] or ""), row["mode"], row["diff"], row["rate"])
    path = folder / ("_".join(str(v) for v in parts if v) + ".png")
    if atomic_write_bytes(path, encode_png(*shot)):
        log(f"NEW RECORD のリザルト画面を保存しました: {path}")
    else:
        log(f"NEW RECORD のリザルト画面を保存できませんでした: {path}")


class ResultShooter:
    """リザルト画面に入った直後から、ゲーム画面を INTERVAL 秒ごとに撮り続けるスレッド（1 プレイに 1 つ）。

    OCR は数字が止まるのを待って読むので、終わるまで数秒かかる。そのため、読み終わってから撮ると、すぐにリザルト画面を抜けたときに撮れない。
    そこで撮るのは OCR と切り離して先に始め、撮った画面に点数（_score_shot）をつけて、点数の一番高い画面を残す
    （同じ点数なら新しい方）: 判定欄（JUDGEMENT DETAILS）まで出そろった画面 → NEW RECORD の帯だけ写っている画面 → それ以外。
    判定欄は帯より 2〜3 秒遅れて出るので、帯だけで選ぶと判定欄の無い画面になることがある。
    抜ける直前（Overmax の認識が切り替わる前）の暗転途中の画面も、点数が低くなるので避けられる"""

    INTERVAL = 0.2
    MAX_WAIT = 60.0  # これを過ぎたら撮るのをやめる（それまでに撮れた画面は使う）。報酬の画面が重なっている時間も待てるよう長くする
    FULL_SCORE = 2.0  # 判定欄まで出そろっていて、暗転もしていない画面の点数
    FULL_SHOTS = 5    # FULL_SCORE の画面がこの枚数撮れたら、撮るのをやめてよい（出た直後は表示の演出の途中かもしれないので）

    def __init__(self, state: BridgeState, seq: int, window_title: str) -> None:
        self.state, self.seq, self.window_title = state, seq, window_title
        self._done = threading.Event()
        self._settled = threading.Event()  # FULL_SCORE の画面が FULL_SHOTS 枚撮れたか、撮るのをやめた
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._shot: Optional[Shot] = None
        self._score = 0.0  # _shot の点数
        self._error = ""

    def start(self) -> "ResultShooter":
        self._thread.start()
        return self

    @staticmethod
    def _score_shot(img: Shot) -> float:
        """判定欄が出そろっていれば 1 + 画面の明るさ（暗転していなければ FULL_SCORE）、NEW RECORD の帯だけなら 1、
        どちらも写っていなければ 0"""
        level = judge_panel_level_bgra(*img)
        if level > 0:
            return 1.0 + level
        return 1.0 if band_is_new_record_bgra(*img) else 0.0

    def _run(self) -> None:
        try:
            self._shoot()
        finally:
            self._settled.set()

    def _shoot(self) -> None:
        started, full = time.time(), 0
        while not self._done.is_set() and time.time() - started < self.MAX_WAIT:
            snap = self.state.record_snapshot()
            if snap["seq"] != self.seq or not snap["in_result"]:
                return  # リザルト画面を抜けた。それまでに撮れた画面を使う
            # Overmax の認識は、リザルト画面が出ていてもよく Unknown に途切れる（判定欄が出る前に途切れ、そのまま戻らないこともある）。
            # その間も撮るが、ゲームが前面でないときは他のウィンドウが写り込むので撮らない
            if snap["scene"].startswith("Result") or game_is_foreground(self.window_title):
                try:
                    img = grab_game(self.window_title)
                    score = self._score_shot(img)
                except Exception as e:  # noqa: BLE001
                    self._error = f"撮影に失敗しました: {e!r}"
                else:
                    # 帯も判定欄も写っていない画面は、暗転などを残さないよう、撮った後も生の scene が Result のときだけ使う
                    if score >= self._score and (
                            score > 0 or self.state.record_snapshot()["scene"].startswith("Result")):
                        self._shot, self._score = img, score
                        if score >= self.FULL_SCORE:
                            full += 1
                            if full >= self.FULL_SHOTS:
                                self._settled.set()
            self._done.wait(self.INTERVAL)

    def stop(self) -> None:
        """撮るのをやめる"""
        self._done.set()

    def finish(self) -> Tuple[Optional[Shot], str]:
        """保存に使う画面を返し、撮るのをやめる。戻り値は (grab_game の画像, 撮れなかった理由)。
        判定欄まで出そろった画面がまだ撮れていなければ（報酬の画面が重なっているなど）、撮れるか、リザルト画面を抜けるか、
        MAX_WAIT を過ぎるまで待つ"""
        self._settled.wait(self.MAX_WAIT)
        self.stop()
        self._thread.join(2.0)
        if self._shot is not None:
            return self._shot, ""
        return None, self._error or "リザルト画面を認識している間に撮れませんでした"
