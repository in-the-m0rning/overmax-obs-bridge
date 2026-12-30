"""ブリッジ全体で共有する状態（画面・楽曲・リザルト・DJ CLASS・セッションの累計）"""

from __future__ import annotations

import threading
import time
from typing import Any, Dict, List, Optional, Tuple

from .djclass import DJCLASS_MODES, dj_class_tier
from .judge import JUDGE_COLUMNS, JUDGE_WEIGHTS, floor_percent
from .util import log

PROTOCOL_ID = "overmax-ipc/1"
# 状態が変わってから、それを待っている側（wait_change）が動き出すまでの時間（秒）。1 つのイベントで続けて何度か変わる
# （曲 → 結果など）ので、途中の状態が一瞬だけ表示されないよう、まとまるのを待つ
CHANGE_SETTLE = 0.01
CHART_KEYS = ("song_id", "mode", "diff")
SELECT_SCENES = ("Freestyle", "Online", "OpenMatch", "LadderMatch")
PLAY_SCENES = ("Gameplay", "Paused")
# 選曲画面から Unknown がこの秒数続いたらプレイ中とみなす（プレイ画面を認識できない環境向け。0 でしない）。
# Overmax はゲームのウィンドウが非アクティブになると Unknown を送ってキャプチャを止めるので、有効にすると、
# 選曲画面のまま OBS やブラウザを操作しているだけでプレイ中になってしまう。そのため既定では使わない
DEFAULT_SELECT_GRACE = 0.0
# 前回の曲しか分からないとき（BridgeState.song_old）は、プレイ画面がこの秒数続いたら本当のプレイとみなす
# （ゲームの起動中の画面を Gameplay と誤認識するのは、実ログでは 2 秒だけ）
PLAY_CONFIRM = 5.0
# NEW RECORD のスコアは、譜面の DJ POWER が分かるまで見せずに待ち、同時に表示する（OCR と V-Archive の設定があるとき）。
# DJ POWER は OCR で読むので、Overmax から届くスコアより数秒遅れて分かるため
RESULT_HOLD_MAX = 10.0   # この秒数を過ぎたら、DJ POWER を待たずにスコアを出す
RESULT_HOLD_LEFT = 5.0   # DJ POWER を読めないままリザルト画面を抜けたとき、V-Archive から取れるのを待つ秒数

# /state.json に入れるプレイ履歴の件数（パネルの一覧に出すのは、欄に入る分だけ）
HISTORY_SESSION_MAX = 10  # このセッションの分
HISTORY_CHART_MAX = 20    # 表示中の譜面の分（パネルは RATE の推移のグラフにすべて使う）


# 譜面 1 つ分の (DJ POWER, その譜面の最大値)。分からない値は None
DjPower = Tuple[Optional[float], Optional[float]]


def chart_key(d: Optional[Dict[str, Any]]) -> Optional[Tuple[Any, ...]]:
    return tuple(d.get(k) for k in CHART_KEYS) if d else None


