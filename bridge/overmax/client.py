"""Overmax クライアント（SSE でイベントを受け取り、BridgeState に反映する）

イベントの流れ:  run_forever（接続・再接続） → iter_sse（1 件ずつに分ける） → handle_event（種類ごとに反映）
曲の情報の組み立てと、足りない楽曲情報の取得は song_info.py の SongBuilder。
"""

from __future__ import annotations

import argparse
import json
import threading
import time
import urllib.error
import urllib.request
from typing import Any, Dict, Iterator, Optional, Tuple

from ..state import BridgeState, chart_key
from ..util import log
from .endpoint import resolve_endpoint
from .event_log import EventLog
from .song_info import SongBuilder

# Windows のシステムプロキシ設定に localhost 通信が巻き込まれないよう、プロキシを無効化
OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))


class OvermaxClient:
    def __init__(self, args: argparse.Namespace, state: BridgeState) -> None:
        self.args = args
        self.state = state
        self.base_url = ""
        self._rpc_id = 0
        self.songs = SongBuilder(state, lambda song_id: self.rpc("get_song_info", [song_id]))
        # 同じ曲・同じ結果を何度もログに出さないための、最後に出した内容
        self._last_song_log: Optional[Tuple[Any, ...]] = None
        self._last_result_log: Optional[Tuple[Any, ...]] = None
        self.event_log: Optional[EventLog] = None
        # ブリッジが Overmax を起動したとき、Overmax の準備ができるまで警告を出さない期限（time.time()）
        self.launch_wait_until = 0.0

    def rpc(self, method: str, params: Optional[list] = None) -> Optional[Any]:
        """Overmax の関数を呼ぶ。失敗したら None（応答を待つので、SSE のスレッドからは呼ばない）"""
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

    def _keep_previous_best(self, song: Dict[str, Any]) -> None:
        """リザルト画面で読んだ rate は「今回の結果」なので、自己ベスト欄には入れない"""
        cur = self.state.current_song()
        prev = cur if cur and chart_key(cur) == chart_key(song) else {}  # 別の譜面なら引き継がない
        song["best_rate"] = prev.get("best_rate")
        song["is_max_combo"] = bool(prev.get("is_max_combo"))
        song["best_known"] = bool(prev.get("best_known"))

    def _record_result(self, ctx: Dict[str, Any], overmax_pb: Optional[bool]) -> None:
        """今回のプレイの結果として記録する。overmax_pb は Overmax の is_pb（分からなければ None）"""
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
        """届いた曲を反映する。announce はコンソールに曲名を出すか、old は前に選んでいた曲かもしれないか"""
        in_result = self.state.in_result()
        with self.songs.lock:
            song = self.songs.build(ctx)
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
            with self.songs.lock:
                song = self.songs.build(payload)
                if song:
                    self._keep_previous_best(song)
                    self.state.set_song(song)
            self._record_result(payload, bool(payload.get("is_pb")))

    @staticmethod
    def iter_sse(resp) -> Iterator[Dict[str, Any]]:
        """SSE の応答を読み、イベント（data: の中身の JSON）を 1 件ずつ返す。空行がイベントの区切り"""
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
        """Overmax に接続してイベントを受け取り続けるスレッド。切れたら 2 秒後につなぎ直す"""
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
                    self.songs.reload_dlc_names(self.args)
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
