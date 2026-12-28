#!/usr/bin/env python3
"""
Overmax -> OBS ブリッジ

Overmax のローカル IPC (SSE `GET /events` + JSON-RPC `POST /rpc`) を受信し、
OBS で使える形に変換して出力します。

  1. ブラウザソース用:  http://127.0.0.1:30250/          (overlay.html を配信)
                        http://127.0.0.1:30250/state.json (現在の楽曲情報 JSON)
                        http://127.0.0.1:30250/jacket/<song_id>.jpg (ジャケット画像)
  2. テキストソース用:  obs_text/*.txt                    (変更時のみ上書き)
  3. 画像ソース用:      obs_text/jacket.jpg               (現在の曲のジャケット)

ジャケット画像は V-Archive から曲ごとに 1 回だけダウンロードし、jacket_cache/ に保存します。
jackets/<song_id>.jpg を置くと、その画像が優先されます（V-Archive に無い曲の差し替え用）。

Overmax の IPC は SSE 応答に CORS ヘッダーを付けないため、OBS のブラウザソースから
直接 /events に接続するとブラウザ側でブロックされます。このスクリプトが同一オリジンで
HTML と JSON を配信することでその問題を回避します。

  4. プレイ記録:        play_records.csv                  (リザルト画面に入るたびに 1 プレイ 1 行で追記)
  5. スクリーンショット: screenshots/*.png                (NEW RECORD のときのリザルト画面)
  6. DJ CLASS:          http://127.0.0.1:30250/djclass    (今のボタン数の DJ CLASS。V-Archive Open API から取得。
                                                           varchive.json にニックネームを書いたときだけ。
                                                           縦画面用は /djclass-vertical)
  7. 譜面ごとの DJ POWER: 楽曲情報のパネルに表示             (V-Archive Open API から取得。DJ CLASS と同じ設定で有効になる)
  8. セッションの累計:  http://127.0.0.1:30250/session    (起動してから叩いたノート数・累計の RATE・判定ごとの割合。OCR が使えるときだけ)

必要なもの: Python 3.8 以降（追加パッケージ不要）
プレイ記録にスコア・判定数・DJ POWER を入れる場合のみ requirements-ocr.txt のパッケージが必要（result_ocr.py）

使い方:
  python overmax_obs_bridge.py
  python overmax_obs_bridge.py --overmax-port 30110                  # ポートを直接指定

設定ファイル: bridge.ini（無ければ起動時にひな形を作る）の overmax_dir に overmax.exe のあるフォルダを書くと、
              Overmax が起動していないときにブリッジが起動する
"""

from __future__ import annotations

import argparse
import configparser
import csv
import io
import json
import os
import re
import subprocess
import sys
import threading
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Dict, Iterator, Optional, Tuple

try:  # リザルト画面の OCR（任意機能。必要なパッケージが無くても import 自体は成功する）
    import result_ocr
except ImportError:
    result_ocr = None

PROTOCOL_ID = "overmax-ipc/1"
DEFAULT_OVERMAX_PORT = 30110
DEFAULT_BRIDGE_PORT = 30250
OVERMAX_EXE_NAME = "overmax.exe"
BRIDGE_CONFIG_NAME = "bridge.ini"        # Overmax の場所を書く設定ファイル。SCRIPT_DIR に置く（無ければひな形を作る）
# ブリッジが Overmax を起動したあと、この秒数は「接続できません」の警告を出さずに待つ（Overmax は起動時に更新を確かめる）
OVERMAX_START_WAIT = 30.0
# 楽曲情報（RPC get_song_info）を取得できなかったときの再試行の間隔（秒）。失敗のたびに倍にし、上限で止める
INFO_RETRY_BASE = 0.5
INFO_RETRY_MAX = 10.0
# ジャケットの取得に失敗したときの再試行の間隔（秒）。通信の失敗は倍にしながら短い間隔で、
# 404 など画像が無いと分かったときは長い間隔で再試行する
JACKET_RETRY_BASE = 3.0
JACKET_RETRY_MAX = 120.0
JACKET_MISSING_RETRY = 600.0
# Overmax 作者のジャケット DB 生成スクリプト (orphera/overmax-image-db) と同じ取得元
DEFAULT_JACKET_URL = "https://v-archive.net/s3/images/jackets/{song_id}.jpg"
# DJ CLASS の取得元（V-Archive Open API。https://github.com/djmax-in/openapi/wiki）
DEFAULT_VARCHIVE_API = "https://v-archive.net"
VARCHIVE_CONFIG_NAME = "varchive.json"   # ニックネーム（とトークン）を書く設定ファイル。SCRIPT_DIR に置く
DJCLASS_MODES = ("4B", "5B", "6B", "8B")
DEFAULT_DJCLASS_INTERVAL = 60.0         # V-Archive に全ボタンを問い合わせ直す間隔（秒）
# DJ CLASS のランク（上から順）。キーは HTML の data-tier（colors.css の文字色）と、
# エンブレム画像 djclass_emblems/{キー}.png の名前に使う
DJCLASS_TIERS = (
    ("lord", "THE LORD OF DJMAX"), ("beat-maestro", "BEAT MAESTRO"), ("showstopper", "SHOWSTOPPER"),
    ("headliner", "HEADLINER"), ("trend-setter", "TREND SETTER"), ("professional", "PROFESSIONAL"),
    ("high-class", "HIGH CLASS"), ("pro-dj", "PRO DJ"), ("middleman", "MIDDLEMAN"), ("street-dj", "STREET DJ"),
    ("rookie", "ROOKIE"), ("amateur", "AMATEUR"), ("trainee", "TRAINEE"), ("beginner", "BEGINNER"),
)
# 曲名・作曲者の表記の置き換え（Overmax が返す V-Archive の韓国語表記 → ゲームの日本語環境の表記）。
# SCRIPT_DIR（exe の横）にあればそれを、無ければ同梱したものを使う。保存すると次に曲を認識したときから反映する
SONG_TITLES_NAME = "song_titles.json"
HANGUL_RE = re.compile(r"[\u1100-\u11ff\u3130-\u318f\uac00-\ud7af]")
EMBLEM_DIR_NAME = "djclass_emblems"      # エンブレム画像を置くフォルダ（SCRIPT_DIR の下。ゲームの画像なので同梱しない）


def dj_class_tier(name: Any) -> Optional[str]:
    """V-Archive の DJ CLASS（"HIGH CLASS II" など）からランクのキー（"high-class"）を決める。
    段階の数字（II・3 など）や空白・大文字小文字の違いは無視し、ランク名で始まるかで判断する"""
    if not isinstance(name, str):
        return None
    norm = re.sub(r"[^A-Z]", "", name.upper())
    if norm.startswith("THELORD"):
        return "lord"
    for key, label in sorted(DJCLASS_TIERS, key=lambda t: -len(t[1])):  # 長い名前から（PRO DJ と PROFESSIONAL など）
        if norm.startswith(re.sub(r"[^A-Z]", "", label)):
            return key
    return None
# exe（PyInstaller）で動かすときは __file__ が一時展開フォルダを指すので、exe のあるフォルダを基準にする。
# 出力ファイル（obs_text/ など）と jackets/・cache/ の探索はこのフォルダで行う
FROZEN = getattr(sys, "frozen", False)
SCRIPT_DIR = Path(sys.executable if FROZEN else __file__).resolve().parent
# exe に同梱した HTML・CSS の場所（スクリプトで動かすときは SCRIPT_DIR と同じ）
BUNDLE_DIR = Path(getattr(sys, "_MEIPASS", SCRIPT_DIR))


def resource_file(name: str) -> Path:
    """配信する HTML・CSS。SCRIPT_DIR（exe の横）にあればそれを、無ければ exe に同梱したものを使う"""
    local = SCRIPT_DIR / name
    return local if local.exists() else BUNDLE_DIR / name

# Windows のシステムプロキシ設定に localhost 通信が巻き込まれないよう、プロキシを無効化
OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))

# 収録DLC の表示名（V-Archive の DLC コード → 省略しない正式名）。
# Overmax の cache/dlcs.json はポータブル版だと見つからないことがあり、名前も一部が省略形（EMOTIONAL S. など）なので、
# ここにあるパックはこの名前を優先する。ここに無い新しいパックは dlcs.json の名前、それも無ければコードを表示する
DLC_FULL_NAMES = {
    "R": "RESPECT", "RV": "RESPECT/V", "CP": "CLEAR PASS",
    "P1": "PORTABLE 1", "P2": "PORTABLE 2", "P3": "PORTABLE 3",
    "TR": "TRILOGY", "CE": "CLAZZIQUAI EDITION", "BS": "BLACK SQUARE", "ES": "EMOTIONAL SENSE",
    "T1": "TECHNIKA 1", "T2": "TECHNIKA 2", "T3": "TECHNIKA 3", "TQ": "TECHNIKA TUNE & Q",
    "VE": "V EXTENSION", "VE2": "V EXTENSION 2", "VE3": "V EXTENSION 3",
    "VE4": "V EXTENSION 4", "VE5": "V EXTENSION 5",
    "VL": "V LIBERTY", "VL2": "V LIBERTY 2", "VL3": "V LIBERTY 3",
    "VL4": "V LIBERTY 4", "VL5": "V LIBERTY 5",
    "VS1": "V STAGE", "VS2": "V STAGE 2", "VS3": "V STAGE 3",
    "VS4": "V STAGE 4", "VS5": "V STAGE 5",
    "PLI1": "TRIBUTE Vol.1", "PLI2": "64514 Part.1", "PLI3": "TRIBUTE Vol.2", "PLI4": "64514 Part.2",
    "GC": "GROOVE COASTER", "GG": "GUILTY GEAR", "CY": "CYTUS", "DM": "DEEMO",
    "CHU": "CHUNITHM", "GF": "GIRLS' FRONTLINE", "ESTI": "ESTIMATE", "NXN": "NEXON",
    "MD": "MUSE DASH", "EZ2": "EZ2ON", "MAP": "MAPLESTORY", "FAL": "FALCOM", "TEK": "TEKKEN",
    "BA": "BLUE ARCHIVE", "ARC": "ARCAEA", "OGK": "O.N.G.E.K.I", "DNF": "DUNGEON & FIGHTER",
}


def log(msg: str) -> None:
    print(f"[{time.strftime('%H:%M:%S')}] {msg}", flush=True)


def make_output_safe() -> None:
    """出力をファイルやパイプにリダイレクトすると文字コードが cp932 などになり、⚙ のような文字で print が
    例外を出す（ログを出したスレッドごと止まり、Overmax に再接続しなくなる）。表せない文字は ? にして出力を続ける"""
    for stream in (sys.stdout, sys.stderr):
        if not isinstance(stream, io.TextIOWrapper):  # 出力先が無い（None）・reconfigure の無いストリーム
            continue
        try:
            stream.reconfigure(errors="replace")
        except (ValueError, OSError):
            pass


# ─────────────────────────────────────────────────────────────────────────────
# Overmax エンドポイントの解決
# ─────────────────────────────────────────────────────────────────────────────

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
        new: Dict[str, Dict[str, str]] = {}
        for k, v in data.items():
            if not isinstance(k, str) or k.startswith("_"):
                continue
            if isinstance(v, str):
                v = {"title": v}
            if not isinstance(v, dict):
                continue
            entry = {f: v[f] for f in ("title", "composer") if isinstance(v.get(f), str) and v[f].strip()}
            if entry:
                new[self._key(k)] = entry
        self._map = new
        self._warned.clear()
        log(f"曲名の置き換え: {len(new)} 曲（{path}）")

    def apply(self, song_id: int, title: str, composer: Optional[str]) -> Tuple[str, Optional[str]]:
        with self._lock:
            self._reload_if_changed()
            entry = self._map.get(str(song_id)) or self._map.get(self._key(title)) or {}
            if not entry and HANGUL_RE.search(title) and song_id not in self._warned:
                self._warned.add(song_id)
                log(f"曲名の置き換えなし: {title}（song_id {song_id}）。{SONG_TITLES_NAME} に追加すると表記を変えられます")
        return entry.get("title", title), entry.get("composer", composer)


def load_dlc_names(args: argparse.Namespace) -> Dict[str, str]:
    """Overmax が保存している V-Archive の DLC 一覧（cache/dlcs.json）から、コード→収録パック名の対応を作る"""
    found = []
    for endpoint in endpoint_candidates(args.overmax_dir):
        path = endpoint.with_name("dlcs.json")
        try:
            found.append((path.stat().st_mtime, path))
        except OSError:
            continue
    for _, path in sorted(found, reverse=True):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        names = {}
        for d in data if isinstance(data, list) else []:
            if isinstance(d, dict) and d.get("dlcCode") and d.get("dlcName"):
                names[str(d["dlcCode"])] = str(d["dlcName"])
        if names:
            return names
    return {}


