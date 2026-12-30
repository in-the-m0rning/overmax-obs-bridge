"""Overmax クライアント（SSE 受信 + RPC）"""

from __future__ import annotations

import argparse
import json
import os
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Dict, Iterator, Optional, Tuple

from ..state import BridgeState, chart_key
from ..util import log
from .dlc import DLC_FULL_NAMES, load_dlc_names
from .endpoint import resolve_endpoint
from .titles import SongTitles

# Windows のシステムプロキシ設定に localhost 通信が巻き込まれないよう、プロキシを無効化
OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))
# 楽曲情報（RPC get_song_info）を取得できなかったときの再試行の間隔（秒）。失敗のたびに倍にし、上限で止める
INFO_RETRY_BASE = 0.5
INFO_RETRY_MAX = 10.0


class EventLog:
    """Overmax から届いたイベントを 1 行ずつ記録する（表示がおかしいときの原因調査用）"""

    def __init__(self, path: Path, max_bytes: int = 1_000_000) -> None:
        self.path = path
        self.max_bytes = max_bytes

    def write(self, env: Dict[str, Any], state: "BridgeState") -> None:
        line = json.dumps({
            "time": time.strftime("%Y-%m-%d %H:%M:%S"),
            "type": env.get("type"),
            "payload": env.get("payload"),
            "bridge_scene": state.snapshot()["display_scene"],
        }, ensure_ascii=False)
        try:
            if self.path.exists() and self.path.stat().st_size > self.max_bytes:
                os.replace(self.path, self.path.with_name(self.path.name + ".1"))
            with self.path.open("a", encoding="utf-8") as f:
                f.write(line + "\n")
        except OSError:
            pass


