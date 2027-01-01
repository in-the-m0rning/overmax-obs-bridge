"""HTTP サーバー（OBS ブラウザソース用）"""

from __future__ import annotations

import hashlib
import json
import os
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Dict, Optional, Tuple, Type
from urllib.parse import urlsplit

from ..djclass import DJCLASS_TIERS
from ..paths import BUNDLE_DIR, SCRIPT_DIR, resource_file
from ..state import BridgeState
from .jacket import JacketStore, image_type
from .websocket import serve_state

LOCAL_HOSTS = ("127.0.0.1", "localhost", "::1")
EMBLEM_DIR_NAME = "djclass_emblems"      # エンブレム画像を置くフォルダ（SCRIPT_DIR の下。ゲームの画像なので同梱しない）

# 配信するファイル（web/）。パス → (ファイル名, Content-Type)。web/ にファイルを増やしたら、ここに足す
HTML = "text/html; charset=utf-8"
CSS = "text/css; charset=utf-8"
JS = "text/javascript; charset=utf-8"
OVERLAY_PATHS = ("/", "/overlay", "/overlay.html")  # 楽曲カード。--html で差し替えられる
WEB_FILES: Dict[str, Tuple[str, str]] = {
    # 配信レイアウト用の楽曲情報パネル（横・縦画面）
    "/panel": ("panel.html", HTML), "/panel.html": ("panel.html", HTML),
    "/panel-vertical": ("panel_vertical.html", HTML), "/panel_vertical.html": ("panel_vertical.html", HTML),
    # 今のボタン数の DJ CLASS（横・縦画面）
    "/djclass": ("djclass.html", HTML), "/djclass.html": ("djclass.html", HTML),
    "/djclass-vertical": ("djclass_vertical.html", HTML), "/djclass_vertical.html": ("djclass_vertical.html", HTML),
    # セッションの累計（DJ CLASS と同じ大きさ）
    "/session": ("session.html", HTML), "/session.html": ("session.html", HTML),
    # HTML から読み込む共通のファイル
    "/colors.css": ("colors.css", CSS),    # ボタン数・難易度・DLC などの色分け
    "/themes.css": ("themes.css", CSS),    # Windows 風の配信レイアウト用の見た目
    "/history.css": ("history.css", CSS),  # プレイ履歴（panel の横・縦）
    "/state.js": ("state.js", JS),      # 状態の受信
    "/common.js": ("common.js", JS),    # URL パラメータ・色分け・ジャケットなど、どの HTML でも使う処理
    "/history.js": ("history.js", JS),  # プレイ履歴（panel の横・縦）
    "/panel.js": ("panel.js", JS),      # panel の横・縦
    "/djclass.js": ("djclass.js", JS),  # djclass の横・縦
}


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


class BridgeHandler(BaseHTTPRequestHandler):
    """1 つの要求に応答する。状態などは make_handler が作るサブクラスが持つ（要求のたびに新しいインスタンスが作られるため）"""

    server_version = "OvermaxObsBridge/1.1"
    state: BridgeState
    jackets: JacketStore
    html_path: Optional[Path]  # --html で指定された、/ と /overlay で配る HTML

    def do_GET(self) -> None:  # noqa: N802
        if not is_own_page(self.headers.get("Host"), self.headers.get("Origin")):
            self._send_text(403, "ほかのサイトからは読み込めません")
            return
        path = self.path.split("?", 1)[0]
        if path in OVERLAY_PATHS:
            self._send_file(self.html_path or resource_file("web/overlay.html"), HTML)
        elif path in WEB_FILES:
            name, ctype = WEB_FILES[path]
            self._send_file(resource_file(f"web/{name}"), ctype)
        elif path == "/ws":  # 状態が変わるたびに /state.json と同じ内容を送る WebSocket
            serve_state(self, self.state)
        elif path == "/state.json":
            body = json.dumps(self.state.snapshot(), ensure_ascii=False).encode("utf-8")
            self._send(200, "application/json; charset=utf-8", body)
        elif path.startswith("/jacket/"):
            self._send_jacket(path[len("/jacket/"):])
        elif path.startswith("/emblem/"):
            self._send_emblem(path[len("/emblem/"):])
        else:
            self._send_text(404, "not found")

    def log_message(self, *_args) -> None:  # アクセスログは出さない
        pass

    def _send(self, status: int, ctype: str, body: bytes, cache: str = "no-store") -> None:
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", cache)
        self.end_headers()
        self.wfile.write(body)

    def _send_text(self, status: int, message: str) -> None:
        self._send(status, "text/plain; charset=utf-8", message.encode("utf-8"))

    def _send_file(self, file: Path, ctype: str) -> None:
        try:
            body = file.read_bytes()  # 毎回読み直すので HTML・CSS の編集はリロードで反映
        except OSError:
            self._send_text(500, f"{file} が見つかりません")
            return
        self._send(200, ctype, body)

    def _send_jacket(self, key: str) -> None:
        """/jacket/<song_id>.jpg（曲ごとに固定）または /jacket/current.jpg（今の曲）"""
        key = key[:-4] if key.endswith(".jpg") else key
        if key == "current":
            song = self.state.current_song()
            song_id, cache = (song or {}).get("song_id"), "no-store"
        else:
            song_id = int(key) if key.isdigit() else None
            cache = "max-age=86400"
        data = self.jackets.get(song_id) if isinstance(song_id, int) else None
        if data:
            self._send(200, image_type(data) or "image/jpeg", data, cache)
        else:
            self._send_text(404, "jacket not found")

    def _send_emblem(self, key: str) -> None:
        """/emblem/<ランクのキー>.png。ユーザーが djclass_emblems/ に置いた画像を配る（キーは決まったものだけ）"""
        key = key[:-4] if key.endswith(".png") else key
        data = b""
        if key in {k for k, _ in DJCLASS_TIERS}:
            try:
                data = (SCRIPT_DIR / EMBLEM_DIR_NAME / f"{key}.png").read_bytes()
            except OSError:
                pass
        ctype = image_type(data)
        if ctype:
            self._send(200, ctype, data, "max-age=60")
        else:
            self._send_text(404, "emblem not found")


def make_handler(state: BridgeState, html_path: Optional[Path], jackets: JacketStore) -> Type[BridgeHandler]:
    """HTTPServer に渡すハンドラーのクラスを作る"""
    return type("Handler", (BridgeHandler,), {"state": state, "html_path": html_path, "jackets": jackets})
