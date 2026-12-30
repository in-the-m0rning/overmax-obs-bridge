"""状態の変化をブラウザソースにすぐ知らせる WebSocket（標準ライブラリだけで書いた、送信専用の最小限の実装）

SSE やロングポーリングは、Chromium が同じホストへの HTTP 接続を 6 本までに制限しているので使えない。OBS のブラウザソースは
すべて 1 つのブラウザとして動くため、ソースが 6 つを超えると残りのソースの通信が止まる。WebSocket はこの制限を受けない。
"""

from __future__ import annotations

import base64
import hashlib
import json
import select
import socket
import struct
from http.server import BaseHTTPRequestHandler

from ..state import BridgeState

HANDSHAKE_GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"  # RFC 6455 で決められた値
OP_TEXT = 0x1
OP_CLOSE = 0x8
SEND_TIMEOUT = 10.0  # 送れないまま（ブラウザが固まっているなど）この秒数たったら切断する
CHECK_INTERVAL = 1.0  # 状態が変わらないあいだ、切断されていないか確かめる間隔（秒）


def accept_key(key: str) -> str:
    return base64.b64encode(hashlib.sha1((key + HANDSHAKE_GUID).encode("ascii", "replace")).digest()).decode("ascii")


def encode_frame(opcode: int, payload: bytes) -> bytes:
    """分割なし・マスクなし（サーバーから送るときの決まり）のフレーム"""
    head = bytes([0x80 | opcode])
    size = len(payload)
    if size < 126:
        head += bytes([size])
    elif size < 0x10000:
        head += struct.pack("!BH", 126, size)
    else:
        head += struct.pack("!BQ", 127, size)
    return head + payload


def client_closed(conn: socket.socket, buf: bytearray) -> bool:
    """ブラウザから届いているデータを読み、接続が閉じられた（閉じようとしている）かを返す。待たない。

    HTML 側は何も送らないので、届くのは閉じるときのフレームだけ。それ以外の小さなフレームは読み捨てる
    """
    if select.select([conn], [], [], 0)[0]:
        data = conn.recv(4096)
        if not data:
            return True
        buf += data
    while len(buf) >= 2:
        size = buf[1] & 0x7F
        if size > 125:
            return True  # 長いデータが届くことはないので、受け取らずに閉じる
        total = 2 + (4 if buf[1] & 0x80 else 0) + size  # ブラウザからのフレームには 4 バイトのマスクがつく
        if len(buf) < total:
            break
        opcode = buf[0] & 0x0F
        del buf[:total]
        if opcode == OP_CLOSE:
            return True
    return False


def serve_state(handler: BaseHTTPRequestHandler, state: BridgeState) -> None:
    """接続を WebSocket に切り替え、閉じられるまで、状態が変わるたびに /state.json と同じ内容を送る"""
    handler.close_connection = True
    key = handler.headers.get("Sec-WebSocket-Key")
    if handler.headers.get("Upgrade", "").lower() != "websocket" or not key:
        handler.send_error(400)
        return
    conn = handler.connection
    buf = bytearray()
    seen = -1
    try:
        conn.settimeout(SEND_TIMEOUT)
        # 続けて送ったときに、前の分の受信確認を待って遅れないようにする
        conn.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        # send_response は HTTP/1.0 と書く（ブラウザが受け付けない）ので、直接書く
        conn.sendall(("HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
                      f"Sec-WebSocket-Accept: {accept_key(key)}\r\n\r\n").encode("ascii"))
        while not client_closed(conn, buf):
            if state.wait_change(seen, CHECK_INTERVAL):
                snap = state.snapshot()
                seen = snap["version"]
                conn.sendall(encode_frame(OP_TEXT, json.dumps(snap, ensure_ascii=False).encode("utf-8")))
        conn.sendall(encode_frame(OP_CLOSE, b""))
    except OSError:  # ソースの更新・終了で切れるのは異常ではない。HTML 側がつなぎ直す
        pass
