"""曲の情報の組み立て（イベントの context と、RPC get_song_info で取った楽曲情報を合わせる）

イベントの context には song_id・ボタン数・難易度・RATE くらいしか無いので、曲名・作曲者・収録DLC・レベルは
楽曲情報から埋める。楽曲情報は取得に時間がかかることがあるので、別のスレッド（info_loop）で取る:

  SSE のスレッド:  build() → まだ取れていなければ、空いた項目のまま表示して取得を頼む
  info_loop:       取れたら、表示中の曲の空いていた項目を埋める（_fill_current_song）
"""

from __future__ import annotations

import argparse
import threading
import time
from typing import Any, Callable, Dict, Optional

from ..state import BridgeState
from ..util import log
from .dlc import DLC_FULL_NAMES, load_dlc_names
from .titles import SongTitles

# 楽曲情報を取得できなかったときの再試行の間隔（秒）。失敗のたびに倍にし、上限で止める
INFO_RETRY_BASE = 0.5
INFO_RETRY_MAX = 10.0


class SongBuilder:
    def __init__(self, state: BridgeState, fetch: Callable[[int], Any]) -> None:
        self.state = state
        self._fetch = fetch  # song_id → get_song_info の結果。取れなければ None
        # 曲の組み立てから set_song までと、後から取れた楽曲情報の反映を順番に行うためのロック
        # （組み立てた直後に情報が届いて反映され、そのあと空の曲で上書きされるのを防ぐ）。
        # ロックの順は lock → BridgeState のロック
        self.lock = threading.Lock()
        self._cache: Dict[int, Dict[str, Any]] = {}
        # info_loop への依頼。_want は取得待ちの曲（最後に頼まれた 1 曲）
        self._cond = threading.Condition()
        self._want: Optional[int] = None
        self._dlc_names: Dict[str, str] = {}
        self._titles = SongTitles()

    def reload_dlc_names(self, args: argparse.Namespace) -> None:
        """Overmax が保存している DLC 一覧を読み直す（読めなければ前回のまま）"""
        self._dlc_names = load_dlc_names(args) or self._dlc_names

    # ── 組み立て（SSE のスレッド。lock を取ってから呼ぶ） ──

    def build(self, ctx: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        """context から /state.json の song を作る。曲が分からなければ None"""
        song_id = ctx.get("song_id")
        if not isinstance(song_id, int):
            return None
        mode, diff, rate = ctx.get("mode"), ctx.get("diff"), ctx.get("rate")
        info = self._cached_or_request(song_id) or {}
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

    def _cached_or_request(self, song_id: int) -> Optional[Dict[str, Any]]:
        """キャッシュにある楽曲情報を返す。無ければ取得を info_loop に頼んで None を返す（ここでは待たない）"""
        with self._cond:
            info = self._cache.get(song_id)
            if info is None and self._want != song_id:
                self._want = song_id
                self._cond.notify()
            return info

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
        title, composer = self._titles.apply(song_id, original, info.get("composer"))
        return {
            "title": title,
            "title_original": original,  # V-Archive の表記（置き換える前）
            "composer": composer,
            "dlc": dlc,
            "dlc_name": (DLC_FULL_NAMES.get(dlc) or self._dlc_names.get(dlc) or dlc) if dlc else None,
            "level": level,
            "floor_name": floor_name,
        }

    # ── 取得（info_loop のスレッド） ──

    def info_loop(self, stop: threading.Event) -> None:
        """楽曲情報を取得するスレッド。

        SSE を受けるスレッドで RPC を待つと、Overmax の応答が遅いあいだ画面の切り替わりなどの処理まで止まり、
        失敗するとその曲はパック・作曲者・レベルが空のまま（次のイベントまで再試行しない）だった。
        取れるまで間隔を広げながら再試行し、取れたら今の曲に反映する（最後に頼まれた曲だけを追う）。
        """
        tries = 0  # 続けて失敗した回数
        while not stop.is_set():
            song_id = self._wait_request(stop)
            if song_id is None:
                continue
            info = self._fetch(song_id)
            if isinstance(info, dict):
                if tries:
                    log(f"楽曲情報を取得しました (song_id={song_id}、{tries + 1} 回目)")
                tries = 0
                self._store(song_id, info)
                continue
            tries += 1
            if tries == 3:
                log(f"楽曲情報を取得できません (song_id={song_id})。取得できるまで再試行します")
            if self._wait_retry(song_id, min(INFO_RETRY_BASE * (2 ** (tries - 1)), INFO_RETRY_MAX), stop):
                tries = 0

    def _wait_request(self, stop: threading.Event) -> Optional[int]:
        """取得を頼まれるまで待って、その song_id を返す。止めるときは None"""
        with self._cond:
            while self._want is None and not stop.is_set():
                self._cond.wait(1.0)
            return self._want

    def _wait_retry(self, song_id: int, delay: float, stop: threading.Event) -> bool:
        """再試行まで待つ。待っているあいだに別の曲を頼まれたら、すぐそちらを取りにいくよう、待つのをやめて True を返す"""
        end = time.monotonic() + delay
        with self._cond:
            while self._want == song_id and not stop.is_set():
                left = end - time.monotonic()
                if left <= 0:
                    break
                self._cond.wait(left)
            return self._want != song_id

    def _store(self, song_id: int, info: Dict[str, Any]) -> None:
        with self.lock:  # 曲の組み立て（build から set_song まで）と同時に走らないようにする
            with self._cond:
                self._cache[song_id] = info
                if self._want == song_id:
                    self._want = None
            self._fill_current_song(song_id, info)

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
