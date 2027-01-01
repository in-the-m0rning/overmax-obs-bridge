"""ブリッジの起動（オプションの解釈と、各スレッド・HTTP サーバーの開始）

起動後に動いているもの（どれも BridgeState を通してやり取りする。矢印は情報の向き）:
  OvermaxClient.run_forever   Overmax のイベントを受け取る → BridgeState
  SongBuilder.info_loop       曲名・レベルなど、足りない楽曲情報を取る → BridgeState
  phase_loop                  時間がたつと変わる状態（phase・スコアの保留）を進める → BridgeState
  PlayRecorder.run            リザルト画面を OCR する → BridgeState・CSV・スクリーンショット
  DjClassFetcher.run          V-Archive から DJ CLASS と DJ POWER を取る → BridgeState
  text_writer_loop            BridgeState → テキストファイル
  jacket_file_loop            BridgeState → jacket.jpg
  HTTP サーバー（メイン）     BridgeState → ブラウザソース（接続ごとにスレッドが 1 つ）
"""

from __future__ import annotations

import argparse
import threading
import time
from pathlib import Path
from typing import Any, Callable, List, Optional, Tuple

from .cli import build_parser
from .config import BRIDGE_CONFIG_NAME, VARCHIVE_CONFIG_NAME, clean_overmax_dir, load_bridge_config, load_varchive_config
from .ocr.ocr_test import run_ocr_test
from .ocr.reader import ResultReader, available as ocr_available
from .output.jacket import JacketStore, jacket_file_loop
from .output.server import BridgeServer, make_handler, web_version
from .output.text import text_writer_loop
from .overmax.client import OvermaxClient
from .overmax.event_log import EventLog
from .overmax.launcher import OVERMAX_START_WAIT, start_overmax_if_needed
from .paths import FROZEN, SCRIPT_DIR
from .record.history import read_history
from .record.recorder import PlayRecorder
from .record.writer import PlayRecordWriter
from .state import BridgeState
from .util import log, make_output_safe
from .varchive.client import VArchiveClient
from .varchive.fetcher import DjClassFetcher


def phase_loop(state: BridgeState, stop: threading.Event) -> None:
    while not stop.is_set():
        state.update_phase()
        stop.wait(0.5)


def start_thread(target: Callable[..., None], *args: Any) -> None:
    threading.Thread(target=target, args=args, daemon=True).start()


def start_overmax_client(args: argparse.Namespace, state: BridgeState, stop: threading.Event) -> None:
    client = OvermaxClient(args, state)
    # 他のスレッドを動かす前に起動する（launch_overmax が DLL の検索先を一時的に変えるため）
    if start_overmax_if_needed(args):
        client.launch_wait_until = time.time() + OVERMAX_START_WAIT
    if not args.no_event_log:
        client.event_log = EventLog(SCRIPT_DIR / "bridge_events.log")
    start_thread(client.run_forever, stop)
    start_thread(client.songs.info_loop, stop)


def prepare_ocr(args: argparse.Namespace) -> Tuple[Optional[ResultReader], List[str]]:
    """プレイ記録の OCR を使えるようにする。戻り値は (使えなければ None, 起動時に表示する説明の行)"""
    if args.no_record:
        return None, []
    hint = ""
    if args.no_ocr:
        reason = "--no-ocr"
    else:
        usable, reason = ocr_available()
        if usable:
            return ResultReader(), ["OCR 有効（スコア・判定数・DJ POWER も記録）"]
        if FROZEN:
            # build_exe.bat で OCR のパッケージを入れられなかった（Python 3.13 以降でビルドしたなど）exe
            reason = "この exe には OCR が入っていません"
            hint = ("Python 3.8〜3.12 のある PC で build_exe.bat を実行して作り直すか、"
                    "Python 版（start_bridge.bat）で起動してください")
        else:
            hint = "py -3 -m pip install -r requirements-ocr.txt で OCR が使えます"
    return None, [f"OCR 無効（{reason}）→ Overmax から取れる列だけ記録"] + ([f"→ {hint}"] if hint else [])


