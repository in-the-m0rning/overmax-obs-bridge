"""ジャケット画像（V-Archive から取得してローカルにキャッシュ）"""

from __future__ import annotations

import os
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Dict, Optional, Tuple

from ..state import BridgeState
from ..util import atomic_write_bytes, log

# ジャケットの取得に失敗したときの再試行の間隔（秒）。通信の失敗は倍にしながら短い間隔で、
# 404 など画像が無いと分かったときは長い間隔で再試行する
JACKET_RETRY_BASE = 3.0
JACKET_RETRY_MAX = 120.0
JACKET_MISSING_RETRY = 600.0
# Overmax 作者のジャケット DB 生成スクリプト (orphera/overmax-image-db) と同じ取得元
DEFAULT_JACKET_URL = "https://v-archive.net/s3/images/jackets/{song_id}.jpg"


def image_type(data: bytes) -> Optional[str]:
    """先頭のバイトから見分けた画像の種類（Content-Type）。画像でなければ None"""
    if data[:3] == b"\xff\xd8\xff":
        return "image/jpeg"
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return "image/png"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    return None


class JacketStore:
    """song_id からジャケットの画像を返す。手動で置いた差し替え → キャッシュ → ダウンロードの順に探す"""

    def __init__(self, url_template: str, cache_dir: Path, override_dir: Path, online: bool) -> None:
        self.url_template = url_template
        self.cache_dir = cache_dir
        self.override_dir = override_dir
        self.online = online
        self._lock = threading.Lock()
        # 取得に失敗した曲: song_id → (次に試してよい時刻, 続けて失敗した回数)
        self._failed: Dict[int, Tuple[float, int]] = {}
        self._opener = urllib.request.build_opener()  # 外部通信はシステムのプロキシ設定に従う

    def _local(self, song_id: int) -> Optional[bytes]:
        for d in (self.override_dir, self.cache_dir):
            p = d / f"{song_id}.jpg"
            try:
                data = p.read_bytes()
            except OSError:
                continue
            if image_type(data):
                return data
        return None

    def get(self, song_id: int) -> Optional[bytes]:
        """ジャケットの画像。手元に無ければダウンロードする（取れなければ None）"""
        data = self._local(song_id)
        if data or not self.online:
            return data
        with self._lock:  # 同じ曲を同時に二重ダウンロードしない
            data = self._local(song_id)  # 待っているあいだに、ほかのスレッドが取ったかもしれない
            if data:
                return data
            until, fails = self._failed.get(song_id, (0.0, 0))
            if until > time.time():
                return None
            try:
                data = self._download(song_id)
            except Exception as e:  # noqa: BLE001
                self._note_failure(song_id, e, fails + 1)
                return None
            self._failed.pop(song_id, None)
            return data

    def _download(self, song_id: int) -> bytes:
        """取得元からダウンロードして、キャッシュに保存する"""
        req = urllib.request.Request(self.url_template.format(song_id=song_id),
                                     headers={"User-Agent": "overmax-obs-bridge/1.1"})
        with self._opener.open(req, timeout=8.0) as resp:
            data = resp.read(5 * 1024 * 1024)
        if not image_type(data):
            raise ValueError("画像ではないデータが返されました")
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        tmp = self.cache_dir / f"{song_id}.jpg.tmp"
        tmp.write_bytes(data)
        os.replace(tmp, self.cache_dir / f"{song_id}.jpg")
        return data

    def _note_failure(self, song_id: int, error: Exception, fails: int) -> None:
        """次に取りにいってよい時刻を決める（fails は続けて失敗した回数）"""
        if isinstance(error, urllib.error.HTTPError) and error.code in (403, 404, 410):
            delay = JACKET_MISSING_RETRY  # 取得元に画像が無い
        else:  # タイムアウトなど一時的な失敗は、短い間隔で取り直す
            delay = min(JACKET_RETRY_BASE * (2 ** (fails - 1)), JACKET_RETRY_MAX)
        self._failed[song_id] = (time.time() + delay, fails)
        log(f"ジャケット画像を取得できませんでした (song_id={song_id}): {error}"
            f" → {delay:.0f} 秒後に再試行します")


class JacketFile:
    """OBS の画像ソース用の jacket.jpg。show() を、曲が変わったときと、まだ出せていないあいだに呼ぶ"""

    def __init__(self, jackets: JacketStore, path: Optional[Path]) -> None:
        self._jackets = jackets
        self._path = path  # None ならファイルには書かず、先読み（キャッシュへの保存）だけをする
        self.shown: Optional[int] = None     # jacket.jpg に書き出した曲（path が無ければ先読みできた曲）
        self._cleared: Optional[int] = None  # 画像がまだ無くて jacket.jpg を消した曲（何度も消さないため）
        self._last_mtime = 0

    def show(self, song_id: int) -> None:
        """song_id の画像に差し替える。取れていない・書けていないときは shown が変わらないので、あとでもう一度呼ぶ"""
        data = self._jackets.get(song_id)
        if data:
            if self._path is None:
                self.shown = song_id
            elif atomic_write_bytes(self._path, data):
                self._advance_mtime(self._path)
                self.shown, self._cleared = song_id, None
        elif song_id != self._cleared:
            if self._path is not None:
                try:  # 画像が無いあいだは前の曲のジャケットを残さない（OBS 側は非表示になる）
                    self._path.unlink()
                except OSError:
                    pass
            self.shown, self._cleared = None, song_id

    def _advance_mtime(self, path: Path) -> None:
        """OBS の画像ソースは更新日時（秒単位）の変化で再読み込みするので、必ず 1 秒以上進める"""
        self._last_mtime = max(int(time.time()), self._last_mtime + 1)
        try:
            os.utime(path, (self._last_mtime, self._last_mtime))
        except OSError:
            pass


def jacket_file_loop(state: BridgeState, jackets: JacketStore, out_path: Optional[Path],
                     stop: threading.Event) -> None:
    """曲が変わったらジャケットを先読みし、OBS 画像ソース用の jacket.jpg を差し替える。

    取得に失敗しても、その曲のあいだは取れるまで読み直す（再試行の間隔は JacketStore が決める）。
    """
    file = JacketFile(jackets, out_path)
    while not stop.is_set():
        version = state.version  # 曲を読む前に控える（読んだあとの変化を見落とさないため）
        song = state.current_song()
        song_id = song.get("song_id") if song else None
        if isinstance(song_id, int) and song_id != file.shown:
            file.show(song_id)
        if isinstance(song_id, int) and song_id != file.shown:
            stop.wait(0.2)  # まだ取れていない・書けていないので、状態が変わらなくても読み直す
        else:
            state.wait_change(version, 1.0)  # 曲が変わったらすぐ差し替える（timeout は stop を見るためだけ）
