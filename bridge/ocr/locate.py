"""位置が変わる数字を、画素の色だけを頼りに探す（OCR は使わない。画面はどれも 1920x1080 に合わせた Pillow の画像）"""

# 外部パッケージはすべて任意で、無い環境でも編集するので、エディター（Pylance）に import のエラーを出させない
# pyright: reportMissingImports=false

from __future__ import annotations

from typing import Optional

from .layout import (GAIN, GAIN_ARROW_TOL, NEW_RECORD_BAND, NEW_RECORD_RATIO, RING_BREAK_PAD, RING_DIGIT_PAD,
                     RING_DIGIT_SAT, RING_NUMBER_PAD, RING_NUMBER_TOP, Box)


def number_above(im, label: Box, key: str) -> Box:
    """リングの周りの見出し（key は RING_LABELS のキー）のすぐ上にある数字の範囲。色のついた列（数字）があればそこに絞る"""
    import numpy as np
    left, top, right, _ = label
    box = (left - RING_NUMBER_PAD, top - RING_NUMBER_TOP, right + RING_NUMBER_PAD, top - 1)
    a = np.asarray(im.crop(box), dtype=np.int16)[:-4]  # 下端は見出しの帯の縁がかかるので除く
    if key == "ring_break":  # 光る星を数字と一緒に切り出さないよう、赤い列だけにする
        color, pad = a[..., 0] - a[..., 1], RING_BREAK_PAD
    else:
        color, pad = a.max(axis=2) - a.min(axis=2), RING_DIGIT_PAD
    cols = np.where((color > RING_DIGIT_SAT).sum(axis=0) >= 3)[0]
    if len(cols) == 0:
        return box
    return box[0] + int(cols.min()) - pad, box[1], box[0] + int(cols.max()) + pad, box[3]


def gain_digits(im, key: str) -> Optional[Box]:
    """プレイ前の自己ベストとの差（▲29.73% など。key は GAIN のキー）の数字の範囲。▲ を数字と読み間違えないよう、▲ の右側に絞る。
    ▲ が見つからなければ None"""
    import numpy as np
    area, arrow_width = GAIN[key]
    a = np.asarray(im.crop(area), dtype=np.int16)
    r, g, b = a[..., 0], a[..., 1], a[..., 2]
    red = (r > 150) & (g < 70) & (b > 45) & (b < 130) & (r - b > 90)
    cols = np.where(red.sum(axis=0) >= 2)[0]
    if len(cols) == 0:
        return None
    # 背景も赤いことがあるので、左端から続いている列の数が ▲ の幅と合うかを確かめる
    gaps = np.where(np.diff(cols) > 1)[0]
    last = int(cols[gaps[0]] if len(gaps) else cols[-1])
    if abs(last - int(cols[0]) + 1 - arrow_width) > GAIN_ARROW_TOL:
        return None
    return area[0] + last + 2, area[1], area[2], area[3]


def band_is_new_record(im) -> bool:
    """NEW RECORD の帯が写っているか（スクリーンショット用の band_is_new_record_bgra と同じ判定）"""
    import numpy as np
    a = np.asarray(im.crop(NEW_RECORD_BAND), dtype=np.int16)
    r, g, b = a[..., 0], a[..., 1], a[..., 2]
    orange = (r > 200) & (g > 80) & (g < 210) & (b < 90)
    return float(orange.mean()) >= NEW_RECORD_RATIO