class BridgeState:
    def __init__(self, select_grace: float = DEFAULT_SELECT_GRACE) -> None:
        self._lock = threading.Lock()
        # リザルト画面に入ったこと（result_seq の変化）を PlayRecorder にすぐ知らせるための条件変数
        self._result_cond = threading.Condition(self._lock)
        # 状態が変わったこと（version の変化）を、表示・出力する側にすぐ知らせるための条件変数
        self._change_cond = threading.Condition(self._lock)
        self._now = time.monotonic  # テストで差し替えられるように
        self.select_grace = select_grace
        self.connected = False
        self.overmax_url: Optional[str] = None
        self.scene = "Unknown"
        # 画面認識が一瞬 Unknown になっても表示が戻らないよう、最後に認識できた画面を覚えておく
        self.display_scene = "Unknown"
        self.scene_since = self._now()
        # 見出し用の大まかな状態: select（選曲中）/ play（プレイ中）/ result / unknown
        self.phase = "unknown"
        self.song: Optional[Dict[str, Any]] = None
        # song が、Overmax に接続したときに届いた前回の曲のままか（画面をまだ認識していないので、今の曲とは限らない）
        self.song_old = False
        self.result: Optional[Dict[str, Any]] = None
        self._result_from_ocr = False  # result が Overmax からではなく OCR の値か（record_ocr_result）
        # プレイ開始時点の自己ベスト（リザルトで NEW RECORD を判定する基準）
        self.baseline: Optional[Dict[str, Any]] = None
        # リザルト画面に入るたびに 1 増える番号（プレイ記録を 1 プレイにつき 1 回だけ書くための目印）
        self.result_seq = 0
        self.result_entered_ms = 0
        # NEW RECORD のスコアを DJ POWER と同時に出すための保留（_update_hold_locked）。保留中も song・result には
        # 新しい値を入れておき、snapshot() で見せる値だけを前のままにする（判定やプレイ記録には新しい値が要るため）
        self.hold_enabled = False
        self._hold: Optional[Dict[str, Any]] = None
        self._hold_done_seq = 0  # PlayRecorder が読み終えた（か諦めた）リザルトの番号。これ以前のリザルトでは保留しない
        # NEW RECORD のリザルトから選曲画面に戻った回数と、そのリザルトのボタン数（DJ CLASS を取り直す合図）
        self.pb_return_seq = 0
        self.pb_return_mode: Optional[str] = None
        # DJ CLASS（V-Archive）。ボタン数（"4B" など）ごとに持つ。enabled はニックネームかトークンが設定されているとき
        self.dj_class_enabled = False
        self.dj_class_nickname: Optional[str] = None
        self.dj_class: Dict[str, Dict[str, Any]] = {}
        # 譜面ごとの DJ POWER（V-Archive）。ボタン数 → {(song_id, 難易度): (DJ POWER, その譜面の最大値)}
        self.dj_powers: Dict[str, Dict[Tuple[Any, Any], DjPower]] = {}
        # レベルごとの DJ POWER の最大値。(SC か, レベル) → 最大値。V-Archive はプレイした譜面しか返さないので、
        # 取れた記録から集めておき、記録の無い譜面の最大値に使う（最大値は SC かどうかとレベルだけで決まる）
        self.dj_power_limits: Dict[Tuple[bool, Any], float] = {}
        # 最後に見た譜面のボタン数（曲が検出されていないあいだも、DJ CLASS の表示を続けるため）
        self.last_mode: Optional[str] = None
        # セッション（ブリッジを起動してから終了するまで）の判定数の累計。PlayRecorder が OCR で読んだ値を足していく
        self.session_enabled = False  # OCR の準備ができているか（できていなければ判定数が分からない）
        self.session_started_ms = int(time.time() * 1000)
        self.session_plays = 0   # 累計に入れたプレイの数
        self.session_missed = 0  # リザルト画面を読み取れず、累計に入っていないプレイの数
        self.session_judge: Dict[str, int] = {name: 0 for name in JUDGE_COLUMNS}
        # プレイ履歴（record/history.py の history_entry の値。どちらも古い順）
        self.session_history: List[Dict[str, Any]] = []  # このセッションの分
        self.chart_history: Dict[Tuple[Any, ...], List[Dict[str, Any]]] = {}  # 譜面ごと。CSV にある過去の分も含む
        self._last_play_seq = 0  # session_history の最後のプレイの、リザルトの番号（result_seq）
        self.web_version = ""  # 配信する HTML・CSS・JS の版（output/server.py の web_version。起動時に 1 回だけ決める）
        self.version = 0
        self.updated_ms = 0

    def _touch(self) -> None:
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

    def set_connection(self, connected: bool, url: Optional[str]) -> None:
        with self._lock:
            if self.connected != connected or self.overmax_url != url:
                self.connected, self.overmax_url = connected, url
                self._touch()

    def _baseline_from_song(self) -> Optional[Dict[str, Any]]:
        if not self.song:
            return None
        return {"key": chart_key(self.song), "best_rate": self.song.get("best_rate"),
                "best_known": bool(self.song.get("best_known"))}

    def set_scene(self, scene: str) -> None:
        with self._lock:
            if scene != self.scene:
                self.scene = scene
                self.scene_since = self._now()
                if scene != "Unknown":
                    if scene in SELECT_SCENES and self.display_scene.startswith("Result"):
                        # 自己ベストを更新したリザルトから戻ったら、DJ CLASS を取り直す合図を出す（リザルトを消す前に見る）
                        if self.result and self.result.get("is_pb"):
                            self.pb_return_seq += 1
                            mode = self.result.get("mode")
                            self.pb_return_mode = mode if mode in DJCLASS_MODES else self.last_mode
                        # リザルトから選曲画面に戻ったら、そのプレイは終わり（同じ譜面の次のプレイに持ち越さない）
                        self.result = None
                        self.baseline = None
                    # 起動直後にすでにリザルト画面だった場合（プレイを見ていない）は数えない
                    if (scene.startswith("Result") and not self.display_scene.startswith("Result")
                            and self.display_scene != "Unknown"):
                        self.result_seq += 1
                        self.result_entered_ms = int(time.time() * 1000)
                        self._result_cond.notify_all()
                    self.display_scene = scene
                    if scene not in PLAY_SCENES:
                        self.song_old = False
                self._update_phase_locked()
                self._touch()

    def _compute_phase(self) -> str:
        if self.display_scene.startswith("Result"):
            return "result"
        if self.scene in SELECT_SCENES:
            return "select"
        # Overmax はゲームの起動中の画面を 2 秒ほど Gameplay と誤認識することがあり（実ログで 3 回）、最後に認識できた画面を保つので、
        # 選曲画面に入るまでプレイ中の表示が続いてしまう。曲が届いていなければ、プレイ中とみなさない（実際のプレイでは必ず先に届いている）。
        # 接続したときに届いた前回の曲しか無いときも同じ
        playing = "play" if self.song and not self.song_old else "unknown"
        if self.scene in PLAY_SCENES:
            return playing
        # Unknown: ゲームのウィンドウが非アクティブなだけのことが多いので、最後に認識できた画面のままとみなす。
        # select_grace が 0 より大きいときだけ、選曲画面から一定時間続いたらプレイ中とみなす
        if self.display_scene in SELECT_SCENES:
            if self.select_grace > 0 and self._now() - self.scene_since >= self.select_grace:
                return "play"
            return "select"
        if self.display_scene in PLAY_SCENES:
            return playing
        return "unknown"

    def _update_phase_locked(self) -> bool:
        # プレイ中にブリッジを起動したときは、選曲画面を見ていなくても、プレイ画面が続いていれば本当のプレイとみなす
        if self.song_old and self.scene in PLAY_SCENES and self._now() - self.scene_since >= PLAY_CONFIRM:
            self.song_old = False
        phase = self._compute_phase()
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
            expired = self._hold is not None and self._now() >= self._hold["until"]
            if expired:
                self._release_hold_locked()
            if self._update_phase_locked() or expired:
                self._touch()
        if expired:
            log("DJ POWER がまだ分からないので、スコアを先に表示しました")

    def enable_result_hold(self) -> int:
        """NEW RECORD のスコアを DJ POWER と同時に出すようにする（PlayRecorder の OCR の準備ができたら呼ぶ）。

        戻り値は今の result_seq。このリザルトまでは PlayRecorder が読まないので保留しない
        """
        with self._lock:
            self.hold_enabled = True
            self._hold_done_seq = self.result_seq
            return self.result_seq

    def end_result_hold(self, seq: int, wait: float = 0.0) -> None:
        """PlayRecorder が seq 番のリザルトを読み終えた（か諦めた）ので、保留していたスコアを出す。

        wait を渡すと、すぐには出さず、その秒数まで V-Archive から DJ POWER が取れるのを待つ
        """
        with self._lock:
            self._hold_done_seq = max(self._hold_done_seq, seq)
            if self._hold is None or self._hold["seq"] > seq:
                return
            if wait > 0:
                self._hold["until"] = min(self._hold["until"], self._now() + wait)
            else:
                self._release_hold_locked()
                self._touch()

    def enable_session(self) -> None:
        """判定数を累計できるようになった（PlayRecorder の OCR の準備ができたら呼ぶ）"""
        with self._lock:
            self.session_enabled = True
            self._touch()

    def add_session_play(self, judge: Optional[Dict[str, int]]) -> None:
        """1 プレイ分の判定数をセッションの累計に足す。None なら、読み取れなかったプレイとして数だけ数える"""
        with self._lock:
            if judge is None:
                self.session_missed += 1
            else:
                self.session_plays += 1
                for name in JUDGE_COLUMNS:
                    self.session_judge[name] += judge[name]
            self._touch()

    def _session_locked(self) -> Dict[str, Any]:
        judge = dict(self.session_judge)
        total = sum(judge.values())
        return {
            "enabled": self.session_enabled,
            "started_ms": self.session_started_ms,
            "plays": self.session_plays,
            "missed": self.session_missed,
            "total_notes": total,
            "hit_notes": total - judge["break"],  # 叩けたノート（BREAK を除く）
            "rate": floor_percent(sum(JUDGE_WEIGHTS[name] * n for name, n in judge.items()), total * 100),
            "judge": judge,
            "judge_percent": {name: floor_percent(n, total) for name, n in judge.items()},
        }

    def load_history(self, entries: List[Dict[str, Any]]) -> None:
        """CSV にある過去のプレイを、譜面ごとの履歴に入れる（起動時に 1 回だけ呼ぶ）"""
        with self._lock:
            for entry in sorted(entries, key=lambda e: e["played_ms"]):  # Excel で並べ替えられていても、古い順にそろえる
                self.chart_history.setdefault(chart_key(entry) or (), []).append(entry)
            self._touch()

    def add_history(self, seq: int, entry: Dict[str, Any]) -> None:
        """seq 番のリザルトのプレイを履歴に足す"""
        with self._lock:
            self.session_history.append(entry)
            self.chart_history.setdefault(chart_key(entry) or (), []).append(entry)
            self._last_play_seq = seq
            self._touch()

    def _history_locked(self) -> Dict[str, Any]:
        # 今のリザルト画面のプレイには current をつける（パネルが色を変える）
        current = self.session_history[-1] if (
            self.session_history and self.display_scene.startswith("Result")
            and self._last_play_seq == self.result_seq) else None
        chart = self.chart_history.get(chart_key(self.song) or (), [])
        return {
            "session": [dict(e) for e in self.session_history[-HISTORY_SESSION_MAX:]],  # 古い順
            "chart": [dict(e, current=e is current) for e in reversed(chart[-HISTORY_CHART_MAX:])],  # 新しい順
        }

    def session(self) -> Dict[str, Any]:
        with self._lock:
            return self._session_locked()

    def _release_hold_locked(self) -> None:
        """保留をやめる。同じ結果はリザルト画面にいる間に何度も届くので、このリザルトではもう保留しない"""
        if self._hold is not None:
            self._hold_done_seq = max(self._hold_done_seq, self._hold["seq"])
            self._hold = None

    def _update_hold_locked(self, key: Tuple[Any, ...], prev: Optional[Dict[str, Any]],
                            result: Dict[str, Any], decided: bool) -> None:
        """リザルトが届いたときに、スコアを保留するか決める（自己ベストを書き換える前に呼ぶ）。

        保留するのは NEW RECORD のときと、NEW RECORD かどうかがまだ分からないとき（先に出すと、あとで隠すことになるため）。
        記録を更新していないプレイでは DJ POWER は変わらないので、待たずに出す
        """
        if not result["is_pb"] and decided:
            if self._hold is not None and self._hold["key"] == key:
                self._hold = None
                self._touch()
            return
        if self._hold is not None and self._hold["key"] == key:
            return
        if not result["is_pb"] and prev is not None:
            return  # もう出している
        if (not self.hold_enabled or not self.dj_class_enabled or key[1] not in DJCLASS_MODES
                or not self.display_scene.startswith("Result") or self.result_seq <= self._hold_done_seq):
            return
        best = {k: self.song.get(k) for k in ("best_rate", "is_max_combo")} if (
            self.song and chart_key(self.song) == key) else {}
        self._hold = {
            "seq": self.result_seq, "key": key, "until": self._now() + RESULT_HOLD_MAX,
            "best": best,  # 更新する前の自己ベスト
            # もう出していた結果（NEW RECORD と分かる前のもの）は、同じ RATE ならそのまま出しておく
            "result": prev if prev and prev.get("rate") == result["rate"] else None,
        }

    def _shown_locked(self) -> Tuple[Optional[Dict[str, Any]], Optional[Dict[str, Any]]]:
        """表示する (楽曲情報, 結果)。保留中の譜面では、自己ベストと結果を更新する前のものにする"""
        song, result, hold = self.song, self.result, self._hold
        if hold is not None:
            if song and chart_key(song) == hold["key"]:
                song = dict(song, **hold["best"])
            if result and chart_key(result) == hold["key"]:
                result = hold["result"]
        return song, result

    def pb_return(self) -> Tuple[int, Optional[str]]:
        """(NEW RECORD のリザルトから選曲画面に戻った回数, そのボタン数)"""
        with self._lock:
            return self.pb_return_seq, self.pb_return_mode

    def in_result(self) -> bool:
        with self._lock:
            return self.display_scene.startswith("Result")

    def wait_result_seq(self, seen: int, timeout: float) -> int:
        """result_seq が seen から変わる（リザルト画面に入る）まで最大 timeout 秒待ち、そのときの result_seq を返す"""
        with self._result_cond:
            self._result_cond.wait_for(lambda: self.result_seq != seen, timeout)
            return self.result_seq

    def record_snapshot(self) -> Dict[str, Any]:
        """プレイ記録用に、リザルト画面の番号と楽曲・結果・プレイ前の自己ベストをまとめて取る"""
        with self._lock:
            return {
                "seq": self.result_seq,
                "in_result": self.display_scene.startswith("Result"),
                "scene": self.scene,  # Overmax の生の値（認識が途切れていると Unknown）
                "entered_ms": self.result_entered_ms,
                "song": dict(self.song) if self.song else None,
                "result": dict(self.result) if self.result else None,
                "overmax_result": self.result is not None and not self._result_from_ocr,  # Overmax から結果が届いたか
                "baseline": dict(self.baseline) if self.baseline else None,
            }

    def record_result(self, song_id: Any, mode: Any, diff: Any, rate: Optional[float],
                      is_max_combo: bool, overmax_pb: Optional[bool]) -> Tuple[Dict[str, Any], str]:
        """リザルトを記録し、NEW RECORD かどうかを決める。戻り値は (結果, 判定理由)。

        Overmax の判定（is_pb）に加えて、プレイ開始時点の自己ベストと比べてブリッジ側でも判定する。
        どちらかが更新と判断すれば NEW RECORD。同じリザルト画面の中では一度ついた NEW RECORD を消さない。
        """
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
            if (self.result_seq != seq or not self.display_scene.startswith("Result") or self.result is not None
                    or chart_key(self.song) != (song_id, mode, diff)):
                return None
            self._result_from_ocr = True
            return self._record_result_locked(song_id, mode, diff, rate, is_max_combo, new_record_band)[0]

    def _record_result_locked(self, song_id: Any, mode: Any, diff: Any, rate: Optional[float],
                              is_max_combo: bool, overmax_pb: Optional[bool]) -> Tuple[Dict[str, Any], str]:
        # Overmax の RATE は 32 ビットの小数（99.33 なら 99.33000183…）で届く。自己ベストは小数第 2 位に丸めてあるので、
        # 同じ桁にそろえてから比べる（そろえないと、自己ベストと同じ RATE でも更新したことになる）
        if isinstance(rate, (int, float)):
            rate = round(rate, 2)
        key = (song_id, mode, diff)
        prev = self.result if self.result and chart_key(self.result) == key else None
        if self.baseline is None or self.baseline.get("key") != key:
            # プレイ開始を見逃した場合は、今の楽曲情報（まだ更新前の自己ベスト）を基準にする
            cur = self._baseline_from_song()
            self.baseline = cur if cur and cur["key"] == key else {"key": key, "best_rate": None, "best_known": False}
        base = self.baseline
        local_pb: Optional[bool] = None
        if base["best_known"] and isinstance(rate, (int, float)):
            local_pb = rate > (base["best_rate"] or 0.0) + 1e-6
        is_pb = bool(overmax_pb) or bool(local_pb) or bool(prev and prev.get("is_pb"))
        if overmax_pb:
            reason = "Overmax の判定"
        elif local_pb:
            b = base["best_rate"]
            reason = f"前回ベスト {b:.2f}% から更新" if isinstance(b, (int, float)) else "初クリア"
        elif prev and prev.get("is_pb"):
            reason = "同じリザルト画面で更新済み"
        elif local_pb is None and overmax_pb is None:
            reason = "判定材料なし（プレイ前の自己ベスト不明）"
        else:
            reason = "更新なし"
        result = {
            "song_id": song_id, "mode": mode, "diff": diff,
            "rate": rate if isinstance(rate, (int, float)) else None,
            "is_max_combo": bool(is_max_combo) or bool(prev and prev.get("is_max_combo")
                                                      and prev.get("rate") == rate),
            "is_pb": is_pb,
            "ts_ms": int(time.time() * 1000),
        }
        self._update_hold_locked(key, prev, result, local_pb is not None or overmax_pb is not None)
        changed = {k: v for k, v in result.items() if k != "ts_ms"} != \
            ({k: v for k, v in prev.items() if k != "ts_ms"} if prev else None)
        self.result = result
        # 自己ベストを更新したら、楽曲情報の BEST 欄も新しい値にする
        if is_pb and self.song and chart_key(self.song) == key and isinstance(rate, (int, float)):
            best = self.song.get("best_rate")
            if best is None or rate > best:
                self.song = dict(self.song, best_rate=rate, is_max_combo=bool(is_max_combo))
        if changed:
            self._touch()
        return dict(result), reason

    def current_song(self) -> Optional[Dict[str, Any]]:
        with self._lock:
            return dict(self.song) if self.song else None

    def set_song(self, song: Dict[str, Any], old: bool = False) -> None:
        """old は、Overmax に接続したときに届いた、今の曲とは限らない曲のとき True"""
        with self._lock:
            self.song_old = old
            prev = self.song
            same_chart = prev is not None and all(
                prev.get(k) == song.get(k) for k in ("song_id", "mode", "diff")
            )
            if not same_chart:
                self.result = None  # 別の譜面に移ったらリザルト表示を消す
            mode = song.get("mode")
            if mode in DJCLASS_MODES and mode != self.last_mode:
                self.last_mode = mode
                self._touch()
            if prev != song:
                self.song = song
                self._touch()

    def update_song(self, song_id: Any, mode: Any, diff: Any, fields: Dict[str, Any]) -> bool:
        """表示中の譜面が (song_id, mode, diff) のままなら、項目を書き換える（後から取れた楽曲情報の反映用）"""
        with self._lock:
            cur = self.song
            if not cur or (cur.get("song_id"), cur.get("mode"), cur.get("diff")) != (song_id, mode, diff):
                return False
            new = dict(cur, **fields)
            if new == cur:
                return False
            self.song = new
            self._touch()
            return True

    def set_result(self, result: Dict[str, Any]) -> None:
        with self._lock:
            self.result = result
            self._touch()

    def set_dj_class_target(self, enabled: bool, nickname: Optional[str]) -> None:
        with self._lock:
            self.dj_class_enabled, self.dj_class_nickname = enabled, nickname
            self._touch()

    def set_dj_class_nickname(self, nickname: str) -> None:
        with self._lock:
            if self.dj_class_nickname != nickname:
                self.dj_class_nickname = nickname
                self._touch()

    def dj_class_mode(self) -> Optional[str]:
        with self._lock:
            return self.last_mode

    DJ_CLASS_FIELDS = ("dj_class", "power_sum", "power_conversion", "max_power", "no_data")

    def set_dj_class(self, mode: str, info: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        """V-Archive から取れた DJ CLASS を保存する。値が変わったときは変わる前の値を返す（ログ用）。

        すでに値を知っていたボタンで値が変わったら changed_ms と変わる前の値（prev_class・prev_power_conversion・prev_power_sum）をつけ、
        HTML が CLASS UP などの演出を出せるようにする。初めて取れたときは演出の対象にしない
        """
        with self._lock:
            prev = self.dj_class.get(mode) or {}
            new = {k: info.get(k) for k in self.DJ_CLASS_FIELDS}
            new["tier"] = dj_class_tier(new["dj_class"])  # ランク（文字色とエンブレム）
            new["fetched_ms"] = int(time.time() * 1000)
            new["error"] = None
            changed = any(prev.get(k) != new[k] for k in self.DJ_CLASS_FIELDS)
            if changed and prev.get("dj_class") and new.get("dj_class"):
                new.update(changed_ms=new["fetched_ms"], prev_class=prev.get("dj_class"),
                           prev_power_conversion=prev.get("power_conversion"),
                           prev_power_sum=prev.get("power_sum"))
            else:
                new.update(changed_ms=prev.get("changed_ms"), prev_class=prev.get("prev_class"),
                           prev_power_conversion=prev.get("prev_power_conversion"),
                           prev_power_sum=prev.get("prev_power_sum"))
            self.dj_class[mode] = new
            if changed or prev.get("error"):
                self._touch()
            return dict(prev) if changed else None

    def set_dj_class_error(self, mode: str, error: str) -> None:
        """取得に失敗したことだけを記録する（前回の値は消さない。配信画面を空にしないため）"""
        with self._lock:
            cur = dict(self.dj_class.get(mode) or {})
            if cur.get("error") != error:
                cur["error"] = error
                self.dj_class[mode] = cur
                self._touch()

    def merge_dj_powers(self, mode: str, powers: Dict[Tuple[Any, Any], DjPower],
                        limits: Dict[Tuple[bool, Any], float]) -> None:
        """V-Archive から取れた譜面ごとの DJ POWER を反映する（渡された譜面だけを書き換える）"""
        with self._lock:
            before = self._dj_power_locked()
            self.dj_powers.setdefault(mode, {}).update(powers)
            self.dj_power_limits.update(limits)
            if self._dj_power_locked() != before:  # 表示中の譜面の値が変わったときだけ描き直す
                if self._hold is not None and self.song and chart_key(self.song) == self._hold["key"]:
                    self._release_hold_locked()  # DJ POWER が分かったので、保留していたスコアも同時に出す
                self._touch()

    def set_dj_power_from_result(self, song_id: Any, mode: Any, diff: Any, level: Any, power: float) -> bool:
        """NEW RECORD のリザルト画面から読んだ DJ POWER を反映する。V-Archive に記録が登録されるまでのあいだ、
        BEST だけが新しくなって DJ POWER が前の値のまま残るのを防ぐ。

        読み間違いを表示しないよう、手元の値より低い値と、譜面の最大値を超える値は使わない。
        保留していたスコアも、ここで同時に出す（version を 1 回だけ増やし、HTML が同じ描画で切り替えるようにする）
        """
        with self._lock:
            if not self.dj_class_enabled or mode not in DJCLASS_MODES:
                return False
            table = self.dj_powers.setdefault(mode, {})
            old, limit = table.get((song_id, diff), (None, None))
            if limit is None:
                limit = self.dj_power_limits.get((diff == "SC", level))
            if (old is not None and power <= old) or (limit is not None and power > limit):
                return False
            table[(song_id, diff)] = (power, limit)
            if self._hold is not None and self._hold["key"] == (song_id, mode, diff):
                self._release_hold_locked()
            self._touch()
            return True

    def _dj_power_locked(self) -> DjPower:
        """表示中の譜面の (DJ POWER, 最大値)。未プレイ・未取得なら DJ POWER は None"""
        if not self.song:
            return None, None
        diff = self.song.get("diff")
        table = self.dj_powers.get(self.song.get("mode") or "") or {}
        power, limit = table.get((self.song.get("song_id"), diff), (None, None))
        if limit is None:
            limit = self.dj_power_limits.get((diff == "SC", self.song.get("level")))
        return power, limit

    def snapshot(self) -> Dict[str, Any]:
        with self._lock:
            power, power_max = self._dj_power_locked()
            song, result = self._shown_locked()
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
                "dj_class": {
                    "enabled": self.dj_class_enabled,
                    "nickname": self.dj_class_nickname,
                    "mode": self.last_mode,  # 今の（曲が無いときは最後に見た）譜面のボタン数
                    "modes": {m: dict(v) for m, v in self.dj_class.items()},
                },
                "session": self._session_locked(),
                "history": self._history_locked(),
                "web_version": self.web_version,
                "version": self.version,
                "updated_ms": self.updated_ms,
            }
