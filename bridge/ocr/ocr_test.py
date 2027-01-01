"""--ocr-test: スクリーンショットを 1 枚読んで結果を表示する（読み取り位置の確認用）"""

from __future__ import annotations

import time

from ..judge import JUDGE_COLUMNS
from ..paths import FROZEN
from .reader import ResultReader, available
from .reconcile import reconcile


def run_ocr_test(image_path: str) -> int:
    """スクリーンショットを OCR して、読めた値と検証結果を表示する（読み取り位置の確認用）"""
    if FROZEN and not available()[0]:
        print("この exe には OCR が入っていません。Python 3.8〜3.12 のある PC で build_exe.bat を実行して"
              "作り直すか、Python 版で実行してください\n"
              "  py -3 overmax_obs_bridge.py --ocr-test <画像>")
        return 1
    ok, why = available()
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
    reading = ResultReader().read_result(im)
    print(f"画像: {image_path}  ({im.width}x{im.height}, 読み取り {time.time() - started:.1f} 秒)")
    for label, value in zip(JUDGE_COLUMNS, reading["judge"]):
        print(f"  {label:<8}: {value}")
    for key in ("ring_max100", "ring_max1_90", "ring_break", "best_combo", "rate", "score",
                "dj_power", "dj_class_point", "speed", "new_record_band", "rate_gain", "score_gain"):
        print(f"  {key:<15}: {reading[key]}")
    good, status, rec = reconcile(reading)
    print(f"検証: {'OK' if good else 'NG'}  ({status})")
    if rec:
        print(f"  総ノーツ(判定の合計): {rec['total_notes']}")
        if rec["prev_best_rate"] is not None:
            print(f"  プレイ前の自己ベスト: {rec['prev_best_rate']:.2f}")
    return 0 if good else 2
