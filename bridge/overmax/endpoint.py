"""Overmax のフォルダと IPC エンドポイントの解決"""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
from typing import Optional, Tuple

from ..paths import SCRIPT_DIR

DEFAULT_OVERMAX_PORT = 30110


def overmax_dirs(overmax_dir: Optional[str]) -> list:
    """Overmax のフォルダの候補（ポータブル版・インストール版の両方）。先にあるものほど優先"""
    dirs = []
    if overmax_dir:
        dirs.append(Path(overmax_dir))
    env_dir = os.environ.get("OVERMAX_DATA_DIR", "").strip()
    if env_dir:
        dirs.append(Path(env_dir))
    local_appdata = os.environ.get("LOCALAPPDATA", "").strip()
    if local_appdata:
        dirs.append(Path(local_appdata) / "Overmax")
    dirs.append(SCRIPT_DIR)
    dirs.append(Path.cwd())
    return dirs


def endpoint_candidates(overmax_dir: Optional[str]) -> list:
    """cache/ipc_endpoint.json の候補パス"""
    return [d / "cache" / "ipc_endpoint.json" for d in overmax_dirs(overmax_dir)]


def resolve_endpoint(args: argparse.Namespace) -> Tuple[str, int, str]:
    """(host, port, 説明) を返す。--overmax-port 指定時はそれを優先。"""
    if args.overmax_port:
        return "127.0.0.1", args.overmax_port, "--overmax-port"

    found = []
    for path in endpoint_candidates(args.overmax_dir):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            host, port = data["host"], int(data["port"])
            if isinstance(host, str) and host and port > 0:
                found.append((path.stat().st_mtime, host, port, str(path)))
        except (OSError, ValueError, TypeError, KeyError):  # 読めない・JSON でない・中身の形が違うファイルは使わない
            continue
    if found:
        found.sort(reverse=True)  # 一番新しく書かれたファイルを採用
        _, host, port, src = found[0]
        return host, port, src
    return "127.0.0.1", DEFAULT_OVERMAX_PORT, "既定値"
