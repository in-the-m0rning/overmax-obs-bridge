"""NEW RECORD のスコアの保留。

スコアは Overmax からすぐ届くが、譜面の DJ POWER は OCR で読むので数秒遅れて分かる。別々に切り替わらないよう、
DJ POWER が分かるまでスコアを見せずに待つ（OCR と V-Archive の設定があるとき）。
保留中も BridgeState の song・result には新しい値が入っていて（判定やプレイ記録に要るため）、表示する値だけを shown() で前のままにする。
"""

from __future__ import annotations

from typing import Any, Dict, NamedTuple, Optional, Tuple

from .chart import ChartKey, chart_key

RESULT_HOLD_MAX = 10.0   # この秒数を過ぎたら、DJ POWER を待たずにスコアを出す
RESULT_HOLD_LEFT = 5.0   # DJ POWER を読めないままリザルト画面を抜けたとき、V-Archive から取れるのを待つ秒数

Fields = Optional[Dict[str, Any]]


class Held(NamedTuple):
    seq: int              # リザルトの番号（BridgeState.result_seq）
    key: ChartKey
    until: float          # 時間切れの時刻
    best: Dict[str, Any]  # 更新する前の自己ベスト
    result: Fields        # もう出していた結果（NEW RECORD と分かる前のもの）。無ければ None


class ResultHold:
    """必ず BridgeState のロックの中で使う"""

    def __init__(self) -> None:
        self.enabled = False  # PlayRecorder の OCR の準備ができているか
        self._held: Optional[Held] = None
        self._done_seq = 0  # 出し終えたリザルトの番号。同じ結果は何度も届くので、これ以前のリザルトではもう保留しない

    def enable(self, seq: int) -> None:
        """保留を始められるようにする。今のリザルト（seq）までは PlayRecorder が読まないので保留しない"""
        self.enabled = True
        self._done_seq = seq

    def covers(self, key: Optional[ChartKey]) -> bool:
        """この譜面のスコアを保留しているか"""
        return self._held is not None and self._held.key == key

    def expired(self, now: float) -> bool:
        return self._held is not None and now >= self._held.until

    def release(self) -> None:
        """保留をやめて、スコアを出す"""
        if self._held is not None:
            self._done_seq = max(self._done_seq, self._held.seq)
            self._held = None

    def finish(self, seq: int, until: Optional[float] = None) -> bool:
        """seq 番のリザルトを読み終えた。保留をやめたら True。until を渡すと、その時刻まで待ってからやめる"""
        self._done_seq = max(self._done_seq, seq)
        if self._held is None or self._held.seq > seq:
            return False
        if until is not None:
            self._held = self._held._replace(until=min(self._held.until, until))
            return False
        self.release()
        return True

    def on_result(self, key: ChartKey, prev: Fields, result: Dict[str, Any], decided: bool,
                  song: Fields, seq: int, now: float) -> bool:
        """リザルトが届いたときに、保留するか決める（自己ベストを書き換える前に呼ぶ）。保留していたのをやめたら True。

        保留するのは NEW RECORD のときと、NEW RECORD かどうかがまだ分からない（decided が False の）とき。先に出すと、あとで隠すことになるため。
        記録を更新していないプレイでは DJ POWER は変わらないので、待たずに出す。
        prev は前に届いた同じ譜面の結果、song は今の楽曲情報、seq はリザルトの番号（保留できない画面・譜面なら 0 を渡す）
        """
        if not result["is_pb"] and decided:
            held = self.covers(key)
            if held:
                self._held = None
            return held
        already_shown = not result["is_pb"] and prev is not None
        if self.covers(key) or already_shown or not self.enabled or seq <= self._done_seq:
            return False
        best = {k: song.get(k) for k in ("best_rate", "is_max_combo")} if song and chart_key(song) == key else {}
        # もう出していた結果は、同じ RATE ならそのまま出しておく
        shown = prev if prev and prev.get("rate") == result["rate"] else None
        self._held = Held(seq, key, now + RESULT_HOLD_MAX, best, shown)
        return False

    def shown(self, song: Fields, result: Fields) -> Tuple[Fields, Fields]:
        """表示する (楽曲情報, 結果)。保留中の譜面では、自己ベストと結果を更新する前のものにする"""
        held = self._held
        if held is not None:
            if song and chart_key(song) == held.key:
                song = dict(song, **held.best)
            if result and chart_key(result) == held.key:
                result = held.result
        return song, result
