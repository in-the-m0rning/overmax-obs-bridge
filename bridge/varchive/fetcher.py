"""DJ CLASS と譜面ごとの DJ POWER を定期的に取得するスレッド"""

from __future__ import annotations

import threading
import time
from typing import Any, Dict, List, Optional, Tuple

from ..config import VARCHIVE_CONFIG_NAME
from ..djclass import DJCLASS_MODES
from ..state import BridgeState, DjPower
from ..util import fmt_power, log
from .client import VArchiveClient

DEFAULT_DJCLASS_INTERVAL = 600.0        # V-Archive に全ボタンを問い合わせ直す間隔（秒）。個人が運営しているサービスなので短くしない


class DjClassFetcher:
    """V-Archive から 4B / 5B / 6B / 8B の DJ CLASS と、譜面ごとの DJ POWER を取って BridgeState に入れるスレッド。

    - 起動時に全ボタンを取り、その後は interval 秒ごとに取り直す。今のボタン数を先に取る
    - 譜面ごとの DJ POWER は、最初だけ全部の記録を取り、2 回目からは前回より後に更新された記録だけを取る
    - 自己ベストを更新した（NEW RECORD の）リザルトから選曲画面に戻ったら、そのボタン数をすぐ取り直す。V-Archive への登録が
      遅れることがあるので、そのあと PB_CHECK_FOR 秒のあいだは、そのボタン数だけ PB_CHECK_SEC 秒ごとに取り直す。
      記録を更新していないプレイでは DJ POWER は変わらないので、取り直さない
    - V-Archive は同時に呼ぶと 429 を返すことがあるので、必ず 1 件ずつ順番に呼ぶ
    """

    RETRY_SEC = 60.0      # 取得に失敗したボタンを再試行するまで（秒）
    BACKOFF_429 = 60.0    # 429 Too Many Requests のあと、すべての問い合わせを止める時間（秒）
    GAP = 0.3             # 続けて呼ぶときの間隔（秒）
    PB_CHECK_SEC = 60.0   # 自己ベストを更新したボタン数を取り直す間隔（秒）
    PB_CHECK_FOR = 300.0  # ↑ を続ける時間（秒）。過ぎたら interval に戻る

    def __init__(self, state: BridgeState, client: VArchiveClient, interval: float) -> None:
        self.state = state
        self.client = client
        self.interval = interval
        self._warned: Dict[str, str] = {}  # 同じエラーを何度もログに出さない
        self._hold_until = 0.0  # 429 のあと、この時刻（time.monotonic）まですべての問い合わせを止める
        self._since: Dict[str, str] = {}  # ボタン数ごとの、取れた記録の一番新しい更新日時
        self._seen: Dict[Tuple[str, int, str], Tuple[Any, ...]] = {}  # 譜面ごとの、最後に V-Archive から取れた値

    def _warn(self, key: str, msg: str) -> None:
        if self._warned.get(key) != msg:
            known = msg in self._warned.values()  # DJ CLASS と DJ POWER の両方で同じエラーになったときは 1 回だけ出す
            self._warned[key] = msg
            if not known:
                log(msg)

    def _failed(self, kind: str, what: str, status: int, code: Any) -> Tuple[str, float]:
        """取得に失敗した理由をログに出す。戻り値は (エラーの種類, 次に取るまでの秒数)"""
        if code == 101:
            self._warn(f"{kind}:all", f"V-Archive にニックネーム「{self.client.nickname}」が見つかりません。"
                                      f"{VARCHIVE_CONFIG_NAME} の nickname を確認してください")
            return "nickname_not_found", self.interval
        if status in (401, 403):
            self._warn(f"{kind}:all", f"V-Archive がトークンを受け付けませんでした（HTTP {status}）。"
                                      f"{VARCHIVE_CONFIG_NAME} の token を確認してください")
            return f"http_{status}", self.interval
        if status == 429:
            self._warn(f"{kind}:all", f"V-Archive から 429 Too Many Requests が返りました。{self.BACKOFF_429:g} 秒待ちます")
            self._hold_until = time.monotonic() + self.BACKOFF_429
            return "rate_limited", self.BACKOFF_429
        why = "通信できません" if status == 0 else f"HTTP {status}" + (f" / errorCode {code}" if code else "")
        self._warn(what, f"{what} を取得できませんでした（{why}）。{self.RETRY_SEC:g} 秒後に再試行します")
        return "unavailable" if status == 0 else f"http_{status}", self.RETRY_SEC

    def _succeeded(self, kind: str, what: str) -> None:
        self._warned.pop(what, None)
        self._warned.pop(f"{kind}:all", None)

    def fetch_powers(self, mode: str) -> float:
        """1 ボタン分の、譜面ごとの DJ POWER を取る。戻り値は次に取るまでの秒数"""
        what = f"DJ POWER {mode}"
        since = self._since.get(mode)
        status, body = self.client.fetch_records(int(mode[0]), since)
        records = body.get("records") if body and body.get("success") else None
        if status != 200 or not isinstance(records, list):
            return self._failed("power", what, status, body.get("errorCode") if body else None)[1]
        self._succeeded("power", what)
        powers, limits, latest = self._parse_records(mode, records)
        latest = max(since or "", latest)
        if latest:
            self._since[mode] = latest
        self.state.merge_dj_powers(mode, powers, limits)
        if powers:
            log(f"{what}: V-Archive から {len(powers)} 譜面の記録を{'更新' if since else '取得'}しました")
        return self.interval

    def _parse_records(self, mode: str, records: List[Dict[str, Any]]
                       ) -> Tuple[Dict[Tuple[Any, Any], DjPower], Dict[Tuple[bool, Any], float], str]:
        """記録の一覧を (変わった譜面の DJ POWER, SC かどうかとレベルごとの最大値, 一番新しい更新日時) にする"""
        powers: Dict[Tuple[Any, Any], DjPower] = {}
        limits: Dict[Tuple[bool, Any], float] = {}
        latest = ""
        for r in records:
            song_id, diff, power = r.get("title"), r.get("pattern"), r.get("djpower")  # title は曲名ではなく song_id
            if not isinstance(song_id, int) or not isinstance(diff, str) or not isinstance(power, (int, float)):
                continue
            power_max, updated = r.get("maxDjpower"), r.get("updatedAt")
            if isinstance(power_max, (int, float)) and r.get("level") is not None:
                limits[(diff == "SC", r["level"])] = power_max
            if isinstance(updated, str):
                latest = max(latest, updated)
            # since は指定した時刻ちょうどの記録も返すので、前に取った記録がまた届く。変わっていなければ反映しない
            # （リザルト画面から読んだ新しい DJ POWER を、V-Archive の古い記録で上書きしないため）
            value = (power, power_max, updated)
            if self._seen.get((mode, song_id, diff)) != value:
                self._seen[(mode, song_id, diff)] = value
                powers[(song_id, diff)] = (power, power_max if isinstance(power_max, (int, float)) else None)
        return powers, limits, latest

    def fetch_mode(self, mode: str) -> float:
        """1 ボタン分の DJ CLASS を取る。戻り値は次に取るまでの秒数"""
        status, body = self.client.fetch(int(mode[0]))
        code = body.get("errorCode") if isinstance(body, dict) else None
        if status == 200 and isinstance(body, dict) and body.get("success"):
            if body.get("nickname"):  # トークンで取ったときはニックネームを知らないので、V-Archive の値を使う
                self.state.set_dj_class_nickname(str(body["nickname"]))
            info = {"dj_class": body.get("djClass"), "power_sum": body.get("djPowerSum"),
                    "power_conversion": body.get("djPowerConversion"), "max_power": body.get("maxDjPower"),
                    "no_data": False}
            prev = self.state.set_dj_class(mode, info)
            self._succeeded("class", f"DJ CLASS {mode}")
            if prev is not None:  # 初めて取れたか、値が変わった
                self._log_class(mode, prev, info)
            return self.interval
        if code == 111:  # そのボタンの DJ CLASS 情報が無い（記録が足りない）
            if self.state.set_dj_class(mode, {"no_data": True}) is not None:
                log(f"DJ CLASS {mode}: V-Archive にこのボタンの DJ CLASS がありません")
            return self.interval
        error, wait = self._failed("class", f"DJ CLASS {mode}", status, code)
        self.state.set_dj_class_error(mode, error)
        return wait

    @staticmethod
    def _log_class(mode: str, prev: Dict[str, Any], info: Dict[str, Any]) -> None:
        cls, power = str(info["dj_class"]), fmt_power(info["power_conversion"])
        if prev.get("dj_class"):
            power = f"{fmt_power(prev.get('power_conversion'))} → {power}"
            if prev["dj_class"] != info["dj_class"]:
                cls = f"{prev['dj_class']} → {cls}"
        log(f"DJ CLASS {mode}: {cls}（DJ POWER {power}）")

    def run(self, stop: threading.Event) -> None:
        jobs = [(fetch, m) for fetch in (self.fetch_mode, self.fetch_powers) for m in DJCLASS_MODES]
        due = {job: 0.0 for job in jobs}  # 次に取る時刻（time.monotonic）
        seen_pb, _ = self.state.pb_return()
        pb_until: Dict[str, float] = {}  # 自己ベストを更新したボタン数を、短い間隔で取り直す期限（time.monotonic）
        while not stop.is_set():
            now = time.monotonic()
            pb_seq, pb_mode = self.state.pb_return()
            if pb_seq != seen_pb:
                seen_pb = pb_seq
                if pb_mode in DJCLASS_MODES:
                    pb_until[pb_mode] = now + self.PB_CHECK_FOR
                    log(f"DJ CLASS・DJ POWER {pb_mode}: 自己ベストを更新して選曲画面に戻ったので取り直します")
                    for job in jobs:
                        if job[1] == pb_mode:
                            due[job] = min(due[job], now)
            current = self.state.dj_class_mode()
            ready = [job for job in jobs if due[job] <= now] if now >= self._hold_until else []
            if not ready:
                stop.wait(1.0)
                continue
            job = next((j for j in ready if j[1] == current), ready[0])
            fetch, mode = job
            try:
                wait = fetch(mode)
            except Exception as e:  # noqa: BLE001 - 取得の失敗でブリッジ本体を止めない
                log(f"V-Archive からの取得中にエラーが起きました（{mode}）: {e!r}")
                wait = self.RETRY_SEC
            if time.monotonic() < pb_until.get(mode, 0.0):
                wait = min(wait, self.PB_CHECK_SEC)
            due[job] = time.monotonic() + wait
            stop.wait(self.GAP)