class OvermaxClient:
    def __init__(self, args: argparse.Namespace, state: BridgeState) -> None:
        self.args = args
        self.state = state
        self.base_url = ""
        self._rpc_id = 0
        self._song_cache: Dict[int, Dict[str, Any]] = {}
        # 楽曲情報の取得（info_loop）への依頼。_info_want は取得待ちの曲（最後に頼まれた 1 曲）
        self._info_cond = threading.Condition()
        self._info_want: Optional[int] = None
        # 曲の組み立てから set_song までと、後から取れた楽曲情報の反映を順番に行うためのロック
        # （組み立てた直後に情報が届いて反映され、そのあと空の曲で上書きされるのを防ぐ）
        self._song_lock = threading.Lock()
        self._dlc_names: Dict[str, str] = {}
        self.titles = SongTitles()
        self._last_song_log: Optional[Tuple[Any, ...]] = None
        self._last_result_log: Optional[Tuple[Any, ...]] = None
        self.event_log: Optional[EventLog] = None
        # ブリッジが Overmax を起動したとき、Overmax の準備ができるまで警告を出さない期限（time.time()）
        self.launch_wait_until = 0.0

    def rpc(self, method: str, params: Optional[list] = None) -> Optional[Any]:
        self._rpc_id += 1
        body = json.dumps(
            {"jsonrpc": "2.0", "id": self._rpc_id, "method": method, "params": params or []}
        ).encode("utf-8")
        req = urllib.request.Request(
            f"{self.base_url}/rpc", data=body, method="POST",
            headers={"Content-Type": "application/json"},
        )
        try:
            with OPENER.open(req, timeout=3.0) as resp:
                data = json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as e:  # Overmax は RPC エラー時に HTTP 500 を返す
            try:
                data = json.loads(e.read().decode("utf-8"))
            except Exception:
                return None
        except Exception:
            return None
        return data.get("result") if isinstance(data, dict) else None

    def song_info(self, song_id: int) -> Optional[Dict[str, Any]]:
        """キャッシュにある楽曲情報を返す。無ければ取得を info_loop に頼んで None を返す（ここでは待たない）"""
        with self._info_cond:
            info = self._song_cache.get(song_id)
            if info is None and self._info_want != song_id:
                self._info_want = song_id
                self._info_cond.notify()
            return info

    def info_loop(self, stop: threading.Event) -> None:
        """楽曲情報（RPC get_song_info）を取得するスレッド。

        SSE を受けるスレッドで RPC を待つと、Overmax の応答が遅いあいだ画面の切り替わりなどの処理まで止まり、
        失敗するとその曲はパック・作曲者・レベルが空のまま（次のイベントまで再試行しない）だった。
        取れるまで間隔を広げながら再試行し、取れたら今の曲に反映する（最後に頼まれた曲だけを追う）。
        """
        tries = 0
        while not stop.is_set():
            with self._info_cond:
                while self._info_want is None and not stop.is_set():
                    self._info_cond.wait(1.0)
                song_id = self._info_want
            if song_id is None:
                continue
            info = self.rpc("get_song_info", [song_id])
            if isinstance(info, dict):
                if tries:
                    log(f"楽曲情報を取得しました (song_id={song_id}、{tries + 1} 回目)")
                tries = 0
                with self._song_lock:  # 曲の組み立て（_set_from）と同時に走らないようにする
                    with self._info_cond:
                        self._song_cache[song_id] = info
                        if self._info_want == song_id:
                            self._info_want = None
                    self._fill_current_song(song_id, info)
                continue
            tries += 1
            if tries == 3:
                log(f"楽曲情報を取得できません (song_id={song_id})。取得できるまで再試行します")
            delay = min(INFO_RETRY_BASE * (2 ** (tries - 1)), INFO_RETRY_MAX)
            with self._info_cond:  # 待っているあいだに別の曲を頼まれたら、すぐそちらを取りにいく
                end = time.monotonic() + delay
                while self._info_want == song_id and not stop.is_set():
                    left = end - time.monotonic()
                    if left <= 0:
                        break
                    self._info_cond.wait(left)
                if self._info_want != song_id:
                    tries = 0

    def _info_fields(self, song_id: int, mode: Any, diff: Any, ctx_title: Optional[str],
                     ctx_floor: Optional[str], info: Dict[str, Any]) -> Dict[str, Any]:
        """楽曲情報（get_song_info の結果）から決まる項目"""
        level, floor_name = None, ctx_floor
        for p in info.get("patterns") or []:
            if p.get("mode") == mode and p.get("diff") == diff:
                level = p.get("level")
                floor_name = floor_name or p.get("floor_name")
                break
        dlc = str(info.get("dlc") or "") or None
        original = ctx_title or info.get("title") or f"Song #{song_id}"
        title, composer = self.titles.apply(song_id, original, info.get("composer"))
        return {
            "title": title,
            "title_original": original,  # V-Archive の表記（置き換える前）
            "composer": composer,
            "dlc": dlc,
            "dlc_name": (DLC_FULL_NAMES.get(dlc) or self._dlc_names.get(dlc) or dlc) if dlc else None,
            "level": level,
            "floor_name": floor_name,
        }

    def _fill_current_song(self, song_id: int, info: Dict[str, Any]) -> None:
        """楽曲情報が後から取れたとき、表示中の曲の空いていた項目を埋める"""
        cur = self.state.current_song()
        if not cur or cur.get("song_id") != song_id:
            return
        placeholder = f"Song #{song_id}"
        ctx_title = cur.get("title_original")
        fields = self._info_fields(
            song_id, cur.get("mode"), cur.get("diff"),
            ctx_title if ctx_title != placeholder else None, cur.get("floor_name"), info)
        self.state.update_song(song_id, cur.get("mode"), cur.get("diff"), fields)

    def build_song(self, ctx: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        song_id = ctx.get("song_id")
        if not isinstance(song_id, int):
            return None
        mode, diff = ctx.get("mode"), ctx.get("diff")
        info = self.song_info(song_id) or {}
        rate = ctx.get("rate")
        song = {
            "song_id": song_id,
            "mode": mode,
            "diff": diff,
            # 選曲画面で読み取った自己ベスト（未プレイは 0）
            "best_rate": round(rate, 2) if isinstance(rate, (int, float)) and rate > 0 else None,
            "is_max_combo": bool(ctx.get("is_max_combo")),
        }
        song.update(self._info_fields(song_id, mode, diff, ctx.get("title"), ctx.get("floor_name"), info))
        return song

    def _keep_previous_best(self, song: Dict[str, Any]) -> None:
        """リザルト画面で読んだ rate は「今回の結果」なので、自己ベスト欄には入れない"""
        cur = self.state.current_song()
        prev = cur if cur and chart_key(cur) == chart_key(song) else {}  # 別の譜面なら引き継がない
        song["best_rate"] = prev.get("best_rate")
        song["is_max_combo"] = bool(prev.get("is_max_combo"))
        song["best_known"] = bool(prev.get("best_known"))

    def _record_result(self, ctx: Dict[str, Any], overmax_pb: Optional[bool]) -> None:
        rate = ctx.get("rate")
        if not isinstance(rate, (int, float)) or rate <= 0:
            return  # リザルト画面で Rate を読み取れていないフレーム
        result, reason = self.state.record_result(
            ctx.get("song_id"), ctx.get("mode"), ctx.get("diff"), rate,
            bool(ctx.get("is_max_combo")), overmax_pb)
        key = (result["rate"], result["is_max_combo"], result["is_pb"])
        if key != self._last_result_log:
            self._last_result_log = key
            log(f"リザルト: {result['rate']:.2f}%"
                f"{' MAX COMBO' if result['is_max_combo'] else ''}"
                f"{' → NEW RECORD' if result['is_pb'] else ''}（{reason}）")

    def _apply_context(self, ctx: Dict[str, Any], announce: bool, old: bool = False) -> None:
        in_result = self.state.in_result()
        with self._song_lock:
            song = self.build_song(ctx)
            if not song:
                return
            if in_result:
                self._keep_previous_best(song)
            else:
                song["best_known"] = True  # 選曲画面で読み取った値（0.00% は未プレイと分かっている）
            self.state.set_song(song, old)
        if announce and chart_key(song) != self._last_song_log:
            self._last_song_log = chart_key(song)
            log(f"楽曲: {song['title']} [{song['mode']} {song['diff']}"
                f"{' Lv.' + str(song['level']) if song['level'] is not None else ''}]")
        if in_result:
            # リザルト画面で認識した Rate は今回の結果。play_verified が届かなくても RESULT を表示できるようにする
            self._record_result(ctx, None)

    def handle_event(self, env: Dict[str, Any]) -> None:
        etype = env.get("type")
        payload = env.get("payload") or {}
        if self.event_log:
            self.event_log.write(env, self.state)

        if etype == "state_snapshot":
            self.state.set_scene(str(payload.get("scene") or "Unknown"))
            ctx = payload.get("context")
            if isinstance(ctx, dict):
                # 画面をまだ一度も認識していなければ、前に選んでいた曲がそのまま届いただけかもしれない
                self._apply_context(ctx, announce=True, old=self.state.display_scene == "Unknown")
        elif etype == "scene_detected":
            self.state.set_scene(str(payload.get("scene") or "Unknown"))
        elif etype == "song_detected":
            self._apply_context(payload, announce=True)
        elif etype == "context_updated":
            ctx = payload.get("context")
            if isinstance(ctx, dict):
                self._apply_context(ctx, announce=False)
        elif etype == "play_verified":
            # 選曲画面で記録を読み取ったときにも届くので、リザルト画面のものだけ「結果」として扱う
            if not self.state.in_result():
                return
            with self._song_lock:
                song = self.build_song(payload)
                if song:
                    self._keep_previous_best(song)
                    self.state.set_song(song)
            self._record_result(payload, bool(payload.get("is_pb")))

    @staticmethod
    def iter_sse(resp) -> Iterator[Dict[str, Any]]:
        data_lines: list = []
        for raw in resp:
            line = raw.decode("utf-8", errors="replace").rstrip("\r\n")
            if line == "":
                if data_lines:
                    try:
                        obj = json.loads("\n".join(data_lines))
                        if isinstance(obj, dict):
                            yield obj
                    except ValueError:
                        pass
                    data_lines = []
                continue
            if line.startswith(":"):  # ": ping" ハートビート
                continue
            if line.startswith("data:"):
                data_lines.append(line[5:].lstrip(" "))

    def run_forever(self, stop: threading.Event) -> None:
        warned = False
        while not stop.is_set():
            host, port, src = resolve_endpoint(self.args)
            self.base_url = f"http://{host}:{port}"
            req = urllib.request.Request(
                f"{self.base_url}/events", headers={"Accept": "text/event-stream"}
            )
            try:
                # Overmax は 15 秒ごとに ping を送るので、30 秒無音なら切断とみなす
                with OPENER.open(req, timeout=30.0) as resp:
                    log(f"Overmax に接続しました: {self.base_url} （{src}）")
                    self._dlc_names = load_dlc_names(self.args) or self._dlc_names
                    warned = False
                    self.launch_wait_until = 0.0
                    self.state.set_connection(True, self.base_url)
                    for env in self.iter_sse(resp):
                        self.handle_event(env)
                        if stop.is_set():
                            break
                raise ConnectionError("ストリームが終了しました")
            except Exception as e:  # noqa: BLE001 - 何があっても再接続する
                starting = not self.state.connected and time.time() < self.launch_wait_until
                if not starting and (self.state.connected or not warned):
                    log(f"Overmax に接続できません（{self.base_url}）: {e}")
                    log("  → Overmax の 設定(⚙) > 詳細 > 配信・外部アプリ連携 がオンか確認してください。2秒後に再試行します…")
                    warned = True
                self.state.set_connection(False, self.base_url)
                stop.wait(2.0)
