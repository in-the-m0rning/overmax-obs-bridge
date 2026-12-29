"""設定ファイル（bridge.ini・varchive.json）の読み込み"""

from __future__ import annotations

import argparse
import configparser
import json
import os
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

from .paths import SCRIPT_DIR
from .util import atomic_write, log

OVERMAX_EXE_NAME = "overmax.exe"
BRIDGE_CONFIG_NAME = "bridge.ini"        # Overmax の場所を書く設定ファイル。SCRIPT_DIR に置く（無ければひな形を作る）
VARCHIVE_CONFIG_NAME = "varchive.json"   # ニックネーム（とトークン）を書く設定ファイル。SCRIPT_DIR に置く

BRIDGE_CONFIG_TEMPLATE = """\
; Overmax → OBS ブリッジの設定ファイル（UTF-8 で保存。変更はブリッジを起動し直すと反映されます）

[bridge]
; overmax.exe のあるフォルダ。ブリッジの起動時に Overmax が起動していなければ、ここの overmax.exe を起動します。
; 例: overmax_dir = D:\\Games\\overmax
overmax_dir =
"""


def load_bridge_config(path: Path) -> Dict[str, str]:
    """bridge.ini の [bridge] の内容を返す。無ければひな形を作る。

    Windows のパスの \\ をそのまま書けるよう、JSON ではなく INI にしている（% も展開しないよう interpolation は使わない）"""
    try:
        text = path.read_text(encoding="utf-8-sig")  # メモ帳で保存すると BOM がつくことがある
    except FileNotFoundError:
        if atomic_write(path, BRIDGE_CONFIG_TEMPLATE):
            log(f"設定ファイルを作りました: {path}")
        return {}
    except (OSError, UnicodeDecodeError) as e:
        log(f"{path} を読み込めません（UTF-8 で保存されているか確認してください）: {e}")
        return {}
    ini = configparser.ConfigParser(delimiters=("=",), interpolation=None)
    try:
        ini.read_string(text)
    except configparser.Error as e:
        log(f"{path} の書き方に誤りがあるので使いません: {e}")
        return {}
    return dict(ini["bridge"]) if ini.has_section("bridge") else {}


def clean_overmax_dir(value: str) -> Optional[str]:
    """設定ファイルに書かれた Overmax の場所をフォルダのパスにそろえる（空なら None）。
    エクスプローラーの「パスのコピー」は overmax.exe 自体のパスを " で囲んだ形になるので、それも受け付ける"""
    value = os.path.expandvars(value.strip().strip('"').strip())
    if not value:
        return None
    path = SCRIPT_DIR / value  # 絶対パスならそのまま、相対パスなら設定ファイルのあるフォルダから
    return str(path.parent if path.name.lower() == OVERMAX_EXE_NAME else path)


def load_varchive_config(args: argparse.Namespace) -> Tuple[str, str, Optional[Path]]:
    """(ニックネーム, トークン, 読んだ設定ファイル) を返す。コマンドラインの指定が設定ファイルより優先。

    ニックネームは日本語・韓国語のことがあり、bat やショートカットに書くと cmd の文字コードで化けるので、
    UTF-8 の varchive.json に書いてもらう（メモ帳で保存すると BOM がつくので utf-8-sig で読む）
    """
    path = Path(args.varchive_config) if args.varchive_config else SCRIPT_DIR / VARCHIVE_CONFIG_NAME
    cfg: Dict[str, Any] = {}
    used: Optional[Path] = None
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
        if isinstance(data, dict):
            cfg, used = data, path
    except FileNotFoundError:
        pass
    except (OSError, ValueError) as e:
        log(f"{path} を読めません（{e}）。DJ CLASS と DJ POWER の表示は無効になります")
    nickname = (args.varchive_nickname or str(cfg.get("nickname") or "")).strip()
    token = (args.varchive_token or str(cfg.get("token") or "")).strip()
    return nickname, token, used
