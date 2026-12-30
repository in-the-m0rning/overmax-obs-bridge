"""ブリッジの起動（オプションの解釈と、各スレッド・HTTP サーバーの開始）"""

from __future__ import annotations

import threading
import time
from pathlib import Path

from .cli import build_parser
from .config import BRIDGE_CONFIG_NAME, VARCHIVE_CONFIG_NAME, clean_overmax_dir, load_bridge_config, load_varchive_config
from .ocr.ocr_test import run_ocr_test
from .ocr.reader import ResultReader, available as ocr_available
from .output.jacket import JacketStore, jacket_file_loop
from .output.server import BridgeServer, make_handler, web_version
from .output.text import text_writer_loop
from .overmax.client import EventLog, OvermaxClient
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

    try:
        httpd = BridgeServer(("127.0.0.1", args.port), make_handler(state, html_path, jackets))
    except OSError as e:
        log(f"ポート {args.port} を開けません: {e}")
        log("  → ブリッジがもう起動していないか確認してください。ほかのソフトが使っているときは、--port で別の番号を指定してください")
        return 1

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
    # 撮影は標準ライブラリだけでできる（ocr/capture.py の grab_game）ので、OCR のパッケージが無くても --no-ocr でも撮る
    shot_dir = None if args.no_screenshot else Path(args.screenshot_dir)
    ocr_note = ""
    reader, disabled_reason, ocr_hint = None, "", ""
    if not args.no_record:
        if args.no_ocr:
            disabled_reason = "--no-ocr"
        elif FROZEN and not ocr_available()[0]:
            # build_exe.bat で OCR のパッケージを入れられなかった（Python 3.13 以降でビルドしたなど）exe
            disabled_reason = "この exe には OCR が入っていません"
            ocr_hint = ("Python 3.8〜3.12 のある PC で build_exe.bat を実行して作り直すか、"
                        "Python 版（start_bridge.bat）で起動してください")
        else:
            usable, why = ocr_available()
            if usable:
                reader = ResultReader()
            else:
                disabled_reason = why
                ocr_hint = "py -3 -m pip install -r requirements-ocr.txt で OCR が使えます"
        ocr_note = ("OCR 有効（スコア・判定数・DJ POWER も記録）" if reader is not None else
                    f"OCR 無効（{disabled_reason}）→ Overmax から取れる列だけ記録")
    writer = PlayRecordWriter(records_path)
    history = read_history([writer.path, writer.pending_path])
    state.load_history(history)
    # --no-record では保存も OCR もせず、履歴とスクリーンショットのためだけに動かす（NEW RECORD は Overmax の結果で判定する）
    recorder = PlayRecorder(state, None if args.no_record else writer, reader,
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
    if history:
        log(f"  プレイ履歴           : {records_path.name} から過去のプレイ {len(history)} 件を読み込みました")
    if shot_dir is not None:
        log(f"  スクリーンショット   : {shot_dir.resolve()}  （NEW RECORD のリザルト画面）")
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
