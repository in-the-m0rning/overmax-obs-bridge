"""V-Archive Open API の呼び出し"""

from __future__ import annotations

import json
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, Dict, Optional, Tuple

# DJ CLASS の取得元（V-Archive Open API。https://github.com/djmax-in/openapi/wiki）
DEFAULT_VARCHIVE_API = "https://v-archive.net"


class VArchiveClient:
    """V-Archive Open API の「유저 DJ CLASS 조회 API V2」と「유저 기록 조회 API V2」を呼ぶ。
    外部通信なのでシステムのプロキシ設定に従う（OPENER は使わない）"""

    MAX_RECORDS_BYTES = 16 * 1024 * 1024  # 記録は 1 譜面 300 バイトほどで、全譜面をプレイしていると 1 MB を超えうる

    def __init__(self, api_base: str, nickname: str, token: str) -> None:
        self.api_base = api_base.rstrip("/")
        self.nickname = nickname
        self.token = token
        self._opener = urllib.request.build_opener()
        self._path_index = 0  # 旧パスで通じたら、以降はそちらだけを使う

    def _paths(self, button: int) -> list:
        if self.token:
            return [f"/api/v2/open-token/archive/djClass/{button}"]
        n = urllib.parse.quote(self.nickname, safe="")
        # Wiki の V2 のパス。Wiki の curl の例は v2 の無い旧パスなので、V2 が JSON を返さなければそちらも試す
        return [f"/api/v2/archive/{n}/djClass/{button}", f"/api/archive/{n}/djClass/{button}"]

    def _get(self, path: str, max_bytes: int = 256 * 1024) -> Tuple[int, Any]:
        """(HTTP ステータス, JSON) を返す。通信できなかったときは (0, None)、JSON でなければ (ステータス, None)"""
        headers = {"Content-Type": "application/json", "Accept": "application/json",
                   "User-Agent": "overmax-obs-bridge/1.1"}
        if self.token:
            headers["Authorization"] = self.token
        req = urllib.request.Request(self.api_base + path, headers=headers)
        try:
            with self._opener.open(req, timeout=10.0) as resp:
                status, raw = resp.status, resp.read(max_bytes)
        except urllib.error.HTTPError as e:  # エラーも JSON（success: false と errorCode）で返る
            status = e.code
            try:
                raw = e.read(256 * 1024)
            except Exception:  # noqa: BLE001
                raw = b""
        except Exception:  # noqa: BLE001 - 名前解決の失敗・タイムアウトなど
            return 0, None
        try:
            return status, json.loads(raw.decode("utf-8"))
        except ValueError:
            return status, None

    def fetch(self, button: int) -> Tuple[int, Optional[Dict[str, Any]]]:
        """DJ CLASS を取る。戻り値は _get と同じ"""
        paths = self._paths(button)
        status = 0
        for i in range(self._path_index, len(paths)):
            status, body = self._get(paths[i])
            if isinstance(body, dict) and ("success" in body or "errorCode" in body):
                self._path_index = i
                return status, body
            if status in (0, 429):
                break
        return status, None

    def fetch_records(self, button: int, since: Optional[str]) -> Tuple[int, Optional[Dict[str, Any]]]:
        """譜面ごとの記録（DJ POWER を含む）を取る。since（ISO 8601）を渡すと、それ以降に更新された記録だけ。戻り値は _get と同じ"""
        if self.token:
            path = f"/api/v2/open-token/archive/button/{button}"
        else:
            path = f"/api/v2/archive/{urllib.parse.quote(self.nickname, safe='')}/button/{button}"
        if since:
            path += "?" + urllib.parse.urlencode({"since": since})
        status, body = self._get(path, self.MAX_RECORDS_BYTES)
        return status, body if isinstance(body, dict) else None
