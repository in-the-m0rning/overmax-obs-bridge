"""共有する状態の本体（BridgeState）"""

from __future__ import annotations

import threading
import time
from typing import Any, Dict, List, Optional, Tuple

from ..djclass import DJCLASS_MODES
from ..util import log
from .chart import chart_key
from .dj_tables import DjClassTable, DjPower, DjPowerTable
from .hold import ResultHold
from .new_record import judge_new_record
from .play_history import PlayHistory
from .scene import DEFAULT_SELECT_GRACE, PLAY_CONFIRM, PLAY_SCENES, SELECT_SCENES, compute_phase, is_result
from .session import SessionTotals

PROTOCOL_ID = "overmax-ipc/1"
# 状態が変わってから、それを待っている側（wait_change）が動き出すまでの時間（秒）。1 つのイベントで続けて何度か変わる
# （曲 → 結果など）ので、途中の状態が一瞬だけ表示されないよう、まとまるのを待つ
CHANGE_SETTLE = 0.01


class BridgeState:
    """すべてのスレッドが共有する状態。

    - 読み書きは、どれもロックの中で行う。名前が _locked で終わるメソッドは、ロックを取ってから呼ぶ
    - 表示に関わる値を変えたら、ロックの中で _touch() を呼ぶ。version が増え、wait_change で待っている側が動き出す
    - 表示・出力に使う値は、必ず snapshot() から取る（保留中のスコアなど、まだ見せない値があるため）
    """

    def __init__(self, select_grace: float = DEFAULT_SELECT_GRACE) -> None:
        self._lock = threading.Lock()
        # リザルト画面に入ったこと（result_seq の変化）を PlayRecorder にすぐ知らせるための条件変数
        self._result_cond = threading.Condition(self._lock)
        # 状態が変わったこと（version の変化）を、表示・出力する側にすぐ知らせるための条件変数
        self._change_cond = threading.Condition(self._lock)
        self._now = time.monotonic
        self.version = 0
        self.updated_ms = 0
        self.web_version = ""  # 配信する HTML・CSS・JS の版（output/server.py の web_version。起動時に 1 回だけ決める）

        # 接続と画面（決め方は scene.py）
        self.select_grace = select_grace
        self.connected = False
        self.overmax_url: Optional[str] = None
        self.scene = "Unknown"  # Overmax の生の値
        # 画面認識が一瞬 Unknown になっても表示が戻らないよう、最後に認識できた画面を覚えておく
        self.display_scene = "Unknown"
        self.scene_since = self._now()
        # 見出し用の大まかな状態: select（選曲中）/ play（プレイ中）/ result / unknown
        self.phase = "unknown"

        # 楽曲
        self.song: Optional[Dict[str, Any]] = None
        # song が、Overmax に接続したときに届いた前回の曲のままか（画面をまだ認識していないので、今の曲とは限らない）
        self.song_old = False
        # 最後に見た譜面のボタン数（曲が検出されていないあいだも、DJ CLASS の表示を続けるため）
        self.last_mode: Optional[str] = None

        # リザルト
        self.result: Optional[Dict[str, Any]] = None
        self._result_from_ocr = False  # result が Overmax からではなく OCR の値か（record_ocr_result）
        # プレイ開始時点の自己ベスト（リザルトで NEW RECORD を判定する基準）
        self.baseline: Optional[Dict[str, Any]] = None
        # リザルト画面に入るたびに 1 増える番号（プレイ記録を 1 プレイにつき 1 回だけ書くための目印）
        self.result_seq = 0
        self.result_entered_ms = 0
        # NEW RECORD のリザルトから選曲画面に戻った回数と、そのリザルトのボタン数（DJ CLASS を取り直す合図）
        self.pb_return_seq = 0
        self.pb_return_mode: Optional[str] = None
        self._hold = ResultHold()

        # V-Archive の値・累計・履歴
        self._dj_class = DjClassTable()
        self._dj_power = DjPowerTable()
        self._session = SessionTotals()
        self._history = PlayHistory()

    # ── 変更の通知と読み取り ──

    def _touch(self) -> None:
        """状態が変わったことを知らせる（ロックの中で呼ぶ）"""
        self.version += 1
        self.updated_ms = int(time.time() * 1000)
        self._change_cond.notify_all()

    def wait_change(self, seen: int, timeout: float) -> bool:
        """version が seen から変わるまで最大 timeout 秒待つ。変わったら True（もう変わっていれば待たない）"""
        with self._change_cond:
            if not self._change_cond.wait_for(lambda: self.version != seen, timeout):
                return False
        time.sleep(CHANGE_SETTLE)
        return True

    def snapshot(self) -> Dict[str, Any]:
        """表示・出力に使う、今の状態のすべて（/state.json の内容）"""
        with self._lock:
            power, power_max = self._song_power_locked()
            song, result = self._hold.shown(self.song, self.result)
            return {
                "bridge": "overmax-obs-bridge",
                "protocol": PROTOCOL_ID,
                "connected": self.connected,
                "overmax_url": self.overmax_url,
                "scene": self.scene,
                "display_scene": self.display_scene,
                "phase": self.phase,
                "song": dict(song, dj_power=power, dj_power_max=power_max) if song else None,
                "result": dict(result) if result else None,
                "dj_class": self._dj_class.snapshot(self.last_mode),
                "session": self._session.snapshot(),
                "history": self._history.snapshot(
                    chart_key(self.song), self.result_seq if is_result(self.display_scene) else None),
                "web_version": self.web_version,
                "version": self.version,
                "updated_ms": self.updated_ms,
            }

    # ── 接続と画面 ──

    def set_connection(self, connected: bool, url: Optional[str]) -> None:
        with self._lock:
            if self.connected != connected or self.overmax_url != url:
                self.connected, self.overmax_url = connected, url
                self._touch()

    def set_scene(self, scene: str) -> None:
        """Overmax が認識した画面が変わった"""
        with self._lock:
            if scene == self.scene:
                return
            self.scene = scene
            self.scene_since = self._now()
            if scene != "Unknown":
                self._enter_scene_locked(scene)
            self._update_phase_locked()
            self._touch()

    def _enter_scene_locked(self, scene: str) -> None:
        """Unknown 以外の画面に入ったときの処理（リザルト画面の出入り）"""
        was_result = is_result(self.display_scene)
        if was_result and scene in SELECT_SCENES:
            # 自己ベストを更新したリザルトから戻ったら、DJ CLASS を取り直す合図を出す（リザルトを消す前に見る）
            if self.result and self.result.get("is_pb"):
                mode = self.result.get("mode")
                self.pb_return_seq += 1
                self.pb_return_mode = mode if mode in DJCLASS_MODES else self.last_mode
            # リザルトから選曲画面に戻ったら、そのプレイは終わり（同じ譜面の次のプレイに持ち越さない）
            self.result = None
            self.baseline = None
        # 起動直後にすでにリザルト画面だった場合（プレイを見ていない）は数えない
        if is_result(scene) and not was_result and self.display_scene != "Unknown":
            self.result_seq += 1
            self.result_entered_ms = int(time.time() * 1000)
            self._result_cond.notify_all()
        self.display_scene = scene
        if scene not in PLAY_SCENES:
            self.song_old = False

    def _update_phase_locked(self) -> bool:
        """phase を決め直す。変わったら True"""
        scene_for = self._now() - self.scene_since
        # プレイ中にブリッジを起動したときは、選曲画面を見ていなくても、プレイ画面が続いていれば本当のプレイとみなす
        if self.song_old and self.scene in PLAY_SCENES and scene_for >= PLAY_CONFIRM:
            self.song_old = False
        has_song = bool(self.song) and not self.song_old
        phase = compute_phase(self.scene, self.display_scene, has_song, scene_for, self.select_grace)
        if phase == self.phase:
            return False
        if phase == "play":
            # プレイが始まったら前回のリザルトを消し、そのときの自己ベストを NEW RECORD の基準にする
            self.result = None
            self.baseline = self._baseline_from_song()
        self.phase = phase
        return True

    def update_phase(self) -> None:
        """時間の経過だけで変わる phase（select_grace が有効なとき、Unknown が続いたらプレイ中）と、
        スコアの保留の時間切れを反映する。定期的に呼ぶ"""
        with self._lock:
            expired = self._hold.expired(self._now())
            if expired:
                self._hold.release()
            if self._update_phase_locked() or expired:
                self._touch()
        if expired:
            log("DJ POWER がまだ分からないので、スコアを先に表示しました")

    # ── 楽曲 ──

    def current_song(self) -> Optional[Dict[str, Any]]:
        with self._lock:
            return dict(self.song) if self.song else None

    def set_song(self, song: Dict[str, Any], old: bool = False) -> None:
        """old は、Overmax に接続したときに届いた、今の曲とは限らない曲のとき True"""
        with self._lock:
            self.song_old = old
            if chart_key(self.song) != chart_key(song):
                self.result = None  # 別の譜面に移ったらリザルト表示を消す
            mode = song.get("mode")
            if mode in DJCLASS_MODES and mode != self.last_mode:
                self.last_mode = mode
                self._touch()
            if self.song != song:
                self.song = song
                self._touch()

    def update_song(self, song_id: Any, mode: Any, diff: Any, fields: Dict[str, Any]) -> bool:
        """表示中の譜面が (song_id, mode, diff) のままなら、項目を書き換える（後から取れた楽曲情報の反映用）"""
        with self._lock:
            if not self.song or chart_key(self.song) != (song_id, mode, diff):
                return False
            new = dict(self.song, **fields)
            if new == self.song:
                return False
            self.song = new
            self._touch()
            return True

    # ── リザルト ──

    def in_result(self) -> bool:
        with self._lock:
            return is_result(self.display_scene)

    def wait_result_seq(self, seen: int, timeout: float) -> int:
        """result_seq が seen から変わる（リザルト画面に入る）まで最大 timeout 秒待ち、そのときの result_seq を返す"""
        with self._result_cond:
            self._result_cond.wait_for(lambda: self.result_seq != seen, timeout)
            return self.result_seq

    def record_snapshot(self) -> Dict[str, Any]:
        """プレイ記録用に、リザルト画面の番号と楽曲・結果・プレイ前の自己ベストをまとめて取る。
        リザルトから選曲画面に戻ると結果は消えるので、記録にはリザルト画面にいる間に取ったものを使う"""
        with self._lock:
            return {
                "seq": self.result_seq,
                "in_result": is_result(self.display_scene),
                "scene": self.scene,  # Overmax の生の値（認識が途切れていると Unknown）
                "entered_ms": self.result_entered_ms,
                "song": dict(self.song) if self.song else None,
                "result": dict(self.result) if self.result else None,
                "overmax_result": self.result is not None and not self._result_from_ocr,  # Overmax から結果が届いたか
                "baseline": dict(self.baseline) if self.baseline else None,
            }

    def record_result(self, song_id: Any, mode: Any, diff: Any, rate: Optional[float],
                      is_max_combo: bool, overmax_pb: Optional[bool]) -> Tuple[Dict[str, Any], str]:
        """Overmax から届いたリザルトを記録し、NEW RECORD かどうかを決める（new_record.py）。戻り値は (結果, 判定理由)"""
        with self._lock:
            self._result_from_ocr = False
            return self._record_result_locked(song_id, mode, diff, rate, is_max_combo, overmax_pb)

    def record_ocr_result(self, seq: int, song_id: Any, mode: Any, diff: Any, rate: float,
                          is_max_combo: bool, new_record_band: bool) -> Optional[Dict[str, Any]]:
        """Overmax から結果が届かないリザルトに、OCR で読んだ結果を入れる。入れたら結果を、入れなかったら None を返す。

        Overmax の結果が届いていれば、そちらを優先して何もしない（後から届いたときも record_result で上書きされる）。
        seq 番のリザルト画面を抜けたあとや、別の譜面に変わったあとにも入れない
        """
        with self._lock:
            if (self.result_seq != seq or not is_result(self.display_scene) or self.result is not None
                    or chart_key(self.song) != (song_id, mode, diff)):
                return None
            self._result_from_ocr = True
            return self._record_result_locked(song_id, mode, diff, rate, is_max_combo, new_record_band)[0]

    def _baseline_from_song(self) -> Optional[Dict[str, Any]]:
        """今の楽曲情報の自己ベストを、NEW RECORD の基準にする形で返す"""
        if not self.song:
            return None
        return {"key": chart_key(self.song), "best_rate": self.song.get("best_rate"),
                "best_known": bool(self.song.get("best_known"))}

    def _record_result_locked(self, song_id: Any, mode: Any, diff: Any, rate: Optional[float],
                              is_max_combo: bool, overmax_pb: Optional[bool]) -> Tuple[Dict[str, Any], str]:
        """同じリザルト画面で何度も呼ばれる。一度ついた NEW RECORD は消さない（MAX COMBO は RATE が同じあいだだけ）"""
        # Overmax の RATE は 32 ビットの小数（99.33 なら 99.33000183…）で届く。自己ベストは小数第 2 位に丸めてあるので、
        # 同じ桁にそろえてから比べる（そろえないと、自己ベストと同じ RATE でも更新したことになる）
        rate = round(rate, 2) if isinstance(rate, (int, float)) else None
        key = (song_id, mode, diff)
        prev = self.result if self.result and chart_key(self.result) == key else None
        if self.baseline is None or self.baseline.get("key") != key:
            # プレイ開始を見逃した場合は、今の楽曲情報（まだ更新前の自己ベスト）を基準にする
            cur = self._baseline_from_song()
            self.baseline = cur if cur and cur["key"] == key else {"key": key, "best_rate": None, "best_known": False}
        judged = judge_new_record(rate, self.baseline, overmax_pb, already=bool(prev and prev.get("is_pb")))
        same_rate = prev is not None and prev.get("rate") == rate
        result = {
            "song_id": song_id, "mode": mode, "diff": diff, "rate": rate,
            "is_max_combo": bool(is_max_combo) or bool(same_rate and prev and prev.get("is_max_combo")),
            "is_pb": judged.is_pb,
        }
        # 保留できるのは、リザルト画面にいて、DJ POWER が分かる見込みのある譜面だけ
        can_hold = is_result(self.display_scene) and self._dj_class.enabled and mode in DJCLASS_MODES
        if self._hold.on_result(key, prev, result, judged.decided, self.song, self.result_seq if can_hold else 0, self._now()):
            self._touch()
        changed = prev is None or any(prev.get(k) != v for k, v in result.items())
        self.result = dict(result, ts_ms=int(time.time() * 1000))
        # 自己ベストを更新したら、楽曲情報の BEST 欄も新しい値にする
        if judged.is_pb and rate is not None and self.song and chart_key(self.song) == key:
            best = self.song.get("best_rate")
            if best is None or rate > best:
                self.song = dict(self.song, best_rate=rate, is_max_combo=bool(is_max_combo))
        if changed:
            self._touch()
        return dict(self.result), judged.reason

    # ── スコアの保留（hold.py） ──

    def enable_result_hold(self) -> int:
        """NEW RECORD のスコアを DJ POWER と同時に出すようにする（PlayRecorder の OCR の準備ができたら呼ぶ）。

        戻り値は今の result_seq。このリザルトまでは PlayRecorder が読まないので保留しない
        """
        with self._lock:
            self._hold.enable(self.result_seq)
            return self.result_seq

    def end_result_hold(self, seq: int, wait: float = 0.0) -> None:
        """PlayRecorder が seq 番のリザルトを読み終えた（か諦めた）ので、保留していたスコアを出す。

        wait を渡すと、すぐには出さず、その秒数まで V-Archive から DJ POWER が取れるのを待つ
        """
        with self._lock:
            if self._hold.finish(seq, self._now() + wait if wait > 0 else None):
                self._touch()

    # ── DJ CLASS と DJ POWER（dj_tables.py） ──

    def pb_return(self) -> Tuple[int, Optional[str]]:
        """(NEW RECORD のリザルトから選曲画面に戻った回数, そのボタン数)"""
        with self._lock:
            return self.pb_return_seq, self.pb_return_mode

    def dj_class_mode(self) -> Optional[str]:
        with self._lock:
            return self.last_mode

    def set_dj_class_target(self, enabled: bool, nickname: Optional[str]) -> None:
        with self._lock:
            self._dj_class.enabled, self._dj_class.nickname = enabled, nickname
            self._touch()

    def set_dj_class_nickname(self, nickname: str) -> None:
        with self._lock:
            if self._dj_class.nickname != nickname:
                self._dj_class.nickname = nickname
                self._touch()

    def set_dj_class(self, mode: str, info: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        """V-Archive から取れた DJ CLASS を保存する。値が変わったときは変わる前の値を返す（ログ用）"""
        with self._lock:
            prev, changed = self._dj_class.set(mode, info)
            if changed or prev.get("error"):
                self._touch()
            return dict(prev) if changed else None

    def set_dj_class_error(self, mode: str, error: str) -> None:
        """取得に失敗したことだけを記録する（前回の値は消さない）"""
        with self._lock:
            if self._dj_class.set_error(mode, error):
                self._touch()

    def merge_dj_powers(self, mode: str, powers: Dict[Tuple[Any, Any], DjPower],
                        limits: Dict[Tuple[bool, Any], float]) -> None:
        """V-Archive から取れた譜面ごとの DJ POWER を反映する（渡された譜面だけを書き換える）"""
        with self._lock:
            before = self._song_power_locked()
            self._dj_power.merge(mode, powers, limits)
            if self._song_power_locked() != before:  # 表示中の譜面の値が変わったときだけ描き直す
                if self._hold.covers(chart_key(self.song)):
                    self._hold.release()  # DJ POWER が分かったので、保留していたスコアも同時に出す
                self._touch()

    def set_dj_power_from_result(self, song_id: Any, mode: Any, diff: Any, level: Any, power: float) -> bool:
        """NEW RECORD のリザルト画面から読んだ DJ POWER を反映する。V-Archive に記録が登録されるまでのあいだ、
        BEST だけが新しくなって DJ POWER が前の値のまま残るのを防ぐ。

        保留していたスコアも、ここで同時に出す（version を 1 回だけ増やし、HTML が同じ描画で切り替えるようにする）
        """
        with self._lock:
            if not self._dj_class.enabled or mode not in DJCLASS_MODES:
                return False
            if not self._dj_power.raise_to(song_id, mode, diff, level, power):
                return False
            if self._hold.covers((song_id, mode, diff)):
                self._hold.release()
            self._touch()
            return True

    def _song_power_locked(self) -> DjPower:
        """表示中の譜面の (DJ POWER, 最大値)"""
        s = self.song
        return self._dj_power.get(s.get("song_id"), s.get("mode"), s.get("diff"), s.get("level")) if s else (None, None)

    # ── セッションの累計（session.py）とプレイ履歴（play_history.py） ──

    def enable_session(self) -> None:
        """判定数を累計できるようになった（PlayRecorder の OCR の準備ができたら呼ぶ）"""
        with self._lock:
            self._session.enabled = True
            self._touch()

    def add_session_play(self, judge: Optional[Dict[str, int]]) -> None:
        """1 プレイ分の判定数をセッションの累計に足す。None なら、読み取れなかったプレイとして数だけ数える"""
        with self._lock:
            self._session.add(judge)
            self._touch()

    def session(self) -> Dict[str, Any]:
        with self._lock:
            return self._session.snapshot()

    def load_history(self, entries: List[Dict[str, Any]]) -> None:
        """CSV にある過去のプレイを、譜面ごとの履歴に入れる（起動時に 1 回だけ呼ぶ）"""
        with self._lock:
            self._history.load(entries)
            self._touch()

    def add_history(self, seq: int, entry: Dict[str, Any]) -> None:
        """seq 番のリザルトのプレイを履歴に足す"""
        with self._lock:
            self._history.add(seq, entry)
            self._touch()
