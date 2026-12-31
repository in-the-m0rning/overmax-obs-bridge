"""HTTP サーバー（OBS ブラウザソース用）"""

from __future__ import annotations

import hashlib
import json
import os
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Optional
from urllib.parse import urlsplit

from ..djclass import DJCLASS_TIERS
from ..paths import BUNDLE_DIR, SCRIPT_DIR, resource_file
from ..state import BridgeState
from .jacket import JacketStore, image_type
from .websocket import serve_state

LOCAL_HOSTS = ("127.0.0.1", "localhost", "::1")
EMBLEM_DIR_NAME = "djclass_emblems"      # エンブレム画像を置くフォルダ（SCRIPT_DIR の下。ゲームの画像なので同梱しない）


class BridgeServer(ThreadingHTTPServer):
    """二重に起動したとき、2 つ目がポートを開けずに終わるようにした HTTP サーバー。

    http.server は SO_REUSEADDR を有効にする。Windows の SO_REUSEADDR は、他のプロセスが使っているポートも開けてしまうので、
    2 つのブリッジが動き続けて、プレイ記録などを両方が書いてしまう。Windows では無効にする（無効でも、終了した直後に起動し直せる）。
    Linux などでは、終了した直後に開けなくなるのを防ぐために必要で、使用中のポートは開けないので有効のままにする"""

    allow_reuse_address = os.name != "nt"
    daemon_threads = True
    # 既定の 5 では、いくつものソースが同時に読みにきたとき（履歴のジャケットは行数の分だけ同時に来る）に接続待ちがあふれ、
    # Windows では接続のやり直しで 0.5〜1.5 秒遅れる（実測: 同時 12〜24 接続。64 なら遅れない）
    request_queue_size = 64

    def handle_error(self, request, client_address) -> None:
        """OBS がソースを更新・終了して、応答の途中で接続を切るのは異常ではないので、エラーを出さない（既定では長いエラーがコンソールに出る）"""
        if not isinstance(sys.exc_info()[1], ConnectionError):
            super().handle_error(request, client_address)


def web_version(html_path: Optional[Path]) -> str:
    """配信する HTML・CSS・JS の中身から決まる値。ブリッジを新しくしたとき、開いたままの古いページが読み直す合図に使う（state.js）"""
    digest = hashlib.sha1()
    files = [resource_file(f"web/{name}") for name in sorted(p.name for p in (BUNDLE_DIR / "web").glob("*.*"))]
    for file in files + ([html_path] if html_path else []):
        try:
            digest.update(file.read_bytes())
        except OSError:
            pass
    return digest.hexdigest()[:12]


def is_own_page(host: Optional[str], origin: Optional[str]) -> bool:
    """このブリッジが配信したページからの要求か（引数は Host と Origin のヘッダー）。

    127.0.0.1 で待ち受けていても、同じ PC のブラウザで開いた外部のサイトからは要求が届く。ニックネームやプレイの内容を
    読まれないよう、WebSocket（CORS の制限を受けない）は Origin で、名前を 127.0.0.1 に向け直したサイト（DNS リバインディング）は
    Host で見分けて断る。ブラウザ以外（curl など）は Origin をつけないので、そのまま通る"""
    if host is None:
        return origin is None
    try:
        name = urlsplit(f"//{host}").hostname
    except ValueError:
        return False
    return name in LOCAL_HOSTS and origin in (None, f"http://{host}")


