"""曲名・作曲者の表記の置き換え（song_titles.json）"""

from __future__ import annotations

import json
import re
import threading
import time
import unicodedata
from typing import Any, Dict, Optional, Tuple

from ..paths import resource_file
from ..util import log

# 曲名・作曲者の表記の置き換え（Overmax が返す V-Archive の韓国語表記 → ゲームの日本語環境の表記）。
# SCRIPT_DIR（exe の横）にあればそれを、無ければ同梱したものを使う。保存すると次に曲を認識したときから反映する
SONG_TITLES_NAME = "song_titles.json"
HANGUL_RE = re.compile(r"[\u1100-\u11ff\u3130-\u318f\uac00-\ud7af]")


class SongTitles:
    """song_titles.json の対応表で、曲名（と作曲者）をゲームの日本語環境の表記に置き換える。

    Overmax の曲データは V-Archive の songs.json そのもので、曲名は韓国語の表記しか持っていない
    （Overmax の言語設定は UI の言語だけ）。そのため、ハングルの曲名はこの対応表で置き換える。
    キーは V-Archive の曲名（韓国語の表記そのまま）か song_id（数字の文字列）。値は文字列（曲名だけ）か
    {"title": ..., "composer": ...}。"_" で始まるキーは説明用で無視する。
    ファイルの更新日時を見て読み直すので、ブリッジの再起動は不要"""

    CHECK_INTERVAL = 2.0  # 更新日時を見に行く間隔（秒）

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._map: Dict[str, Dict[str, str]] = {}
        self._loaded: Optional[Tuple[str, float]] = None  # (パス, 更新日時)
        self._checked = 0.0
        self._warned: set = set()  # 対応が無いことを知らせた曲（song_id）

    @staticmethod
    def _key(text: str) -> str:
        """表記ゆれ（NFC/NFD、空白の数）で一致しないことがないよう、比べる前にそろえる"""
        return re.sub(r"\s+", " ", unicodedata.normalize("NFC", text)).strip()

    @classmethod
    def _parse(cls, data: Dict[str, Any]) -> Dict[str, Dict[str, str]]:
        """ファイルの中身を、そろえたキー → {title, composer}（あるものだけ）にする。形の違う項目は飛ばす"""
        table: Dict[str, Dict[str, str]] = {}
        for key, value in data.items():
            if key.startswith("_"):
                continue
            if isinstance(value, str):
                value = {"title": value}
            if not isinstance(value, dict):
                continue
            entry = {f: value[f] for f in ("title", "composer") if isinstance(value.get(f), str) and value[f].strip()}
            if entry:
                table[cls._key(key)] = entry
        return table

    def _reload_if_changed(self) -> None:
        now = time.time()
        if now - self._checked < self.CHECK_INTERVAL:
            return
        self._checked = now
        path = resource_file(SONG_TITLES_NAME)
        try:
            mtime = path.stat().st_mtime
        except OSError:
            if self._loaded:
                log(f"{SONG_TITLES_NAME} が無くなったので、曲名の置き換えをやめます")
            self._map, self._loaded = {}, None
            return
        if self._loaded == (str(path), mtime):
            return
        self._loaded = (str(path), mtime)
        try:
            data = json.loads(path.read_text(encoding="utf-8-sig"))
            if not isinstance(data, dict):
                raise ValueError("中身が { } で囲まれた形になっていません")
        except (OSError, ValueError) as e:
            log(f"{SONG_TITLES_NAME} を読み込めません（前回の内容を使います）: {e}")
            return
        self._map = self._parse(data)
        self._warned.clear()
        log(f"曲名の置き換え: {len(self._map)} 曲（{path}）")

    def apply(self, song_id: int, title: str, composer: Optional[str]) -> Tuple[str, Optional[str]]:
        """(曲名, 作曲者) を置き換えて返す。対応が無ければそのまま"""
        with self._lock:
            self._reload_if_changed()
            entry = self._map.get(str(song_id)) or self._map.get(self._key(title)) or {}
            if not entry and HANGUL_RE.search(title) and song_id not in self._warned:
                self._warned.add(song_id)
                log(f"曲名の置き換えなし: {title}（song_id {song_id}）。{SONG_TITLES_NAME} に追加すると表記を変えられます")
        return entry.get("title", title), entry.get("composer", composer)