def start_recorder(args: argparse.Namespace, state: BridgeState, stop: threading.Event) -> List[str]:
    """プレイ記録・プレイ履歴・スクリーンショット。戻り値は起動時に表示する行"""
    records_path = Path(args.records_csv)
    # 撮影は標準ライブラリだけでできる（ocr/capture.py の grab_game）ので、OCR のパッケージが無くても --no-ocr でも撮る
    shot_dir = None if args.no_screenshot else Path(args.screenshot_dir)
    reader, ocr_notes = prepare_ocr(args)
    writer = PlayRecordWriter(records_path)
    history = read_history([writer.path, writer.pending_path])
    state.load_history(history)
    # --no-record では保存も OCR もせず、履歴とスクリーンショットのためだけに動かす（NEW RECORD は Overmax の結果で判定する）
    recorder = PlayRecorder(state, None if args.no_record else writer, reader, args.ocr_window,
                            SCRIPT_DIR / "ocr_failed", shot_dir)
    start_thread(recorder.run, stop)

    notes = []
    if not args.no_record:
        notes.append(f"  プレイ記録（CSV）    : {records_path.resolve()}")
        notes += [f"                         {note}" for note in ocr_notes]
    if history:
        notes.append(f"  プレイ履歴           : {records_path.name} から過去のプレイ {len(history)} 件を読み込みました")
    if shot_dir is not None:
        notes.append(f"  スクリーンショット   : {shot_dir.resolve()}  （NEW RECORD のリザルト画面）")
    return notes


def start_djclass(args: argparse.Namespace, state: BridgeState, stop: threading.Event) -> str:
    """V-Archive からの取得。戻り値は起動時に表示する説明"""
    if args.no_djclass:
        return "無効（--no-djclass）"
    nickname, token, cfg_path = load_varchive_config(args)
    if not nickname and not token:
        return f"無効。{cfg_path or SCRIPT_DIR / VARCHIVE_CONFIG_NAME} に nickname を書くと有効になります"
    state.set_dj_class_target(True, nickname or None)
    client = VArchiveClient(args.varchive_api, nickname, token)
    start_thread(DjClassFetcher(state, client, max(60.0, args.djclass_interval)).run, stop)
    return f"{'トークン' if token else nickname} の DJ CLASS と譜面ごとの DJ POWER を V-Archive から取得します"


def log_urls(port: int, djclass_note: str) -> None:
    base = f"http://127.0.0.1:{port}"
    log("Overmax → OBS ブリッジを起動しました")
    log(f"  ブラウザソースの URL : {base}/")
    log(f"  配信レイアウト用     : {base}/panel  （692×216、X24 / Y840）")
    log(f"  縦画面レイアウト用   : {base}/panel-vertical  （720×320、X20 / Y0）")
    log(f"  ジャケットだけ表示   : {base}/?view=jacket")
    log(f"  DJ CLASS             : {base}/djclass  （{djclass_note}）")
    log(f"  DJ CLASS（縦画面）   : {base}/djclass-vertical  （300×320、X760 / Y0）")
    log(f"  セッションの累計     : {base}/session  （440×216。OCR が使えるときだけ）")
    log(f"  状態確認用 JSON      : {base}/state.json")


def main() -> int:
    make_output_safe()
    args = build_parser().parse_args()
    if args.ocr_test:
        return run_ocr_test(args.ocr_test)
    if not args.overmax_dir:
        args.overmax_dir = clean_overmax_dir(load_bridge_config(SCRIPT_DIR / BRIDGE_CONFIG_NAME).get("overmax_dir", ""))

    state = BridgeState(select_grace=args.select_grace)
    stop = threading.Event()
    jackets = JacketStore(args.jacket_url, SCRIPT_DIR / "jacket_cache", SCRIPT_DIR / "jackets",
                          online=not args.no_jacket_download)
    html_path = Path(args.html) if args.html else None
    state.web_version = web_version(html_path)

    # 最初にポートを開く。開けなければ（ブリッジがもう動いているなど）、Overmax も各スレッドも起動せずに終わる
    try:
        httpd = BridgeServer(("127.0.0.1", args.port), make_handler(state, html_path, jackets))
    except OSError as e:
        log(f"ポート {args.port} を開けません: {e}")
        log("  → ブリッジがもう起動していないか確認してください。ほかのソフトが使っているときは、--port で別の番号を指定してください")
        return 1

    start_overmax_client(args, state, stop)
    out_dir = None if args.no_text else Path(args.text_dir)
    if out_dir is not None:
        start_thread(text_writer_loop, state, out_dir, stop)
    start_thread(phase_loop, state, stop)
    start_thread(jacket_file_loop, state, jackets, out_dir / "jacket.jpg" if out_dir else None, stop)
    record_notes = start_recorder(args, state, stop)
    djclass_note = start_djclass(args, state, stop)

    log_urls(args.port, djclass_note)
    if out_dir is not None:
        log(f"  テキスト・画像出力先 : {out_dir.resolve()}")
    for note in record_notes:
        log(note)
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
