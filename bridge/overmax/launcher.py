"""Overmax の起動（ブリッジの起動時に Overmax が動いていなければ起動する）"""

from __future__ import annotations

import argparse
import os
import subprocess
from pathlib import Path
from typing import Optional

from ..config import BRIDGE_CONFIG_NAME, OVERMAX_EXE_NAME
from ..paths import SCRIPT_DIR
from ..util import log
from .endpoint import overmax_dirs

# ブリッジが Overmax を起動したあと、この秒数は「接続できません」の警告を出さずに待つ（Overmax は起動時に更新を確かめる）
OVERMAX_START_WAIT = 30.0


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