def make_handler(state: BridgeState, html_path: Optional[Path], jackets: JacketStore):
    class Handler(BaseHTTPRequestHandler):
        server_version = "OvermaxObsBridge/1.1"

        def _send(self, status: int, ctype: str, body: bytes, cache: str = "no-store") -> None:
            self.send_response(status)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", cache)
            self.end_headers()
            self.wfile.write(body)

        def _send_jacket(self, key: str) -> None:
            # /jacket/<song_id>.jpg（曲ごとに固定）または /jacket/current.jpg（今の曲）
            key = key[:-4] if key.endswith(".jpg") else key
            if key == "current":
                song = state.current_song()
                song_id, cache = (song or {}).get("song_id"), "no-store"
            else:
                song_id = int(key) if key.isdigit() else None
                cache = "max-age=86400"
            data = jackets.get(song_id) if isinstance(song_id, int) else None
            if data:
                self._send(200, image_type(data) or "image/jpeg", data, cache)
            else:
                self._send(404, "text/plain; charset=utf-8", b"jacket not found")

        def _send_emblem(self, key: str) -> None:
            # /emblem/<ランクのキー>.png。ユーザーが djclass_emblems/ に置いた画像を配る（キーは決まったものだけ）
            key = key[:-4] if key.endswith(".png") else key
            if key not in {k for k, _ in DJCLASS_TIERS}:
                self._send(404, "text/plain; charset=utf-8", b"emblem not found")
                return
            try:
                data = (SCRIPT_DIR / EMBLEM_DIR_NAME / f"{key}.png").read_bytes()
            except OSError:
                data = b""
            if image_type(data):
                self._send(200, image_type(data) or "image/png", data, "max-age=60")
            else:
                self._send(404, "text/plain; charset=utf-8", b"emblem not found")

        def _send_file(self, file: Path, ctype: str = "text/html; charset=utf-8") -> None:
            try:
                body = file.read_bytes()  # 毎回読み直すので HTML・CSS の編集はリロードで反映
            except OSError:
                self._send(500, "text/plain; charset=utf-8", f"{file} が見つかりません".encode("utf-8"))
                return
            self._send(200, ctype, body)

        def do_GET(self) -> None:  # noqa: N802
            if not is_own_page(self.headers.get("Host"), self.headers.get("Origin")):
                self._send(403, "text/plain; charset=utf-8", "ほかのサイトからは読み込めません".encode("utf-8"))
                return
            path = self.path.split("?", 1)[0]
            if path in ("/", "/overlay", "/overlay.html"):
                self._send_file(html_path or resource_file("web/overlay.html"))
            elif path in ("/panel", "/panel.html"):  # 配信レイアウト用の楽曲情報パネル
                self._send_file(resource_file("web/panel.html"))
            elif path in ("/panel-vertical", "/panel_vertical.html"):  # 縦画面（デュアルフォーマット）用の楽曲情報パネル
                self._send_file(resource_file("web/panel_vertical.html"))
            elif path in ("/djclass", "/djclass.html"):  # 今のボタン数の DJ CLASS
                self._send_file(resource_file("web/djclass.html"))
            elif path in ("/djclass-vertical", "/djclass_vertical.html"):  # 縦画面用の DJ CLASS
                self._send_file(resource_file("web/djclass_vertical.html"))
            elif path in ("/session", "/session.html"):  # セッションの累計（DJ CLASS と同じ大きさ）
                self._send_file(resource_file("web/session.html"))
            elif path == "/colors.css":  # ボタン数・難易度・DLC の色分け（すべての HTML で共通）
                self._send_file(resource_file("web/colors.css"), "text/css; charset=utf-8")
            elif path == "/themes.css":  # Windows 風の配信レイアウト用の見た目（パネルで共通）
                self._send_file(resource_file("web/themes.css"), "text/css; charset=utf-8")
            elif path == "/state.js":  # 状態の受信（すべての HTML で共通）
                self._send_file(resource_file("web/state.js"), "text/javascript; charset=utf-8")
            elif path == "/ws":  # 状態が変わるたびに /state.json と同じ内容を送る WebSocket
                serve_state(self, state)
            elif path == "/state.json":
                body = json.dumps(state.snapshot(), ensure_ascii=False).encode("utf-8")
                self._send(200, "application/json; charset=utf-8", body)
            elif path.startswith("/jacket/"):
                self._send_jacket(path[len("/jacket/"):])
            elif path.startswith("/emblem/"):  # DJ CLASS のエンブレム（djclass_emblems/ に置いたもの）
                self._send_emblem(path[len("/emblem/"):])
            else:
                self._send(404, "text/plain; charset=utf-8", b"not found")

        def log_message(self, *_args) -> None:  # アクセスログは出さない
            pass

    return Handler