def resolve_endpoint(args: argparse.Namespace) -> Tuple[str, int, str]:
    """(host, port, 説明) を返す。--overmax-port 指定時はそれを優先。"""
    if args.overmax_port:
        return "127.0.0.1", args.overmax_port, "--overmax-port"

    found = []
    for path in endpoint_candidates(args.overmax_dir):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if data.get("host") and data.get("port"):
            try:
                found.append((path.stat().st_mtime, data["host"], int(data["port"]), str(path)))
            except OSError:
                pass
    if found:
        found.sort(reverse=True)  # 一番新しく書かれたファイルを採用
        _, host, port, src = found[0]
        return host, port, src
    return "127.0.0.1", DEFAULT_OVERMAX_PORT, "既定値"


# ─────────────────────────────────────────────────────────────────────────────
# Overmax の起動（ブリッジの起動時に Overmax が動いていなければ起動する）
# ─────────────────────────────────────────────────────────────────────────────

def process_running(image_name: str) -> Optional[bool]:
    """その名前の実行ファイル（overmax.exe）が動いているか。Windows の tasklist で調べ、調べられなければ None"""
    # 名前だけで呼ぶとカレントフォルダなどの同名ファイルを先に探すので、System32 のものを直接指定する
    tasklist = Path(os.environ.get("SystemRoot") or r"C:\Windows") / "System32" / "tasklist.exe"
    try:
        out = subprocess.run(
            [str(tasklist), "/FI", f"IMAGENAME eq {image_name}", "/FO", "CSV", "/NH"],
            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=15,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout
    except (OSError, subprocess.SubprocessError):
        return None
    # 動いていれば "overmax.exe","1234",… の行、いなければ「情報: …」の 1 行だけ（Windows の言語の文字コード）
    return f'"{image_name.lower()}"' in out.decode("ascii", errors="replace").lower()


def find_overmax_exe(overmax_dir: Optional[str]) -> Optional[Path]:
    """overmax.exe の場所。bridge.ini の overmax_dir（--overmax-dir）、%LOCALAPPDATA%\\Overmax、ブリッジと同じフォルダなどの順に探す"""
    for d in overmax_dirs(overmax_dir):
        exe = d / OVERMAX_EXE_NAME
        if exe.is_file():
            return exe.resolve()
    return None


def launch_overmax(exe: Path) -> None:
    """Overmax を起動する。ブリッジのコンソールから切り離すので、ブリッジを閉じても Overmax は終了しない。
    exe 版（PyInstaller）の設定は Overmax に引き継がせない:
    ・SetDllDirectoryW: ブートローダーが一時展開フォルダ（_MEIPASS）を DLL の検索先にしていて、子プロセスにも
      引き継がれる。Overmax がそこの DLL（vcruntime140.dll など）を読み込むと、ブリッジを閉じたあと一時フォルダを消せない
    ・_PYI_* の環境変数: Overmax から PyInstaller 製のプログラムが起動されたとき、それが自分を exe 版の子プロセスと取り違える
    main() から他のスレッドを動かす前に呼ぶ（DLL の検索先はプロセス全体の設定なので、外している間に他の処理が DLL を読まないように）"""
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith("_PYI_")}
    flags = getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
    import ctypes
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.GetDllDirectoryW.argtypes = [ctypes.c_uint32, ctypes.c_wchar_p]
    k32.GetDllDirectoryW.restype = ctypes.c_uint32
    k32.SetDllDirectoryW.argtypes = [ctypes.c_wchar_p]
    k32.SetDllDirectoryW.restype = ctypes.c_int
    buf = ctypes.create_unicode_buffer(32768)
    n = k32.GetDllDirectoryW(len(buf), buf)
    saved = buf.value if 0 < n < len(buf) else ""
    if saved:
        k32.SetDllDirectoryW(None)
    try:
        subprocess.Popen([str(exe)], cwd=str(exe.parent), env=env, creationflags=flags, close_fds=True,
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    finally:
        if saved:
            k32.SetDllDirectoryW(saved)


def start_overmax_if_needed(args: argparse.Namespace) -> bool:
    """Overmax が動いていなければ起動する。起動したら True"""
    if args.no_overmax_launch or os.name != "nt":
        return False
    running = process_running(OVERMAX_EXE_NAME)
    if running is None:
        log("Overmax が起動しているか確認できなかったので、Overmax は起動しません")
        return False
    if running:
        return False
    exe = find_overmax_exe(args.overmax_dir)
    if exe is None:
        where = f"指定されたフォルダ（{args.overmax_dir}）" if args.overmax_dir else "自動探索したフォルダ"
        log(f"Overmax が起動していません。{where}に {OVERMAX_EXE_NAME} が無いので、ブリッジからは起動しません")
        config = SCRIPT_DIR / BRIDGE_CONFIG_NAME
        log(f"  → フォルダの指定（{config} の overmax_dir か --overmax-dir）を確かめてください" if args.overmax_dir else
            f"  → {config} の overmax_dir に {OVERMAX_EXE_NAME} のあるフォルダを書くと、ブリッジの起動時に Overmax も起動します")
        return False
    try:
        launch_overmax(exe)
    except OSError as e:
        log(f"Overmax を起動できません（{exe}）: {e}")
        return False
    log(f"Overmax を起動しました: {exe}  （接続できるまで待ちます）")
    return True


# ─────────────────────────────────────────────────────────────────────────────
# 共有状態
# ─────────────────────────────────────────────────────────────────────────────

CHART_KEYS = ("song_id", "mode", "diff")
SELECT_SCENES = ("Freestyle", "Online", "OpenMatch", "LadderMatch")
PLAY_SCENES = ("Gameplay", "Paused")
# 選曲画面から Unknown がこの秒数続いたらプレイ中とみなす（プレイ画面を認識できない環境向け。0 でしない）。
# Overmax はゲームのウィンドウが非アクティブになると Unknown を送ってキャプチャを止めるので、有効にすると、
# 選曲画面のまま OBS やブラウザを操作しているだけでプレイ中になってしまう。そのため既定では使わない
DEFAULT_SELECT_GRACE = 0.0
# NEW RECORD のスコアは、譜面の DJ POWER が分かるまで見せずに待ち、同時に表示する（OCR と V-Archive の設定があるとき）。
# DJ POWER は OCR で読むので、Overmax から届くスコアより 5〜6 秒ほど遅れて分かるため
RESULT_HOLD_MAX = 10.0   # この秒数を過ぎたら、DJ POWER を待たずにスコアを出す
RESULT_HOLD_LEFT = 5.0   # DJ POWER を読めないままリザルト画面を抜けたとき、V-Archive から取れるのを待つ秒数


# 譜面 1 つ分の (DJ POWER, その譜面の最大値)。分からない値は None
DjPower = Tuple[Optional[float], Optional[float]]


def chart_key(d: Optional[Dict[str, Any]]) -> Optional[Tuple[Any, ...]]:
    return tuple(d.get(k) for k in CHART_KEYS) if d else None


class BridgeState:
    def __init__(self, select_grace: float = DEFAULT_SELECT_GRACE) -> None:
        self._lock = threading.Lock()
        # リザルト画面に入ったこと（result_seq の変化）を PlayRecorder にすぐ知らせるための条件変数
        self._result_cond = threading.Condition(self._lock)
        self._now = time.monotonic  # テストで差し替えられるように
        self.select_grace = select_grace
        self.connected = False
        self.overmax_url: Optional[str] = None
        self.scene = "Unknown"
        # 画面認識が一瞬 Unknown になっても表示が戻らないよう、最後に認識できた画面を覚えておく
        self.display_scene = "Unknown"
        self.scene_since = self._now()
        # 見出し用の大まかな状態: select（選曲中）/ play（プレイ中）/ result / unknown
        self.phase = "unknown"
        self.song: Optional[Dict[str, Any]] = None
        self.result: Optional[Dict[str, Any]] = None
        # プレイ開始時点の自己ベスト（リザルトで NEW RECORD を判定する基準）
        self.baseline: Optional[Dict[str, Any]] = None
        # リザルト画面に入るたびに 1 増える番号（プレイ記録を 1 プレイにつき 1 回だけ書くための目印）
        self.result_seq = 0
        self.result_entered_ms = 0
        # NEW RECORD のスコアを DJ POWER と同時に出すための保留（_update_hold_locked）。保留中も song・result には
        # 新しい値を入れておき、snapshot() で見せる値だけを前のままにする（判定やプレイ記録には新しい値が要るため）
        self.hold_enabled = False
        self._hold: Optional[Dict[str, Any]] = None
        self._hold_done_seq = 0  # PlayRecorder が読み終えた（か諦めた）リザルトの番号。これ以前のリザルトでは保留しない
        # NEW RECORD のリザルトから選曲画面に戻った回数と、そのリザルトのボタン数（DJ CLASS を取り直す合図）
        self.pb_return_seq = 0
        self.pb_return_mode: Optional[str] = None
        # DJ CLASS（V-Archive）。ボタン数（"4B" など）ごとに持つ。enabled はニックネームかトークンが設定されているとき
        self.dj_class_enabled = False
        self.dj_class_nickname: Optional[str] = None
        self.dj_class: Dict[str, Dict[str, Any]] = {}
        # 譜面ごとの DJ POWER（V-Archive）。ボタン数 → {(song_id, 難易度): (DJ POWER, その譜面の最大値)}
        self.dj_powers: Dict[str, Dict[Tuple[Any, Any], DjPower]] = {}
        # レベルごとの DJ POWER の最大値。(SC か, レベル) → 最大値。V-Archive はプレイした譜面しか返さないので、
        # 取れた記録から集めておき、記録の無い譜面の最大値に使う（最大値は SC かどうかとレベルだけで決まる）
        self.dj_power_limits: Dict[Tuple[bool, Any], float] = {}
        # 最後に見た譜面のボタン数（曲が検出されていないあいだも、DJ CLASS の表示を続けるため）
        self.last_mode: Optional[str] = None
        # セッション（ブリッジを起動してから終了するまで）の判定数の累計。PlayRecorder が OCR で読んだ値を足していく
        self.session_enabled = False  # OCR の準備ができているか（できていなければ判定数が分からない）
        self.session_started_ms = int(time.time() * 1000)
        self.session_plays = 0   # 累計に入れたプレイの数
        self.session_missed = 0  # リザルト画面を読み取れず、累計に入っていないプレイの数
        self.session_judge: Dict[str, int] = {name: 0 for name in JUDGE_COLUMNS}
        self.version = 0
        self.updated_ms = 0

    def _touch(self) -> None:
        self.version += 1
        self.updated_ms = int(time.time() * 1000)

    def set_connection(self, connected: bool, url: Optional[str]) -> None:
        with self._lock:
            if self.connected != connected or self.overmax_url != url:
                self.connected, self.overmax_url = connected, url
                self._touch()

    def _baseline_from_song(self) -> Optional[Dict[str, Any]]:
        if not self.song:
            return None
        return {"key": chart_key(self.song), "best_rate": self.song.get("best_rate"),
                "best_known": bool(self.song.get("best_known"))}

    def set_scene(self, scene: str) -> None:
        with self._lock:
            if scene != self.scene:
                self.scene = scene
                self.scene_since = self._now()
                if scene != "Unknown":
                    if scene in SELECT_SCENES and self.display_scene.startswith("Result"):
                        # 自己ベストを更新したリザルトから戻ったら、DJ CLASS を取り直す合図を出す（リザルトを消す前に見る）
                        if self.result and self.result.get("is_pb"):
                            self.pb_return_seq += 1
                            mode = self.result.get("mode")
                            self.pb_return_mode = mode if mode in DJCLASS_MODES else self.last_mode
                        # リザルトから選曲画面に戻ったら、そのプレイは終わり（同じ譜面の次のプレイに持ち越さない）
                        self.result = None
                        self.baseline = None
                    # 起動直後にすでにリザルト画面だった場合（プレイを見ていない）は数えない
                    if (scene.startswith("Result") and not self.display_scene.startswith("Result")
                            and self.display_scene != "Unknown"):
                        self.result_seq += 1
                        self.result_entered_ms = int(time.time() * 1000)
                        self._result_cond.notify_all()
                    self.display_scene = scene
                self._update_phase_locked()
                self._touch()

    def _compute_phase(self) -> str:
        if self.display_scene.startswith("Result"):
            return "result"
        if self.scene in SELECT_SCENES:
            return "select"
        if self.scene in PLAY_SCENES:
            return "play"
        # Unknown: ゲームのウィンドウが非アクティブなだけのことが多いので、最後に認識できた画面のままとみなす。
        # select_grace が 0 より大きいときだけ、選曲画面から一定時間続いたらプレイ中とみなす
        if self.display_scene in SELECT_SCENES:
            if self.select_grace > 0 and self._now() - self.scene_since >= self.select_grace:
                return "play"
            return "select"
        if self.display_scene in PLAY_SCENES:
            return "play"
        return "unknown"

    def _update_phase_locked(self) -> bool:
        phase = self._compute_phase()
        if phase == self.phase:
            return False
        if phase == "play":
            # プレイが始まったら前回のリザルトを消し、そのときの自己ベストを NEW RECORD の基準にする
            self.result = None
            self.baseline = self._baseline_from_song()
        self.phase = phase
        return True

    def update_phase(self) -> None:
        """時間の経過だけで変わる phase（select_grace が有効なとき、Unknown が続いたらプレイ中）と、
        スコアの保留の時間切れを反映する。定期的に呼ぶ"""
        with self._lock:
            expired = self._hold is not None and self._now() >= self._hold["until"]
            if expired:
                self._release_hold_locked()
            if self._update_phase_locked() or expired:
                self._touch()
        if expired:
            log("DJ POWER がまだ分からないので、スコアを先に表示しました")

    def enable_result_hold(self) -> int:
        """NEW RECORD のスコアを DJ POWER と同時に出すようにする（PlayRecorder の OCR の準備ができたら呼ぶ）。

        戻り値は今の result_seq。このリザルトまでは PlayRecorder が読まないので保留しない
        """
        with self._lock:
            self.hold_enabled = True
            self._hold_done_seq = self.result_seq
            return self.result_seq

    def end_result_hold(self, seq: int, wait: float = 0.0) -> None:
        """PlayRecorder が seq 番のリザルトを読み終えた（か諦めた）ので、保留していたスコアを出す。

        wait を渡すと、すぐには出さず、その秒数まで V-Archive から DJ POWER が取れるのを待つ
        """
        with self._lock:
            self._hold_done_seq = max(self._hold_done_seq, seq)
            if self._hold is None or self._hold["seq"] > seq:
                return
            if wait > 0:
                self._hold["until"] = min(self._hold["until"], self._now() + wait)
            else:
                self._release_hold_locked()
                self._touch()

    def enable_session(self) -> None:
        """判定数を累計できるようになった（PlayRecorder の OCR の準備ができたら呼ぶ）"""
        with self._lock:
            self.session_enabled = True
            self._touch()

    def add_session_play(self, judge: Optional[Dict[str, int]]) -> None:
        """1 プレイ分の判定数をセッションの累計に足す。None なら、読み取れなかったプレイとして数だけ数える"""
        with self._lock:
            if judge is None:
                self.session_missed += 1
            else:
                self.session_plays += 1
                for name in JUDGE_COLUMNS:
                    self.session_judge[name] += judge[name]
            self._touch()

    def _session_locked(self) -> Dict[str, Any]:
        judge = dict(self.session_judge)
        total = sum(judge.values())
        return {
            "enabled": self.session_enabled,
            "started_ms": self.session_started_ms,
            "plays": self.session_plays,
            "missed": self.session_missed,
            "total_notes": total,
            "hit_notes": total - judge["break"],  # 叩けたノート（BREAK を除く）
            "rate": floor_percent(sum(JUDGE_WEIGHTS[name] * n for name, n in judge.items()), total * 100),
            "judge": judge,
            "judge_percent": {name: floor_percent(n, total) for name, n in judge.items()},
        }

    def session(self) -> Dict[str, Any]:
        with self._lock:
            return self._session_locked()

    def _release_hold_locked(self) -> None:
        """保留をやめる。同じ結果はリザルト画面にいる間に何度も届くので、このリザルトではもう保留しない"""
        if self._hold is not None:
            self._hold_done_seq = max(self._hold_done_seq, self._hold["seq"])
            self._hold = None

    def _update_hold_locked(self, key: Tuple[Any, ...], prev: Optional[Dict[str, Any]],
                            result: Dict[str, Any], decided: bool) -> None:
        """リザルトが届いたときに、スコアを保留するか決める（自己ベストを書き換える前に呼ぶ）。

        保留するのは NEW RECORD のときと、NEW RECORD かどうかがまだ分からないとき（先に出すと、あとで隠すことになるため）。
        記録を更新していないプレイでは DJ POWER は変わらないので、待たずに出す
        """
        if not result["is_pb"] and decided:
            if self._hold is not None and self._hold["key"] == key:
                self._hold = None
                self._touch()
            return
        if self._hold is not None and self._hold["key"] == key:
            return
        if not result["is_pb"] and prev is not None:
            return  # もう出している
        if (not self.hold_enabled or not self.dj_class_enabled or key[1] not in DJCLASS_MODES
                or not self.display_scene.startswith("Result") or self.result_seq <= self._hold_done_seq):
            return
        best = {k: self.song.get(k) for k in ("best_rate", "is_max_combo")} if (
            self.song and chart_key(self.song) == key) else {}
        self._hold = {
            "seq": self.result_seq, "key": key, "until": self._now() + RESULT_HOLD_MAX,
            "best": best,  # 更新する前の自己ベスト
            # もう出していた結果（NEW RECORD と分かる前のもの）は、同じ RATE ならそのまま出しておく
            "result": prev if prev and prev.get("rate") == result["rate"] else None,
        }

    def _shown_locked(self) -> Tuple[Optional[Dict[str, Any]], Optional[Dict[str, Any]]]:
        """表示する (楽曲情報, 結果)。保留中の譜面では、自己ベストと結果を更新する前のものにする"""
        song, result, hold = self.song, self.result, self._hold
        if hold is not None:
            if song and chart_key(song) == hold["key"]:
                song = dict(song, **hold["best"])
            if result and chart_key(result) == hold["key"]:
                result = hold["result"]
        return song, result

    def pb_return(self) -> Tuple[int, Optional[str]]:
        """(NEW RECORD のリザルトから選曲画面に戻った回数, そのボタン数)"""
        with self._lock:
            return self.pb_return_seq, self.pb_return_mode

    def in_result(self) -> bool:
        with self._lock:
            return self.display_scene.startswith("Result")

    def wait_result_seq(self, seen: int, timeout: float) -> int:
        """result_seq が seen から変わる（リザルト画面に入る）まで最大 timeout 秒待ち、そのときの result_seq を返す"""
        with self._result_cond:
            self._result_cond.wait_for(lambda: self.result_seq != seen, timeout)
            return self.result_seq

    def record_snapshot(self) -> Dict[str, Any]:
        """プレイ記録用に、リザルト画面の番号と楽曲・結果・プレイ前の自己ベストをまとめて取る"""
        with self._lock:
            return {
                "seq": self.result_seq,
                "in_result": self.display_scene.startswith("Result"),
                "scene": self.scene,  # Overmax の生の値（認識が途切れていると Unknown）
                "entered_ms": self.result_entered_ms,
                "song": dict(self.song) if self.song else None,
                "result": dict(self.result) if self.result else None,
                "baseline": dict(self.baseline) if self.baseline else None,
            }

    def record_result(self, song_id: Any, mode: Any, diff: Any, rate: Optional[float],
                      is_max_combo: bool, overmax_pb: Optional[bool]) -> Tuple[Dict[str, Any], str]:
        """リザルトを記録し、NEW RECORD かどうかを決める。戻り値は (結果, 判定理由)。

        Overmax の判定（is_pb）に加えて、プレイ開始時点の自己ベストと比べてブリッジ側でも判定する。
        どちらかが更新と判断すれば NEW RECORD。同じリザルト画面の中では一度ついた NEW RECORD を消さない。
        """
        with self._lock:
            key = (song_id, mode, diff)
            prev = self.result if self.result and chart_key(self.result) == key else None
            if self.baseline is None or self.baseline.get("key") != key:
                # プレイ開始を見逃した場合は、今の楽曲情報（まだ更新前の自己ベスト）を基準にする
                cur = self._baseline_from_song()
                self.baseline = cur if cur and cur["key"] == key else {"key": key, "best_rate": None, "best_known": False}
            base = self.baseline
            local_pb: Optional[bool] = None
            if base["best_known"] and isinstance(rate, (int, float)):
                local_pb = rate > (base["best_rate"] or 0.0) + 1e-6
            is_pb = bool(overmax_pb) or bool(local_pb) or bool(prev and prev.get("is_pb"))
            if overmax_pb:
                reason = "Overmax の判定"
            elif local_pb:
                b = base["best_rate"]
                reason = f"前回ベスト {b:.2f}% から更新" if isinstance(b, (int, float)) else "初クリア"
            elif prev and prev.get("is_pb"):
                reason = "同じリザルト画面で更新済み"
            elif local_pb is None and overmax_pb is None:
                reason = "判定材料なし（プレイ前の自己ベスト不明）"
            else:
                reason = "更新なし"
            result = {
                "song_id": song_id, "mode": mode, "diff": diff,
                "rate": round(rate, 2) if isinstance(rate, (int, float)) else None,
                "is_max_combo": bool(is_max_combo) or bool(prev and prev.get("is_max_combo")
                                                          and prev.get("rate") == rate),
                "is_pb": is_pb,
                "ts_ms": int(time.time() * 1000),
            }
            self._update_hold_locked(key, prev, result, local_pb is not None or overmax_pb is not None)
            changed = {k: v for k, v in result.items() if k != "ts_ms"} != \
                ({k: v for k, v in prev.items() if k != "ts_ms"} if prev else None)
            self.result = result
            # 自己ベストを更新したら、楽曲情報の BEST 欄も新しい値にする
            if is_pb and self.song and chart_key(self.song) == key and isinstance(rate, (int, float)):
                best = self.song.get("best_rate")
                if best is None or rate > best:
                    self.song = dict(self.song, best_rate=round(rate, 2), is_max_combo=bool(is_max_combo))
            if changed:
                self._touch()
            return dict(result), reason

    def current_song(self) -> Optional[Dict[str, Any]]:
        with self._lock:
            return dict(self.song) if self.song else None

    def set_song(self, song: Dict[str, Any]) -> None:
        with self._lock:
            prev = self.song
            same_chart = prev is not None and all(
                prev.get(k) == song.get(k) for k in ("song_id", "mode", "diff")
            )
            if not same_chart:
                self.result = None  # 別の譜面に移ったらリザルト表示を消す
            mode = song.get("mode")
            if mode in DJCLASS_MODES and mode != self.last_mode:
                self.last_mode = mode
                self._touch()
            if prev != song:
                self.song = song
                self._touch()

    def update_song(self, song_id: Any, mode: Any, diff: Any, fields: Dict[str, Any]) -> bool:
        """表示中の譜面が (song_id, mode, diff) のままなら、項目を書き換える（後から取れた楽曲情報の反映用）"""
        with self._lock:
            cur = self.song
            if not cur or (cur.get("song_id"), cur.get("mode"), cur.get("diff")) != (song_id, mode, diff):
                return False
            new = dict(cur, **fields)
            if new == cur:
                return False
            self.song = new
            self._touch()
            return True

    def set_result(self, result: Dict[str, Any]) -> None:
        with self._lock:
            self.result = result
            self._touch()

    def set_dj_class_target(self, enabled: bool, nickname: Optional[str]) -> None:
        with self._lock:
            self.dj_class_enabled, self.dj_class_nickname = enabled, nickname
            self._touch()

    def set_dj_class_nickname(self, nickname: str) -> None:
        with self._lock:
            if self.dj_class_nickname != nickname:
                self.dj_class_nickname = nickname
                self._touch()

    def dj_class_mode(self) -> Optional[str]:
        with self._lock:
            return self.last_mode

    DJ_CLASS_FIELDS = ("dj_class", "power_sum", "power_conversion", "max_power", "no_data")

    def set_dj_class(self, mode: str, info: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        """V-Archive から取れた DJ CLASS を保存する。値が変わったときは変わる前の値を返す（ログ用）。

        すでに値を知っていたボタンで値が変わったら changed_ms と変わる前の値（prev_class・prev_power_conversion・prev_power_sum）をつけ、
        HTML が CLASS UP などの演出を出せるようにする。初めて取れたときは演出の対象にしない
        """
        with self._lock:
            prev = self.dj_class.get(mode) or {}
            new = {k: info.get(k) for k in self.DJ_CLASS_FIELDS}
            new["tier"] = dj_class_tier(new["dj_class"])  # ランク（文字色とエンブレム）
            new["fetched_ms"] = int(time.time() * 1000)
            new["error"] = None
            changed = any(prev.get(k) != new[k] for k in self.DJ_CLASS_FIELDS)
            if changed and prev.get("dj_class") and new.get("dj_class"):
                new.update(changed_ms=new["fetched_ms"], prev_class=prev.get("dj_class"),
                           prev_power_conversion=prev.get("power_conversion"),
                           prev_power_sum=prev.get("power_sum"))
            else:
                new.update(changed_ms=prev.get("changed_ms"), prev_class=prev.get("prev_class"),
                           prev_power_conversion=prev.get("prev_power_conversion"),
                           prev_power_sum=prev.get("prev_power_sum"))
            self.dj_class[mode] = new
            if changed or prev.get("error"):
                self._touch()
            return dict(prev) if changed else None

    def set_dj_class_error(self, mode: str, error: str) -> None:
        """取得に失敗したことだけを記録する（前回の値は消さない。配信画面を空にしないため）"""
        with self._lock:
            cur = dict(self.dj_class.get(mode) or {})
            if cur.get("error") != error:
                cur["error"] = error
                self.dj_class[mode] = cur
                self._touch()

    def merge_dj_powers(self, mode: str, powers: Dict[Tuple[Any, Any], DjPower],
                        limits: Dict[Tuple[bool, Any], float]) -> None:
        """V-Archive から取れた譜面ごとの DJ POWER を反映する（渡された譜面だけを書き換える）"""
        with self._lock:
            before = self._dj_power_locked()
            self.dj_powers.setdefault(mode, {}).update(powers)
            self.dj_power_limits.update(limits)
            if self._dj_power_locked() != before:  # 表示中の譜面の値が変わったときだけ描き直す
                if self._hold is not None and self.song and chart_key(self.song) == self._hold["key"]:
                    self._release_hold_locked()  # DJ POWER が分かったので、保留していたスコアも同時に出す
                self._touch()

    def set_dj_power_from_result(self, song_id: Any, mode: Any, diff: Any, level: Any, power: float) -> bool:
        """NEW RECORD のリザルト画面から読んだ DJ POWER を反映する。V-Archive に記録が登録されるまでのあいだ、
        BEST だけが新しくなって DJ POWER が前の値のまま残るのを防ぐ。

        読み間違いを表示しないよう、手元の値より低い値と、譜面の最大値を超える値は使わない。
        保留していたスコアも、ここで同時に出す（version を 1 回だけ増やし、HTML が同じ描画で切り替えるようにする）
        """
        with self._lock:
            if not self.dj_class_enabled or mode not in DJCLASS_MODES:
                return False
            table = self.dj_powers.setdefault(mode, {})
            old, limit = table.get((song_id, diff), (None, None))
            if limit is None:
                limit = self.dj_power_limits.get((diff == "SC", level))
            if (old is not None and power <= old) or (limit is not None and power > limit):
                return False
            table[(song_id, diff)] = (power, limit)
            if self._hold is not None and self._hold["key"] == (song_id, mode, diff):
                self._release_hold_locked()
            self._touch()
            return True

    def _dj_power_locked(self) -> DjPower:
        """表示中の譜面の (DJ POWER, 最大値)。未プレイ・未取得なら DJ POWER は None"""
        if not self.song:
            return None, None
        diff = self.song.get("diff")
        table = self.dj_powers.get(self.song.get("mode") or "") or {}
        power, limit = table.get((self.song.get("song_id"), diff), (None, None))
        if limit is None:
            limit = self.dj_power_limits.get((diff == "SC", self.song.get("level")))
        return power, limit

    def snapshot(self) -> Dict[str, Any]:
        with self._lock:
            power, power_max = self._dj_power_locked()
            song, result = self._shown_locked()
            return {
                "bridge": "overmax-obs-bridge",
                "protocol": PROTOCOL_ID,
                "connected": self.connected,
                "overmax_url": self.overmax_url,
                "scene": self.scene,
                "display_scene": self.display_scene,
                "phase": self.phase,
                "song": dict(song, dj_power=power, dj_power_max=power_max) if song else None,
                "result": dict(result) if result else None,
                "dj_class": {
                    "enabled": self.dj_class_enabled,
                    "nickname": self.dj_class_nickname,
                    "mode": self.last_mode,  # 今の（曲が無いときは最後に見た）譜面のボタン数
                    "modes": {m: dict(v) for m, v in self.dj_class.items()},
                },
                "session": self._session_locked(),
                "version": self.version,
                "updated_ms": self.updated_ms,
            }


# ─────────────────────────────────────────────────────────────────────────────
# Overmax クライアント（SSE 受信 + RPC）
# ─────────────────────────────────────────────────────────────────────────────

class EventLog:
    """Overmax から届いたイベントを 1 行ずつ記録する（表示がおかしいときの原因調査用）"""

    def __init__(self, path: Path, max_bytes: int = 1_000_000) -> None:
        self.path = path
        self.max_bytes = max_bytes

    def write(self, env: Dict[str, Any], state: "BridgeState") -> None:
        line = json.dumps({
            "time": time.strftime("%Y-%m-%d %H:%M:%S"),
            "type": env.get("type"),
            "payload": env.get("payload"),
            "bridge_scene": state.snapshot()["display_scene"],
        }, ensure_ascii=False)
        try:
            if self.path.exists() and self.path.stat().st_size > self.max_bytes:
                os.replace(self.path, self.path.with_name(self.path.name + ".1"))
            with self.path.open("a", encoding="utf-8") as f:
                f.write(line + "\n")
        except OSError:
            pass


class OvermaxClient:
    def __init__(self, args: argparse.Namespace, state: BridgeState) -> None:
        self.args = args
        self.state = state
        self.base_url = ""
        self._rpc_id = 0
        self._song_cache: Dict[int, Dict[str, Any]] = {}
        # 楽曲情報の取得（info_loop）への依頼。_info_want は取得待ちの曲（最後に頼まれた 1 曲）
        self._info_cond = threading.Condition()
        self._info_want: Optional[int] = None
        # 曲の組み立てから set_song までと、後から取れた楽曲情報の反映を順番に行うためのロック
        # （組み立てた直後に情報が届いて反映され、そのあと空の曲で上書きされるのを防ぐ）
        self._song_lock = threading.Lock()
        self._dlc_names: Dict[str, str] = {}
        self.titles = SongTitles()
        self._last_song_log: Optional[Tuple[Any, ...]] = None
        self._last_result_log: Optional[Tuple[Any, ...]] = None
        self.event_log: Optional[EventLog] = None
        # ブリッジが Overmax を起動したとき、Overmax の準備ができるまで警告を出さない期限（time.time()）
        self.launch_wait_until = 0.0

    def rpc(self, method: str, params: Optional[list] = None) -> Optional[Any]:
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

    def song_info(self, song_id: int) -> Optional[Dict[str, Any]]:
        """キャッシュにある楽曲情報を返す。無ければ取得を info_loop に頼んで None を返す（ここでは待たない）"""
        with self._info_cond:
            info = self._song_cache.get(song_id)
            if info is None and self._info_want != song_id:
                self._info_want = song_id
                self._info_cond.notify()
            return info

    def info_loop(self, stop: threading.Event) -> None:
        """楽曲情報（RPC get_song_info）を取得するスレッド。

        SSE を受けるスレッドで RPC を待つと、Overmax の応答が遅いあいだ画面の切り替わりなどの処理まで止まり、
        失敗するとその曲はパック・作曲者・レベルが空のまま（次のイベントまで再試行しない）だった。
        取れるまで間隔を広げながら再試行し、取れたら今の曲に反映する（最後に頼まれた曲だけを追う）。
        """
        tries = 0
        while not stop.is_set():
            with self._info_cond:
                while self._info_want is None and not stop.is_set():
                    self._info_cond.wait(1.0)
                song_id = self._info_want
            if song_id is None:
                continue
            info = self.rpc("get_song_info", [song_id])
            if isinstance(info, dict):
                if tries:
                    log(f"楽曲情報を取得しました (song_id={song_id}、{tries + 1} 回目)")
                tries = 0
                with self._song_lock:  # 曲の組み立て（_set_from）と同時に走らないようにする
                    with self._info_cond:
                        self._song_cache[song_id] = info
                        if self._info_want == song_id:
                            self._info_want = None
                    self._fill_current_song(song_id, info)
                continue
            tries += 1
            if tries == 3:
                log(f"楽曲情報を取得できません (song_id={song_id})。取得できるまで再試行します")
            delay = min(INFO_RETRY_BASE * (2 ** (tries - 1)), INFO_RETRY_MAX)
            with self._info_cond:  # 待っているあいだに別の曲を頼まれたら、すぐそちらを取りにいく
                end = time.monotonic() + delay
                while self._info_want == song_id and not stop.is_set():
                    left = end - time.monotonic()
                    if left <= 0:
                        break
                    self._info_cond.wait(left)
                if self._info_want != song_id:
                    tries = 0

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
        title, composer = self.titles.apply(song_id, original, info.get("composer"))
        return {
            "title": title,
            "title_original": original,  # V-Archive の表記（置き換える前）
            "composer": composer,
            "dlc": dlc,
            "dlc_name": (DLC_FULL_NAMES.get(dlc) or self._dlc_names.get(dlc) or dlc) if dlc else None,
            "level": level,
            "floor_name": floor_name,
        }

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

    def build_song(self, ctx: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        song_id = ctx.get("song_id")
        if not isinstance(song_id, int):
            return None
        mode, diff = ctx.get("mode"), ctx.get("diff")
        info = self.song_info(song_id) or {}
        rate = ctx.get("rate")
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

    def _keep_previous_best(self, song: Dict[str, Any]) -> None:
        """リザルト画面で読んだ rate は「今回の結果」なので、自己ベスト欄には入れない"""
        cur = self.state.current_song()
        prev = cur if cur and chart_key(cur) == chart_key(song) else {}  # 別の譜面なら引き継がない
        song["best_rate"] = prev.get("best_rate")
        song["is_max_combo"] = bool(prev.get("is_max_combo"))
        song["best_known"] = bool(prev.get("best_known"))

    def _record_result(self, ctx: Dict[str, Any], overmax_pb: Optional[bool]) -> None:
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

    def _apply_context(self, ctx: Dict[str, Any], announce: bool) -> None:
        in_result = self.state.in_result()
        with self._song_lock:
            song = self.build_song(ctx)
            if not song:
                return
            if in_result:
                self._keep_previous_best(song)
            else:
                song["best_known"] = True  # 選曲画面で読み取った値（0.00% は未プレイと分かっている）
            self.state.set_song(song)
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
                self._apply_context(ctx, announce=True)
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
            with self._song_lock:
                song = self.build_song(payload)
                if song:
                    self._keep_previous_best(song)
                    self.state.set_song(song)
            self._record_result(payload, bool(payload.get("is_pb")))

    @staticmethod
    def iter_sse(resp) -> Iterator[Dict[str, Any]]:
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
                    self._dlc_names = load_dlc_names(self.args) or self._dlc_names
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


# ─────────────────────────────────────────────────────────────────────────────
# プレイ記録（リザルト画面を 1 プレイ 1 行で CSV に追記する）
# ─────────────────────────────────────────────────────────────────────────────

JUDGE_COLUMNS = ["max_100", "max_90", "max_80", "max_70", "max_60", "max_50",
                 "max_40", "max_30", "max_20", "max_10", "max_1", "break"]
# 判定ごとの RATE の重み（MAX 90% なら 90、BREAK は 0）。RATE は判定数の加重平均になる
JUDGE_WEIGHTS = {name: 0 if name == "break" else int(name[len("max_"):]) for name in JUDGE_COLUMNS}
RECORD_COLUMNS = (
    ["played_at", "song_id", "title", "composer", "dlc_name", "mode", "diff", "level", "floor_name",
     "rate", "score"]
    + JUDGE_COLUMNS
    + ["total_notes", "best_combo", "is_max_combo", "is_new_record", "prev_best_rate", "rate_gain",
       "dj_power", "dj_class_point", "speed", "ocr_status"]
)


class PlayRecordWriter:
    """play_records.csv に 1 行ずつ追記する。Excel で開きっぱなしで書けないときは .pending.csv に退避し、
    次に書けたときにまとめて戻す"""

    def __init__(self, path: Path) -> None:
        self.path = path
        self.pending_path = path.with_name(path.stem + ".pending" + path.suffix)

    @staticmethod
    def _cell(v: Any) -> Any:
        if v is None:
            return ""
        if isinstance(v, bool):
            return "1" if v else "0"
        return v

    def _read_pending(self) -> list:
        try:
            with self.pending_path.open("r", encoding="utf-8-sig", newline="") as f:
                rows = list(csv.reader(f))
        except OSError:
            return []
        return rows[1:] if rows and rows[0] == RECORD_COLUMNS else []

    @staticmethod
    def _append_rows(path: Path, rows: list) -> None:
        new_file = not path.exists() or path.stat().st_size == 0
        if not new_file:
            with path.open("r", encoding="utf-8-sig", newline="") as f:
                first = next(csv.reader(f), None)
            if first != RECORD_COLUMNS:  # 列の構成が変わっていたら、古いファイルは別名で残して新しく始める
                backup = path.with_name(f"{path.stem}.{time.strftime('%Y%m%d_%H%M%S')}{path.suffix}")
                os.replace(path, backup)
                log(f"CSV の列構成が変わっていたため、古いファイルを {backup.name} に移しました")
                new_file = True
        with path.open("a", encoding="utf-8-sig", newline="") as f:  # BOM 付きで Excel でも文字化けしない
            writer = csv.writer(f)
            if new_file:
                writer.writerow(RECORD_COLUMNS)
            writer.writerows(rows)

    def append(self, row: Dict[str, Any]) -> Optional[Path]:
        """1 行追記して、書き込んだファイルを返す（書けなかったら None）"""
        cells = [self._cell(row.get(c)) for c in RECORD_COLUMNS]
        pending = self._read_pending()
        try:
            self._append_rows(self.path, pending + [cells])
        except OSError as e:
            try:
                self._append_rows(self.pending_path, [cells])
            except OSError as e2:
                log(f"プレイ記録を書き込めませんでした: {e2}")
                return None
            log(f"{self.path.name} に書き込めないため {self.pending_path.name} に退避しました"
                f"（Excel などで開いたままではありませんか？）: {e}")
            return self.pending_path
        if pending:
            try:
                self.pending_path.unlink()
            except OSError:
                pass
            log(f"退避していた {len(pending)} 件のプレイ記録を {self.path.name} に書き戻しました")
        return self.path


def floor_percent(part: int, whole: int) -> Optional[float]:
    """part / whole を % にして、小数第 2 位までで切り捨てる（ゲームの RATE と同じ。四捨五入だと、
    MAX 100% 以外があっても 100.00% になることがある）。whole が 0 なら None"""
    return part * 10000 // whole / 100 if whole else None


def filename_part(text: str, limit: int = 80) -> str:
    """ファイル名に使えない文字（\\ / : * ? " < > | と制御文字）を _ にして、長すぎる分を切る"""
    return re.sub(r'[\\/:*?"<>|\x00-\x1f]', "_", text).strip()[:limit].strip()


class ResultShooter:
    """リザルト画面に入った直後から、ゲーム画面を INTERVAL 秒ごとに撮り続けるスレッド（1 プレイに 1 つ）。

    OCR は 1 回の読み取りに数秒かかるので、読み終わってから撮ると、すぐにリザルト画面を抜けたときに撮れない。
    そこで撮るのは OCR と切り離して先に始め、撮った画面に点数（_score_shot）をつけて、点数の一番高い画面を残す
    （同じ点数なら新しい方）: 判定欄（JUDGEMENT DETAILS）まで出そろった画面 → NEW RECORD の帯だけ写っている画面 → それ以外。
    判定欄は帯より 2〜3 秒遅れて出るので、帯だけで選ぶと判定欄の無い画面になることがある。
    抜ける直前（Overmax の認識が切り替わる前）の暗転途中の画面も、点数が低くなるので避けられる"""

    INTERVAL = 0.2
    MAX_WAIT = 60.0  # これを過ぎたら撮るのをやめる（それまでに撮れた画面は使う）。報酬の画面が重なっている時間も待てるよう長くする
    FULL_SCORE = 2.0  # 判定欄まで出そろっていて、暗転もしていない画面の点数
    FULL_SHOTS = 5    # FULL_SCORE の画面がこの枚数撮れたら、撮るのをやめてよい（出た直後は表示の演出の途中かもしれないので）

    def __init__(self, state: BridgeState, seq: int, window_title: str) -> None:
        self.state, self.seq, self.window_title = state, seq, window_title
        self._done = threading.Event()
        self._settled = threading.Event()  # FULL_SCORE の画面が FULL_SHOTS 枚撮れたか、撮るのをやめた
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._shot: Optional[Tuple[int, int, bytes]] = None
        self._score = 0.0  # _shot の点数
        self._error = ""

    def start(self) -> "ResultShooter":
        self._thread.start()
        return self

    @staticmethod
    def _score_shot(img: Tuple[int, int, bytes]) -> float:
        """判定欄が出そろっていれば 1 + 画面の明るさ（暗転していなければ FULL_SCORE）、NEW RECORD の帯だけなら 1、
        どちらも写っていなければ 0"""
        assert result_ocr is not None
        level = result_ocr.judge_panel_level_bgra(*img)
        if level > 0:
            return 1.0 + level
        return 1.0 if result_ocr.band_is_new_record_bgra(*img) else 0.0

    def _run(self) -> None:
        try:
            self._shoot()
        finally:
            self._settled.set()

    def _shoot(self) -> None:
        assert result_ocr is not None  # result_ocr が無いときは撮らない（main で shot_dir を None にしている）
        started, full = time.time(), 0
        while not self._done.is_set() and time.time() - started < self.MAX_WAIT:
            snap = self.state.record_snapshot()
            if snap["seq"] != self.seq or not snap["in_result"]:
                return  # リザルト画面を抜けた。それまでに撮れた画面を使う
            # Overmax の認識は、リザルト画面が出ていてもよく Unknown に途切れる（判定欄が出る前に途切れ、そのまま戻らないこともある）。
            # その間も撮るが、ゲームが前面でないときは他のウィンドウが写り込むので撮らない
            if snap["scene"].startswith("Result") or result_ocr.game_is_foreground(self.window_title):
                try:
                    img = result_ocr.grab_game(self.window_title)
                    score = self._score_shot(img)
                except Exception as e:  # noqa: BLE001
                    self._error = f"撮影に失敗しました: {e!r}"
                else:
                    # 帯も判定欄も写っていない画面は、暗転などを残さないよう、撮った後も生の scene が Result のときだけ使う
                    if score >= self._score and (
                            score > 0 or self.state.record_snapshot()["scene"].startswith("Result")):
                        self._shot, self._score = img, score
                        if score >= self.FULL_SCORE:
                            full += 1
                            if full >= self.FULL_SHOTS:
                                self._settled.set()
            self._done.wait(self.INTERVAL)

    def stop(self) -> None:
        """撮るのをやめる"""
        self._done.set()

    def finish(self) -> Tuple[Optional[Tuple[int, int, bytes]], str]:
        """保存に使う画面を返し、撮るのをやめる。戻り値は (result_ocr.grab_game の画像, 撮れなかった理由)。
        判定欄まで出そろった画面がまだ撮れていなければ（報酬の画面が重なっているなど）、撮れるか、リザルト画面を抜けるか、
        MAX_WAIT を過ぎるまで待つ"""
        self._settled.wait(self.MAX_WAIT)
        self.stop()
        self._thread.join(2.0)
        if self._shot is not None:
            return self._shot, ""
        return None, self._error or "リザルト画面を認識している間に撮れませんでした"


class PlayRecorder:
    """リザルト画面に入るたびに、画面を OCR して 1 プレイ分の記録を CSV に追記し、
    NEW RECORD ならそのリザルト画面のスクリーンショットを保存するスレッド"""

    FIRST_DELAY = 3   # リザルト画面に入ってから最初に撮るまでの待ち（秒）
    INTERVAL = 0.5      # 撮り直しの間隔（カウントアップ演出が終わるのを待つため、数字が止まったと確かめられるまで撮る）
    STILL_WAIT = 2.0    # 数字が止まるのをこの秒数まで待ってから OCR する。過ぎたら止まらなくても毎回読む（背景の演出などで画素が揺れ続けるとき）
    MAX_WAIT = 12.0     # この時間で読み切れなければ諦める
    FAILED_KEEP = 30    # 読み取りに失敗したときの画像を残す枚数

    def __init__(self, state: BridgeState, writer: Optional[PlayRecordWriter], reader: Any,
                 window_title: str, disabled_reason: str, failed_dir: Path,
                 shot_dir: Optional[Path]) -> None:
        self.state = state
        self.writer = writer  # --no-record のときは None（スクリーンショットだけ撮る）
        self.reader = reader  # result_ocr.ResultReader。OCR を使わないときは None
        self.window_title = window_title
        self.disabled_reason = disabled_reason
        self.failed_dir = failed_dir
        self.shot_dir = shot_dir  # NEW RECORD のスクリーンショットの保存先。撮らないときは None

    def run(self, stop: threading.Event) -> None:
        if self.reader is not None:
            try:
                self.reader.warmup()
            except Exception as e:  # noqa: BLE001
                log(f"OCR を初期化できませんでした（{e}）。Overmax から取れる列だけ記録します")
                self.reader, self.disabled_reason = None, f"init:{type(e).__name__}"
        if self.reader is not None:
            self.state.enable_session()
        # DJ POWER を読めるときだけ、NEW RECORD のスコアを DJ POWER が分かるまで待たせる
        seen = self.state.enable_result_hold() if self.reader is not None else self.state.record_snapshot()["seq"]
        while not stop.is_set():
            # リザルト画面に入ったらすぐ起きる（timeout は stop を見るためだけ）
            if self.state.wait_result_seq(seen, 0.5) == seen:
                continue
            snap = self.state.record_snapshot()
            seen = snap["seq"]
            # スクリーンショットは OCR を待たずにすぐ撮り始める（保存するのは NEW RECORD と決まったときだけ）
            shooter = ResultShooter(self.state, seen, self.window_title).start() if self.shot_dir is not None else None
            try:
                self._record_play(seen, snap["entered_ms"], shooter, stop)
            except Exception as e:  # noqa: BLE001 - 記録の失敗でブリッジ本体を止めない
                log(f"プレイ記録の保存中にエラーが起きました: {e!r}")
                self.state.end_result_hold(seen)
            finally:
                if shooter is not None:
                    shooter.stop()

    def _record_play(self, seq: int, entered_ms: int, shooter: Optional[ResultShooter],
                     stop: threading.Event) -> None:
        started = time.time()
        last_snap: Optional[Dict[str, Any]] = None
        last_img = None
        last_status = ""
        candidate: Optional[Tuple[Dict[str, Any], str]] = None
        candidate_key = None
        confirmed: Optional[Tuple[Dict[str, Any], str]] = None
        overmax_sig, overmax_since = None, 0.0
        # OCR は 1 回に CPU を数秒使うので、結果の変わらない読み取りはしない（CPU 使用率がリザルト画面で跳ね上がっていた）:
        # ・数字が止まる（前に撮った画面と STILL_BOXES の画素が同じになる）までは、カウントアップ演出の途中なので読まない
        # ・前回の読み取りから、読んだ範囲の画素が変わっていなければ読み直さない。前回が検証に通っていれば、
        #   同じ値を 2 回続けて読めたのと同じなので確定し、通っていなければ同じ失敗になるので画面が変わるまで待つ
        prev_img = None
        read_img, read_boxes, read_ok = None, [], False  # 最後に OCR した画面・読んだ範囲・検証に通ったか
        reads = 0
        stop.wait(self.FIRST_DELAY)
        while not stop.is_set():
            snap = self.state.record_snapshot()
            if snap["seq"] != seq or not snap["in_result"]:
                break  # リザルト画面を抜けた（次のプレイが始まった）
            last_snap = snap
            if self.reader is not None:
                assert result_ocr is not None  # reader は result_ocr.ResultReader なので、必ず import できている
                try:
                    img = result_ocr.capture_game(self.window_title)
                except Exception as e:  # noqa: BLE001
                    last_status, candidate_key, read_img = f"failed:{type(e).__name__}:{e}", None, None
                else:
                    last_img = img
                    if read_img is not None and result_ocr.regions_unchanged(read_img, img, read_boxes):
                        if read_ok:
                            confirmed = candidate
                            break
                        do_read = False
                    else:
                        still = prev_img is not None and result_ocr.regions_unchanged(
                            prev_img, img, result_ocr.STILL_BOXES)
                        do_read = still or time.time() - started >= self.STILL_WAIT
                    prev_img = img
                    if do_read:
                        reads += 1
                        read_img, read_boxes, read_ok = None, [], False
                        try:
                            reading = self.reader.read_result(img)
                            ok, status, rec = result_ocr.reconcile(
                                reading, (snap["result"] or {}).get("rate"))
                            # 読めなかったときは、見出しを探す範囲（光の演出で隠れることがある）が変わっても読み直す
                            read_img = img
                            read_boxes = reading["read_boxes"] + ([] if ok else [result_ocr.RING_AREA])
                        except Exception as e:  # noqa: BLE001
                            ok, status, rec = False, f"failed:{type(e).__name__}:{e}", None
                        last_status = status
                        if ok and rec is not None:  # rec が None になるのは ok が False のときだけ
                            read_ok = True
                            key = result_ocr.stable_key(rec)
                            if key == candidate_key:
                                confirmed = (rec, status)
                                break
                            candidate, candidate_key = (rec, status), key
                        else:
                            candidate_key = None
            else:
                # OCR を使わないときは、Overmax の結果が出て 1 秒変わらなければ確定
                r = snap["result"]
                sig = None if not r else tuple(v for k, v in r.items() if k != "ts_ms")
                if sig != overmax_sig:
                    overmax_sig, overmax_since = sig, time.time()
                elif sig is not None and time.time() - overmax_since >= 1.0:
                    break
            if time.time() - started > self.MAX_WAIT:
                break
            stop.wait(self.INTERVAL)
        ocr_note = f"OCR {reads} 回・{time.time() - started:.1f} 秒" if self.reader is not None else ""

        snap = self.state.record_snapshot()  # 読み取っている間に届いた結果（is_pb など）も使う
        if snap["seq"] == seq and snap["in_result"]:
            last_snap = snap

        # 読み取りが済んだあとで Overmax の結果がまだ届いていなければ、少しだけ待つ
        if confirmed or candidate:
            for _ in range(10):
                snap = self.state.record_snapshot()
                if snap["seq"] != seq or not snap["in_result"] or snap["result"] or stop.is_set():
                    break
                stop.wait(0.3)
            if snap["seq"] == seq and snap["in_result"]:
                last_snap = snap

        if confirmed:
            rec, status = confirmed
        elif candidate:  # 1 回だけ検証を通った（2 回続けて同じ値は確認できなかった）
            rec, status = candidate[0], candidate[1] + ";single_read"
        else:
            rec = None
            status = last_status or ("disabled" if self.reader is None else "failed:left_result_screen")
        if self.reader is not None:  # 曲が分からなくても判定数は分かるので、楽曲情報の有無によらず累計に入れる
            self.state.add_session_play(rec["judge"] if rec else None)

        snap = last_snap or self.state.record_snapshot()
        if not snap["song"]:
            if self.writer is not None:
                log("リザルト画面を認識しましたが楽曲情報が無いため、プレイ記録は保存しませんでした")
            self.state.end_result_hold(seq)
            return
        saved_img = None
        if rec is None and last_img is not None:
            saved_img = self._save_failed(last_img)
        row = self.build_row(snap, rec, status, entered_ms)
        if row["is_new_record"] and row["dj_power"] is not None:
            self.state.set_dj_power_from_result(
                row["song_id"], row["mode"], row["diff"], row["level"], row["dj_power"])
        # DJ POWER を読めなかったときも、スコアは出す。リザルト画面を抜けていれば、NEW RECORD の取り直し（DjClassFetcher）で
        # V-Archive から取れることがあるので、少しだけ待つ
        now_snap = self.state.record_snapshot()
        left = now_snap["seq"] != seq or not now_snap["in_result"]
        self.state.end_result_hold(seq, RESULT_HOLD_LEFT if left and row["dj_power"] is None else 0.0)
        if self.writer is not None:
            path = self.writer.append(row)
            if path is not None:
                self._log_saved(row, path, saved_img, ocr_note)
        if self.reader is not None:
            log(f"セッションの累計: {session_summary(self.state.session())}")
        # 判定欄が出るまで待つことがあるので、プレイ記録の保存とスコアの表示を済ませてから最後に行う
        if shooter is not None and row["is_new_record"]:
            shot, shot_error = shooter.finish()
            self._save_shot(shot, shot_error, row, entered_ms)

    def _save_shot(self, shot: Optional[Tuple[int, int, bytes]], why: str, row: Dict[str, Any],
                   entered_ms: int) -> None:
        if shot is None:
            log(f"NEW RECORD のリザルト画面は保存できませんでした（{why}）")
            return
        assert self.shot_dir is not None and result_ocr is not None  # shot があるのは、この 2 つがあるときだけ
        stamp = time.strftime("%Y%m%d_%H%M%S", time.localtime((entered_ms or time.time() * 1000) / 1000))
        name = "_".join(str(v) for v in (stamp, filename_part(row["title"] or ""), row["mode"], row["diff"],
                                         row["rate"]) if v)
        path = self.shot_dir / f"{name}.png"
        if atomic_write_bytes(path, result_ocr.encode_png(*shot)):
            log(f"NEW RECORD のリザルト画面を保存しました: {path}")
        else:
            log(f"NEW RECORD のリザルト画面を保存できませんでした: {path}")

    def _save_failed(self, img: Any) -> Optional[Path]:
        try:
            self.failed_dir.mkdir(parents=True, exist_ok=True)
            p = self.failed_dir / f"{time.strftime('%Y%m%d_%H%M%S')}.png"
            img.save(p)
            for old in sorted(self.failed_dir.glob("*.png"))[:-self.FAILED_KEEP]:
                old.unlink()
            return p
        except OSError:
            return None

    @staticmethod
    def build_row(snap: Dict[str, Any], rec: Optional[Dict[str, Any]], status: str,
                  entered_ms: int) -> Dict[str, Any]:
        song = snap["song"] or {}
        result = snap["result"] or {}
        base = snap["baseline"]
        prev_best: Optional[float] = None
        if base and base.get("key") == chart_key(song) and base.get("best_known"):
            prev_best = float(base.get("best_rate") or 0.0)  # 未プレイなら 0
        rate = rec["rate"] if rec else result.get("rate")
        gain = round(rate - prev_best, 2) if isinstance(rate, (int, float)) and prev_best is not None else None
        judge = rec["judge"] if rec else {}
        row: Dict[str, Any] = {
            "played_at": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime((entered_ms or time.time() * 1000) / 1000)),
            "song_id": song.get("song_id"), "title": song.get("title"), "composer": song.get("composer"),
            "dlc_name": song.get("dlc_name"), "mode": song.get("mode"), "diff": song.get("diff"),
            "level": song.get("level"), "floor_name": song.get("floor_name"),
            "rate": f"{rate:.2f}" if isinstance(rate, (int, float)) else None,
            "score": rec["score"] if rec else None,
            "total_notes": rec["total_notes"] if rec else None,
            "best_combo": rec["best_combo"] if rec else None,
            "is_max_combo": bool(result.get("is_max_combo")) or bool(rec and judge.get("break") == 0),
            "is_new_record": bool(result.get("is_pb")) or bool(rec and rec["new_record_band"])
                             or bool(prev_best is not None and isinstance(rate, (int, float))
                                     and rate > prev_best + 1e-6),
            "prev_best_rate": f"{prev_best:.2f}" if prev_best is not None else None,
            "rate_gain": f"{gain:.2f}" if gain is not None else None,
            "dj_power": rec["dj_power"] if rec else None,
            "dj_class_point": rec["dj_class_point"] if rec else None,
            "speed": rec["speed"] if rec else None,
            "ocr_status": status,
        }
        for name in JUDGE_COLUMNS:
            row[name] = judge.get(name)
        return row

    def _log_saved(self, row: Dict[str, Any], path: Path, saved_img: Optional[Path], ocr_note: str = "") -> None:
        parts = [f"プレイ記録: {row['title']} [{row['mode']} {row['diff']}]"]
        if row["rate"] is not None:
            parts.append(f"{row['rate']}%")
        if row["score"] is not None:
            parts.append(f"SCORE {row['score']}")
        if row["break"] is not None:
            parts.append(f"BREAK {row['break']}")
        if row["dj_power"] is not None:
            parts.append(f"DJ POWER {row['dj_power']}")
        status = row["ocr_status"] + (f"、{ocr_note}" if ocr_note else "")  # OCR の回数と時間は確認用（CSV には入れない）
        msg = " / ".join(parts) + (" NEW RECORD" if row["is_new_record"] else "") + f"（{status}）"
        if saved_img is not None:
            msg += f" 読み取り失敗時の画面: {saved_img}"
        log(msg + f" → {path.name}")


# ─────────────────────────────────────────────────────────────────────────────
# テキストファイル出力（OBS「テキスト (GDI+)」の「ファイルから読み取り」用）
# ─────────────────────────────────────────────────────────────────────────────

def fmt_rate(v: Optional[float]) -> str:
    return f"{v:.2f}%" if isinstance(v, (int, float)) else ""


def session_summary(ses: Dict[str, Any]) -> str:
    """セッションの累計を 1 行で（コンソール用）"""
    text = f"{ses['plays']} プレイ / {ses['hit_notes']:,} ノート（BREAK {ses['judge']['break']:,}）"
    if ses["rate"] is not None:
        text += f" / RATE {fmt_rate(ses['rate'])} / MAX 100% の割合 {fmt_rate(ses['judge_percent']['max_100'])}"
    if ses["missed"]:
        text += f" / 読み取れなかったプレイ {ses['missed']}"
    return text


def session_judge_text(ses: Dict[str, Any]) -> str:
    """セッションの判定ごとの数と割合を 1 行に 1 つずつ（リザルト画面の JUDGEMENT DETAILS と同じ順）"""
    lines = []
    for name in JUDGE_COLUMNS:
        label = "BREAK" if name == "break" else f"MAX {JUDGE_WEIGHTS[name]}%"
        lines.append(f"{label}: {ses['judge'][name]:,} ({fmt_rate(ses['judge_percent'][name])})")
    return "\n".join(lines)


def text_outputs(snap: Dict[str, Any]) -> Dict[str, str]:
    s = snap.get("song") or {}
    r = snap.get("result") or {}
    chart = " ".join(x for x in (s.get("mode"), s.get("diff")) if x)
    if s.get("level") is not None:
        chart += f" Lv.{s['level']}"
    best = fmt_rate(s.get("best_rate"))
    if best and s.get("is_max_combo"):
        best += " MAX COMBO"
    now = ""
    if s:
        now = s.get("title") or ""
        if s.get("composer"):
            now += f" / {s['composer']}"
        if chart:
            now += f"  [{chart}]"
    result = ""
    if r:
        result = fmt_rate(r.get("rate"))
        if r.get("is_max_combo"):
            result += " MAX COMBO"
        if r.get("is_pb"):
            result += " NEW RECORD"
    dc = snap.get("dj_class") or {}
    dj_class = ((dc.get("modes") or {}).get(dc.get("mode")) or {}).get("dj_class") or ""
    ses = snap["session"]
    return {
        "now_playing.txt": now,
        "title.txt": s.get("title") or "",
        "composer.txt": s.get("composer") or "",
        "chart.txt": chart,
        "level.txt": "" if s.get("level") is None else str(s["level"]),
        "floor.txt": s.get("floor_name") or "",
        "best_rate.txt": best,
        "dj_power.txt": fmt_power(s.get("dj_power"), ""),  # 今の譜面の DJ POWER（varchive.json を設定したときだけ）
        "dlc.txt": s.get("dlc_name") or s.get("dlc") or "",
        "result.txt": result,
        "scene.txt": snap.get("scene") or "",
        "dj_class.txt": dj_class,  # 今のボタン数の DJ CLASS（varchive.json を設定したときだけ）
        # セッションの累計（OCR が使えるときだけ。RATE と判定は 1 プレイ終わるまで空）
        "session_plays.txt": f"{ses['plays']:,}" if ses["enabled"] else "",
        "session_notes.txt": f"{ses['hit_notes']:,}" if ses["enabled"] else "",
        "session_rate.txt": fmt_rate(ses["rate"]),
        "session_judge.txt": session_judge_text(ses) if ses["total_notes"] else "",
    }


def atomic_write(path: Path, text: str) -> bool:
    tmp = path.with_suffix(path.suffix + ".tmp")
    try:
        tmp.write_text(text, encoding="utf-8")
    except OSError:
        return False
    for _ in range(5):  # OBS が読み込み中だと Windows で置換に失敗することがある
        try:
            os.replace(tmp, path)
            return True
        except OSError:
            time.sleep(0.05)
    return False


def text_writer_loop(state: BridgeState, out_dir: Path, stop: threading.Event) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    written: Dict[str, str] = {}
    last_version = -1
    while not stop.is_set():
        snap = state.snapshot()
        if snap["version"] != last_version or len(written) == 0:
            for name, text in text_outputs(snap).items():
                if written.get(name) != text and atomic_write(out_dir / name, text):
                    written[name] = text
            last_version = snap["version"]
        stop.wait(0.2)


# ─────────────────────────────────────────────────────────────────────────────
# ジャケット画像（V-Archive から取得してローカルにキャッシュ）
# ─────────────────────────────────────────────────────────────────────────────

def image_type(data: bytes) -> Optional[str]:
    if data[:3] == b"\xff\xd8\xff":
        return "image/jpeg"
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return "image/png"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    return None


class JacketStore:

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
        data = self._local(song_id)
        if data or not self.online:
            return data
        with self._lock:  # 同じ曲を同時に二重ダウンロードしない
            data = self._local(song_id)
            if data:
                return data
            until, fails = self._failed.get(song_id, (0.0, 0))
            if until > time.time():
                return None
            url = self.url_template.format(song_id=song_id)
            try:
                req = urllib.request.Request(url, headers={"User-Agent": "overmax-obs-bridge/1.1"})
                with self._opener.open(req, timeout=8.0) as resp:
                    data = resp.read(5 * 1024 * 1024)
                if not image_type(data):
                    raise ValueError("画像ではないデータが返されました")
                self.cache_dir.mkdir(parents=True, exist_ok=True)
                tmp = self.cache_dir / f"{song_id}.jpg.tmp"
                tmp.write_bytes(data)
                os.replace(tmp, self.cache_dir / f"{song_id}.jpg")
                self._failed.pop(song_id, None)
                return data
            except Exception as e:  # noqa: BLE001
                fails += 1
                if isinstance(e, urllib.error.HTTPError) and e.code in (403, 404, 410):
                    delay = JACKET_MISSING_RETRY  # 取得元に画像が無い
                else:  # タイムアウトなど一時的な失敗は、短い間隔で取り直す
                    delay = min(JACKET_RETRY_BASE * (2 ** (fails - 1)), JACKET_RETRY_MAX)
                self._failed[song_id] = (time.time() + delay, fails)
                log(f"ジャケット画像を取得できませんでした (song_id={song_id}): {e}"
                    f" → {delay:.0f} 秒後に再試行します")
                return None


def jacket_file_loop(state: BridgeState, jackets: JacketStore, out_path: Optional[Path],
                     stop: threading.Event) -> None:
    """曲が変わったらジャケットを先読みし、OBS 画像ソース用の jacket.jpg を差し替える。

    取得に失敗しても、その曲のあいだは取れるまで読み直す（再試行の間隔は JacketStore が決める）。
    """
    shown: Optional[int] = None    # jacket.jpg に書き出した曲（out_path が無ければ先読みできた曲）
    cleared: Optional[int] = None  # 画像がまだ無くて jacket.jpg を消した曲（何度も消さないため）
    last_mtime = 0
    while not stop.is_set():
        song = state.current_song()
        song_id = song.get("song_id") if song else None
        if isinstance(song_id, int) and song_id != shown:
            data = jackets.get(song_id)
            if data:
                if out_path is None:
                    shown = song_id
                elif atomic_write_bytes(out_path, data):
                    # OBS の画像ソースは更新日時（秒単位）の変化で再読み込みするので、必ず 1 秒以上進める
                    last_mtime = max(int(time.time()), last_mtime + 1)
                    try:
                        os.utime(out_path, (last_mtime, last_mtime))
                    except OSError:
                        pass
                    shown, cleared = song_id, None
            elif song_id != cleared:
                if out_path is not None:
                    try:  # 画像が無いあいだは前の曲のジャケットを残さない（OBS 側は非表示になる）
                        out_path.unlink()
                    except OSError:
                        pass
                shown, cleared = None, song_id
        stop.wait(0.2)


# ─────────────────────────────────────────────────────────────────────────────
# DJ CLASS と譜面ごとの DJ POWER（V-Archive Open API から取得）
# ─────────────────────────────────────────────────────────────────────────────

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


def fmt_power(v: Any, missing: str = "-") -> str:
    """DJ POWER（DJ CLASS の djPowerConversion と、譜面ごとの djpower）を小数第 4 位まで。各 HTML と同じ"""
    return f"{v:,.4f}" if isinstance(v, (int, float)) else missing


class DjClassFetcher:
    """V-Archive から 4B / 5B / 6B / 8B の DJ CLASS と、譜面ごとの DJ POWER を取って BridgeState に入れるスレッド。

    - 起動時に全ボタンを取り、その後は interval 秒ごとに取り直す。今のボタン数を先に取る
    - 譜面ごとの DJ POWER は、最初だけ全部の記録を取り、2 回目からは前回より後に更新された記録だけを取る
    - 自己ベストを更新した（NEW RECORD の）リザルトから選曲画面に戻ったら、そのボタン数をすぐ取り直す。
      記録を更新していないプレイでは DJ POWER は変わらないので、取り直さない
    - V-Archive は同時に呼ぶと 429 を返すことがあるので、必ず 1 件ずつ順番に呼ぶ
    """

    RETRY_SEC = 60.0      # 取得に失敗したボタンを再試行するまで（秒）
    BACKOFF_429 = 60.0    # 429 Too Many Requests のあと、すべての問い合わせを止める時間（秒）
    GAP = 0.3             # 続けて呼ぶときの間隔（秒）

    def __init__(self, state: BridgeState, client: VArchiveClient, interval: float) -> None:
        self.state = state
        self.client = client
        self.interval = interval
        self._warned: Dict[str, str] = {}  # 同じエラーを何度もログに出さない
        self._hold_until = 0.0  # 429 のあと、この時刻（time.monotonic）まですべての問い合わせを止める
        self._since: Dict[str, str] = {}  # ボタン数ごとの、取れた記録の一番新しい更新日時
        self._seen: Dict[Tuple[str, int, str], Tuple[Any, ...]] = {}  # 譜面ごとの、最後に V-Archive から取れた値

    def _warn(self, key: str, msg: str) -> None:
        if self._warned.get(key) != msg:
            known = msg in self._warned.values()  # DJ CLASS と DJ POWER の両方で同じエラーになったときは 1 回だけ出す
            self._warned[key] = msg
            if not known:
                log(msg)

    def _failed(self, kind: str, what: str, status: int, code: Any) -> Tuple[str, float]:
        """取得に失敗した理由をログに出す。戻り値は (エラーの種類, 次に取るまでの秒数)"""
        if code == 101:
            self._warn(f"{kind}:all", f"V-Archive にニックネーム「{self.client.nickname}」が見つかりません。"
                                      f"{VARCHIVE_CONFIG_NAME} の nickname を確認してください")
            return "nickname_not_found", self.interval
        if status in (401, 403):
            self._warn(f"{kind}:all", f"V-Archive がトークンを受け付けませんでした（HTTP {status}）。"
                                      f"{VARCHIVE_CONFIG_NAME} の token を確認してください")
            return f"http_{status}", self.interval
        if status == 429:
            self._warn(f"{kind}:all", f"V-Archive から 429 Too Many Requests が返りました。{self.BACKOFF_429:g} 秒待ちます")
            self._hold_until = time.monotonic() + self.BACKOFF_429
            return "rate_limited", self.BACKOFF_429
        why = "通信できません" if status == 0 else f"HTTP {status}" + (f" / errorCode {code}" if code else "")
        self._warn(what, f"{what} を取得できませんでした（{why}）。{self.RETRY_SEC:g} 秒後に再試行します")
        return "unavailable" if status == 0 else f"http_{status}", self.RETRY_SEC

    def _succeeded(self, kind: str, what: str) -> None:
        self._warned.pop(what, None)
        self._warned.pop(f"{kind}:all", None)

    def fetch_powers(self, mode: str) -> float:
        """1 ボタン分の、譜面ごとの DJ POWER を取る。戻り値は次に取るまでの秒数"""
        what = f"DJ POWER {mode}"
        since = self._since.get(mode)
        status, body = self.client.fetch_records(int(mode[0]), since)
        records = body.get("records") if body and body.get("success") else None
        if status != 200 or not isinstance(records, list):
            return self._failed("power", what, status, body.get("errorCode") if body else None)[1]
        self._succeeded("power", what)
        powers: Dict[Tuple[Any, Any], DjPower] = {}
        limits: Dict[Tuple[bool, Any], float] = {}
        latest = since or ""
        for r in records:
            song_id, diff, power = r.get("title"), r.get("pattern"), r.get("djpower")  # title は曲名ではなく song_id
            if not isinstance(song_id, int) or not isinstance(diff, str) or not isinstance(power, (int, float)):
                continue
            power_max, updated = r.get("maxDjpower"), r.get("updatedAt")
            if isinstance(power_max, (int, float)) and r.get("level") is not None:
                limits[(diff == "SC", r["level"])] = power_max
            if isinstance(updated, str):
                latest = max(latest, updated)
            # since は指定した時刻ちょうどの記録も返すので、前に取った記録がまた届く。変わっていなければ反映しない
            # （リザルト画面から読んだ新しい DJ POWER を、V-Archive の古い記録で上書きしないため）
            value = (power, power_max, updated)
            if self._seen.get((mode, song_id, diff)) != value:
                self._seen[(mode, song_id, diff)] = value
                powers[(song_id, diff)] = (power, power_max if isinstance(power_max, (int, float)) else None)
        if latest:
            self._since[mode] = latest
        self.state.merge_dj_powers(mode, powers, limits)
        if powers:
            log(f"{what}: V-Archive から {len(powers)} 譜面の記録を{'更新' if since else '取得'}しました")
        return self.interval

    def fetch_mode(self, mode: str) -> float:
        """1 ボタン分の DJ CLASS を取る。戻り値は次に取るまでの秒数"""
        status, body = self.client.fetch(int(mode[0]))
        code = body.get("errorCode") if isinstance(body, dict) else None
        if status == 200 and isinstance(body, dict) and body.get("success"):
            if body.get("nickname"):  # トークンで取ったときはニックネームを知らないので、V-Archive の値を使う
                self.state.set_dj_class_nickname(str(body["nickname"]))
            info = {"dj_class": body.get("djClass"), "power_sum": body.get("djPowerSum"),
                    "power_conversion": body.get("djPowerConversion"), "max_power": body.get("maxDjPower"),
                    "no_data": False}
            prev = self.state.set_dj_class(mode, info)
            self._succeeded("class", f"DJ CLASS {mode}")
            if prev is not None:
                if prev.get("dj_class"):
                    cls = (info["dj_class"] if prev.get("dj_class") == info["dj_class"]
                           else f"{prev.get('dj_class')} → {info['dj_class']}")
                    log(f"DJ CLASS {mode}: {cls}"
                        f"（DJ POWER {fmt_power(prev.get('power_conversion'))} → {fmt_power(info['power_conversion'])}）")
                else:
                    log(f"DJ CLASS {mode}: {info['dj_class']}（DJ POWER {fmt_power(info['power_conversion'])}）")
            return self.interval
        if code == 111:  # そのボタンの DJ CLASS 情報が無い（記録が足りない）
            if self.state.set_dj_class(mode, {"no_data": True}) is not None:
                log(f"DJ CLASS {mode}: V-Archive にこのボタンの DJ CLASS がありません")
            return self.interval
        error, wait = self._failed("class", f"DJ CLASS {mode}", status, code)
        self.state.set_dj_class_error(mode, error)
        return wait

    def run(self, stop: threading.Event) -> None:
        jobs = [(fetch, m) for fetch in (self.fetch_mode, self.fetch_powers) for m in DJCLASS_MODES]
        due = {job: 0.0 for job in jobs}  # 次に取る時刻（time.monotonic）
        seen_pb, _ = self.state.pb_return()
        while not stop.is_set():
            now = time.monotonic()
            pb_seq, pb_mode = self.state.pb_return()
            if pb_seq != seen_pb:
                seen_pb = pb_seq
                if pb_mode in DJCLASS_MODES:
                    log(f"DJ CLASS・DJ POWER {pb_mode}: 自己ベストを更新して選曲画面に戻ったので取り直します")
                    for job in jobs:
                        if job[1] == pb_mode:
                            due[job] = min(due[job], now)
            current = self.state.dj_class_mode()
            ready = [job for job in jobs if due[job] <= now] if now >= self._hold_until else []
            if not ready:
                stop.wait(1.0)
                continue
            job = next((j for j in ready if j[1] == current), ready[0])
            fetch, mode = job
            try:
                wait = fetch(mode)
            except Exception as e:  # noqa: BLE001 - 取得の失敗でブリッジ本体を止めない
                log(f"V-Archive からの取得中にエラーが起きました（{mode}）: {e!r}")
                wait = self.RETRY_SEC
            due[job] = time.monotonic() + wait
            stop.wait(self.GAP)


def phase_loop(state: BridgeState, stop: threading.Event) -> None:
    while not stop.is_set():
        state.update_phase()
        stop.wait(0.5)


def atomic_write_bytes(path: Path, data: bytes) -> bool:
    tmp = path.with_suffix(path.suffix + ".tmp")
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp.write_bytes(data)
    except OSError:
        return False
    for _ in range(5):
        try:
            os.replace(tmp, path)
            return True
        except OSError:
            time.sleep(0.05)
    return False


# ─────────────────────────────────────────────────────────────────────────────
# HTTP サーバー（OBS ブラウザソース用）
# ─────────────────────────────────────────────────────────────────────────────

def make_handler(state: BridgeState, html_path: Optional[Path], jackets: JacketStore):
    class Handler(BaseHTTPRequestHandler):
        server_version = "OvermaxObsBridge/1.1"

        def _send(self, status: int, ctype: str, body: bytes, cache: str = "no-store") -> None:
            self.send_response(status)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", cache)
            self.send_header("Access-Control-Allow-Origin", "*")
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
            path = self.path.split("?", 1)[0]
            if path in ("/", "/overlay", "/overlay.html"):
                self._send_file(html_path or resource_file("overlay.html"))
            elif path in ("/panel", "/panel.html"):  # 配信レイアウト用の楽曲情報パネル
                self._send_file(resource_file("panel.html"))
            elif path in ("/panel-vertical", "/panel_vertical.html"):  # 縦画面（デュアルフォーマット）用の楽曲情報パネル
                self._send_file(resource_file("panel_vertical.html"))
            elif path in ("/djclass", "/djclass.html"):  # 今のボタン数の DJ CLASS
                self._send_file(resource_file("djclass.html"))
            elif path in ("/djclass-vertical", "/djclass_vertical.html"):  # 縦画面用の DJ CLASS
                self._send_file(resource_file("djclass_vertical.html"))
            elif path in ("/session", "/session.html"):  # セッションの累計（DJ CLASS と同じ大きさ）
                self._send_file(resource_file("session.html"))
            elif path == "/colors.css":  # ボタン数・難易度・DLC の色分け（すべての HTML で共通）
                self._send_file(resource_file("colors.css"), "text/css; charset=utf-8")
            elif path == "/themes.css":  # Windows 風の配信レイアウト用の見た目（パネルで共通）
                self._send_file(resource_file("themes.css"), "text/css; charset=utf-8")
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


# ─────────────────────────────────────────────────────────────────────────────

def run_ocr_test(image_path: str) -> int:
    """スクリーンショットを OCR して、読めた値と検証結果を表示する（読み取り位置の確認用）"""
    if FROZEN and (result_ocr is None or not result_ocr.available()[0]):
        print("この exe には OCR が入っていません。Python 3.8〜3.12 のある PC で build_exe.bat を実行して"
              "作り直すか、Python 版で実行してください\n"
              "  py -3 overmax_obs_bridge.py --ocr-test <画像>")
        return 1
    if result_ocr is None:
        print("result_ocr.py が見つかりません")
        return 1
    ok, why = result_ocr.available()
    if not ok:
        print(f"OCR を使えません（{why}）\n  py -3 -m pip install -r requirements-ocr.txt")
        return 1
    from PIL import Image  # pyright: ignore[reportMissingImports]（任意のパッケージ。上の available() で確認済み）
    try:
        im = Image.open(image_path).convert("RGB")
    except OSError as e:
        print(f"画像を開けません: {e}")
        return 1
    started = time.time()
    reading = result_ocr.ResultReader().read_result(im)
    print(f"画像: {image_path}  ({im.width}x{im.height}, 読み取り {time.time() - started:.1f} 秒)")
    for label, value in zip(result_ocr.JUDGE_LABELS, reading["judge"]):
        print(f"  {label:<8}: {value}")
    for key in ("ring_max100", "ring_max1_90", "ring_break", "best_combo", "rate", "score",
                "dj_power", "dj_class_point", "speed", "new_record_band"):
        print(f"  {key:<15}: {reading[key]}")
    good, status, rec = result_ocr.reconcile(reading)
    print(f"検証: {'OK' if good else 'NG'}  ({status})")
    if rec:
        print(f"  総ノーツ(判定の合計): {rec['total_notes']}")
    return 0 if good else 2


def main() -> int:
    make_output_safe()
    ap = argparse.ArgumentParser(description="Overmax の楽曲情報を OBS に表示するためのブリッジ")
    ap.add_argument("--overmax-dir", help=f"overmax.exe のあるフォルダ（{BRIDGE_CONFIG_NAME} の overmax_dir より優先）。"
                    "どちらも無ければ %%LOCALAPPDATA%%\\Overmax などを自動探索。"
                    "Overmax が起動していなければ、ここの overmax.exe を起動する")
    ap.add_argument("--no-overmax-launch", action="store_true",
                    help="Overmax が起動していなくても、ブリッジから起動しない")
    ap.add_argument("--overmax-port", type=int, default=0,
                    help="Overmax の IPC ポートを直接指定（自動探索しない）")
    ap.add_argument("--port", type=int, default=DEFAULT_BRIDGE_PORT,
                    help=f"このブリッジが待ち受けるポート（既定: {DEFAULT_BRIDGE_PORT}）")
    ap.add_argument("--text-dir", default=str(SCRIPT_DIR / "obs_text"),
                    help="テキストファイルの出力先（既定: スクリプト（exe）と同じ場所の obs_text）")
    ap.add_argument("--no-text", action="store_true", help="テキストファイルを出力しない")
    ap.add_argument("--html",
                    help="ブラウザソースに配信する HTML（既定: overlay.html）")
    ap.add_argument("--no-jacket-download", action="store_true",
                    help="ジャケット画像をネットから取得しない（jackets/ と jacket_cache/ にある画像だけ使う）")
    ap.add_argument("--jacket-url", default=DEFAULT_JACKET_URL,
                    help="ジャケット画像の取得元 URL（{song_id} が曲 ID に置き換わる）")
    ap.add_argument("--select-grace", type=float, default=DEFAULT_SELECT_GRACE,
                    help=f"選曲画面から画面認識が途切れてこの秒数たったらプレイ中とみなす（0 でしない。既定: {DEFAULT_SELECT_GRACE:g}）")
    ap.add_argument("--no-event-log", action="store_true",
                    help="受信したイベントを bridge_events.log に記録しない")
    ap.add_argument("--records-csv", default=str(SCRIPT_DIR / "play_records.csv"),
                    help="プレイ記録の CSV の保存先（既定: スクリプト（exe）と同じ場所の play_records.csv）")
    ap.add_argument("--no-record", action="store_true", help="プレイ記録を保存しない")
    ap.add_argument("--no-ocr", action="store_true",
                    help="リザルト画面の OCR をしない（Overmax から取れる列だけ記録する）")
    ap.add_argument("--ocr-window", default=result_ocr.DEFAULT_WINDOW_TITLE if result_ocr else "DJMAX RESPECT V",
                    help="OCR とスクリーンショットでキャプチャするゲームのウィンドウ名（見つからなければメインモニター全体）")
    ap.add_argument("--screenshot-dir", default=str(SCRIPT_DIR / "screenshots"),
                    help="NEW RECORD のリザルト画面の保存先（既定: スクリプト（exe）と同じ場所の screenshots）")
    ap.add_argument("--no-screenshot", action="store_true",
                    help="NEW RECORD のときにリザルト画面のスクリーンショットを保存しない")
    ap.add_argument("--varchive-config",
                    help=f"DJ CLASS・DJ POWER 用の設定ファイル（既定: スクリプト（exe）と同じ場所の {VARCHIVE_CONFIG_NAME}）")
    ap.add_argument("--varchive-nickname", help=f"V-Archive のニックネーム（{VARCHIVE_CONFIG_NAME} より優先）")
    ap.add_argument("--varchive-token", help=f"V-Archive Open API の照会トークン（{VARCHIVE_CONFIG_NAME} より優先）")
    ap.add_argument("--varchive-api", default=DEFAULT_VARCHIVE_API, help=argparse.SUPPRESS)  # 動作確認用
    ap.add_argument("--djclass-interval", type=float, default=DEFAULT_DJCLASS_INTERVAL,
                    help=f"DJ CLASS・DJ POWER を V-Archive に問い合わせ直す間隔（秒、最小 60。既定: {DEFAULT_DJCLASS_INTERVAL:g}）")
    ap.add_argument("--no-djclass", action="store_true", help="DJ CLASS と譜面ごとの DJ POWER を取得しない")
    ap.add_argument("--ocr-test", metavar="IMAGE",
                    help="リザルト画面のスクリーンショットを OCR して結果を表示し、終了する（動作確認用）")
    args = ap.parse_args()

    if args.ocr_test:
        return run_ocr_test(args.ocr_test)

    if not args.overmax_dir:
        args.overmax_dir = clean_overmax_dir(load_bridge_config(SCRIPT_DIR / BRIDGE_CONFIG_NAME).get("overmax_dir", ""))

    state = BridgeState(select_grace=args.select_grace)
    stop = threading.Event()
    jackets = JacketStore(args.jacket_url, SCRIPT_DIR / "jacket_cache", SCRIPT_DIR / "jackets",
                          online=not args.no_jacket_download)

    try:
        httpd = ThreadingHTTPServer(("127.0.0.1", args.port),
                                    make_handler(state, Path(args.html) if args.html else None, jackets))
    except OSError as e:
        log(f"ポート {args.port} を開けません: {e}  （--port で別の番号を指定してください）")
        return 1
    httpd.daemon_threads = True

    client = OvermaxClient(args, state)
    # 他のスレッドを動かす前に起動する（launch_overmax が DLL の検索先を一時的に変えるため）。
    # ポートを開けなかった（ブリッジがもう動いている）ときは、ここまで来ないので起動しない
    if start_overmax_if_needed(args):
        client.launch_wait_until = time.time() + OVERMAX_START_WAIT
    if not args.no_event_log:
        client.event_log = EventLog(SCRIPT_DIR / "bridge_events.log")
    threading.Thread(target=client.run_forever, args=(stop,), daemon=True).start()
    threading.Thread(target=client.info_loop, args=(stop,), daemon=True).start()
    out_dir = None if args.no_text else Path(args.text_dir)
    if out_dir is not None:
        threading.Thread(target=text_writer_loop, args=(state, out_dir, stop), daemon=True).start()
    threading.Thread(target=phase_loop, args=(state, stop), daemon=True).start()
    threading.Thread(target=jacket_file_loop,
                     args=(state, jackets, out_dir / "jacket.jpg" if out_dir else None, stop),
                     daemon=True).start()

    records_path = Path(args.records_csv)
    # 撮影は標準ライブラリだけでできる（result_ocr.grab_game）ので、OCR のパッケージが無くても --no-ocr でも撮る
    shot_dir = None if args.no_screenshot or result_ocr is None else Path(args.screenshot_dir)
    ocr_note = ""
    reader, disabled_reason, ocr_hint = None, "", ""
    if not args.no_record:
        if args.no_ocr:
            disabled_reason = "--no-ocr"
        elif FROZEN and (result_ocr is None or not result_ocr.available()[0]):
            # build_exe.bat で OCR のパッケージを入れられなかった（Python 3.13 以降でビルドしたなど）exe
            disabled_reason = "この exe には OCR が入っていません"
            ocr_hint = ("Python 3.8〜3.12 のある PC で build_exe.bat を実行して作り直すか、"
                        "Python 版（start_bridge.bat）で起動してください")
        elif result_ocr is None:
            disabled_reason = "result_ocr.py が見つかりません"
        else:
            usable, why = result_ocr.available()
            if usable:
                reader = result_ocr.ResultReader()
            else:
                disabled_reason = why
                ocr_hint = "py -3 -m pip install -r requirements-ocr.txt で OCR が使えます"
        ocr_note = ("OCR 有効（スコア・判定数・DJ POWER も記録）" if reader is not None else
                    f"OCR 無効（{disabled_reason}）→ Overmax から取れる列だけ記録")
    if not args.no_record or shot_dir is not None:
        # --no-record でスクリーンショットだけ撮るときは OCR を使わない（NEW RECORD は Overmax の結果で判定する）
        recorder = PlayRecorder(state, None if args.no_record else PlayRecordWriter(records_path), reader,
                                args.ocr_window, disabled_reason or "disabled", SCRIPT_DIR / "ocr_failed", shot_dir)
        threading.Thread(target=recorder.run, args=(stop,), daemon=True).start()

    djclass_note = "無効（--no-djclass）"
    if not args.no_djclass:
        nickname, token, cfg_path = load_varchive_config(args)
        if nickname or token:
            state.set_dj_class_target(True, nickname or None)
            fetcher = DjClassFetcher(state, VArchiveClient(args.varchive_api, nickname, token),
                                     max(60.0, args.djclass_interval))
            threading.Thread(target=fetcher.run, args=(stop,), daemon=True).start()
            djclass_note = f"{'トークン' if token else nickname} の DJ CLASS と譜面ごとの DJ POWER を V-Archive から取得します"
        else:
            djclass_note = f"無効。{cfg_path or SCRIPT_DIR / VARCHIVE_CONFIG_NAME} に nickname を書くと有効になります"

    log("Overmax → OBS ブリッジを起動しました")
    log(f"  ブラウザソースの URL : http://127.0.0.1:{args.port}/")
    log(f"  配信レイアウト用     : http://127.0.0.1:{args.port}/panel  （692×216、X24 / Y840）")
    log(f"  縦画面レイアウト用   : http://127.0.0.1:{args.port}/panel-vertical  （720×320、X20 / Y0）")
    log(f"  ジャケットだけ表示   : http://127.0.0.1:{args.port}/?view=jacket")
    log(f"  DJ CLASS             : http://127.0.0.1:{args.port}/djclass  （{djclass_note}）")
    log(f"  DJ CLASS（縦画面）   : http://127.0.0.1:{args.port}/djclass-vertical  （300×320、X760 / Y0）")
    log(f"  セッションの累計     : http://127.0.0.1:{args.port}/session  （440×216。OCR が使えるときだけ）")
    log(f"  状態確認用 JSON      : http://127.0.0.1:{args.port}/state.json")
    if out_dir is not None:
        log(f"  テキスト・画像出力先 : {out_dir.resolve()}")
    if not args.no_record:
        log(f"  プレイ記録（CSV）    : {records_path.resolve()}")
        log(f"                         {ocr_note}")
        if ocr_hint:
            log(f"                         → {ocr_hint}")
    if shot_dir is not None:
        log(f"  スクリーンショット   : {shot_dir.resolve()}  （NEW RECORD のリザルト画面）")
    elif not args.no_screenshot:
        log("  スクリーンショット   : result_ocr.py が見つからないため撮りません")
    log("  終了するには Ctrl+C")

    try:
        httpd.serve_forever(poll_interval=0.5)
    except KeyboardInterrupt:
        pass
    finally:
        stop.set()
        httpd.server_close()
        log("終了しました")
    return 0


if __name__ == "__main__":
    code = main()
    if FROZEN and code != 0:
        # exe をダブルクリックで起動したとき、エラーを読む前にウィンドウが閉じないようにする（start_bridge.bat の pause の代わり）
        try:
            input("Enter キーで終了します")
        except (EOFError, KeyboardInterrupt):
            pass
    sys.exit(code)
