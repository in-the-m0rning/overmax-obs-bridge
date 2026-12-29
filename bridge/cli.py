"""コマンドラインオプション"""

from __future__ import annotations

import argparse

from .config import BRIDGE_CONFIG_NAME, VARCHIVE_CONFIG_NAME
from .ocr.capture import DEFAULT_WINDOW_TITLE
from .output.jacket import DEFAULT_JACKET_URL
from .paths import SCRIPT_DIR
from .state import DEFAULT_SELECT_GRACE
from .varchive.client import DEFAULT_VARCHIVE_API
from .varchive.fetcher import DEFAULT_DJCLASS_INTERVAL

DEFAULT_BRIDGE_PORT = 30250


def build_parser() -> argparse.ArgumentParser:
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
    ap.add_argument("--ocr-window", default=DEFAULT_WINDOW_TITLE,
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
    return ap
