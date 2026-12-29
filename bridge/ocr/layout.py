"""リザルト画面の読み取り位置と、OCR を使わずに画素だけで確かめる判定
（NEW RECORD の帯・判定欄が写っているか、数字が止まっているか）"""

# 外部パッケージはすべて任意で、無い環境でも編集するので、エディター（Pylance）に import のエラーを出させない
# pyright: reportMissingImports=false

from __future__ import annotations

import re
from collections import Counter
from typing import List, Tuple, cast

REF_W, REF_H = 1920, 1080  # 読み取り位置の基準になる画面サイズ（他の解像度は拡大縮小して合わせる）

# 判定欄の 12 行（上から MAX 100%, 90%, … 10%, 1%, BREAK）
JUDGE_LABELS = ["max_100", "max_90", "max_80", "max_70", "max_60", "max_50",
                "max_40", "max_30", "max_20", "max_10", "max_1", "break"]

# ─────────────────────────────────────────────────────────────────────────────
# 読み取り位置（1920x1080 基準の left, top, right, bottom）。数字の桁数が増えても収まる余裕を持たせてある
# ─────────────────────────────────────────────────────────────────────────────
JUDGE_ROW_X = (340, 428)
JUDGE_ROW_Y0, JUDGE_ROW_STEP, JUDGE_ROW_HALF = 296, 30, 16  # 1 行目の中心 Y、行間、行の高さの半分
ROI = {
    "best_combo": (1110, 534, 1230, 575),  # BEST COMBO の見出しが見つからなかったときだけ使う
    "rate": (895, 603, 1025, 645),
    "score": (780, 708, 1145, 805),
    "dj_power": (910, 905, 1040, 948),
    "dj_class_point": (1568, 553, 1710, 595),
    "speed": (100, 725, 175, 780),
}
# 自己ベストを更新したときに RATE と SCORE の下に出る、プレイ前の自己ベストとの差（▲29.73% / ▲297279）。
# (探す範囲, ▲ の幅)。中央揃えで桁数によって位置が変わるので、赤い ▲ を探して、その右側の数字だけを読む
GAIN = {
    "rate_gain": ((880, 640, 1030, 672), 14),
    "score_gain": ((840, 800, 1090, 844), 22),
}
GAIN_ARROW_TOL = 3  # ▲ の幅の誤差（実測: 91 枚で 12〜14 と 22）
NEW_RECORD_BAND = (760, 852, 1160, 892)
NEW_RECORD_RATIO = 0.78  # 帯の中のオレンジ画素の割合（リザルト画面では約 0.86、それ以外はほぼ 0）

# 判定欄（JUDGEMENT DETAILS）の数字の色（RGB。JUDGE_LABELS と同じ順）。数字は不透明なので、背景や値によらずこの色になる。
# 判定欄は NEW RECORD の帯より遅れて表示されるので、出そろったかをこの色で見分ける（judge_panel_level_bgra）
JUDGE_COLORS = [(255, 195, 0), (255, 190, 6), (253, 177, 21), (251, 160, 40), (250, 141, 61), (248, 121, 85),
                (246, 101, 108), (244, 82, 129), (242, 67, 146), (241, 56, 159), (241, 56, 159), (187, 0, 0)]
JUDGE_COLOR_TOL = 12     # この差までは同じ色とみなす
JUDGE_COLOR_PIXELS = 4   # 1 行にこの数以上あれば表示されている（1 画素おきの実測: 1920x1080 で 18 以上、出ていなければ 0）
JUDGE_LEVEL_MIN = 0.78   # これより暗い画面（リザルト画面を抜けるときの暗転）では、表示されていないとみなす
JUDGE_LEVEL_FULL = 0.97  # これ以上なら暗転していないとみなす

# リングの周りの数字（MAX 100% / MAX 1~90% / BREAK / BEST COMBO）は、判定数の割合で位置が変わる。
# そこでこの範囲を文字検出して見出しを探し、見出しのすぐ上にある数字を読む
RING_AREA = (465, 140, 1450, 640)
RING_LABELS = (  # (読み取り結果のキー, 見出しの文字（空白を除いて大文字）に当てはめる正規表現)。上から順に試す
    ("best_combo", re.compile(r"COMB|OMBO")),
    ("ring_max1_90", re.compile(r"1\D?9[0O]%|MAX1\D?9[0O]")),
    ("ring_max100", re.compile(r"1[0O]{2}%|MAX1[0O]{2}")),
    ("ring_break", re.compile(r"REAK|BREA")),  # 光の演出で一部が隠れることがある（実測: REAK）
)
RING_NUMBER_TOP = 42  # 数字の欄は見出しの上端からこの高さの範囲
RING_NUMBER_PAD = 30  # 数字は見出しの左寄せか右寄せなので、左右に余裕を持たせる
# 数字は色つき（黄・ピンク・赤・金）で背景は灰色。1 桁の数字は広い範囲のままだと読めない（実測: MAX 1~90% の 1）ので、
# 彩度（RGB の最大 - 最小）がこれより高い画素のある列に絞って読む
RING_DIGIT_SAT = 80
RING_DIGIT_PAD = 10  # 絞った列の左右につける余白
# ランクの周りで光る星（黄〜オレンジ）は BREAK の見出しに重なることがあり、彩度で絞ると数字と一緒に切り出して「1」と読んでしまう
# （実測: 6 → 16、0 → 10）。BREAK の数字は赤なので、赤と緑の差が RING_DIGIT_SAT より大きい画素で絞る。
# 余白が狭いと 1 桁の 0 が読めないので広くする（実測: 72 枚で、10 なら 6 枚が読めず、18 なら全部読めた）
RING_BREAK_PAD = 18

# 画面の画素の比較（カウントアップ演出が終わったかを OCR せずに確かめる）。
# 同じ画面でも描画の揺らぎで値が少しだけ変わることがあるので、差がこれ以下の画素は変わっていないとみなす
# （数字が変われば、文字と背景の差でこれよりずっと大きく変わる）
PIXEL_TOL = 24


def judge_box(i: int) -> Tuple[int, int, int, int]:
    cy = JUDGE_ROW_Y0 + JUDGE_ROW_STEP * i
    return JUDGE_ROW_X[0], cy - JUDGE_ROW_HALF, JUDGE_ROW_X[1], cy + JUDGE_ROW_HALF


# カウントアップ演出で変わる、位置の決まった読み取り範囲（判定欄の 12 行と RATE・SCORE など）。
# ここの画素が止まるまでは OCR しない（演出の途中の値を読んでも捨てるだけなので）
STILL_BOXES = [judge_box(i) for i in range(len(JUDGE_LABELS))] + [
    ROI[k] for k in ("rate", "score", "dj_power", "dj_class_point", "speed")] + [area for area, _ in GAIN.values()]


def band_is_new_record_bgra(width: int, height: int, bgra: bytes, step: int = 2) -> bool:
    """grab_game の画素に NEW RECORD の帯が写っているか（ResultReader._band_is_new_record と同じ判定を標準ライブラリだけで）。
    暗転や切り替わりの途中の画面では帯の色が変わるので、リザルト画面がきちんと写っているかの目安にも使える。
    速さのため step 画素おきに見る"""
    sx, sy = width / REF_W, height / REF_H
    left, top = int(NEW_RECORD_BAND[0] * sx), int(NEW_RECORD_BAND[1] * sy)
    right, bottom = min(int(NEW_RECORD_BAND[2] * sx), width), min(int(NEW_RECORD_BAND[3] * sy), height)
    stride, hits, total = width * 4, 0, 0
    for y in range(top, bottom, step):
        row = bgra[y * stride + left * 4:y * stride + right * 4]
        for b, g, r in zip(row[0::4 * step], row[1::4 * step], row[2::4 * step]):
            total += 1
            if r > 200 and 80 < g < 210 and b < 90:
                hits += 1
    return total > 0 and hits / total >= NEW_RECORD_RATIO


def judge_panel_level_bgra(width: int, height: int, bgra: bytes) -> float:
    """grab_game の画素に、判定欄（JUDGEMENT DETAILS）の 12 行の数字がすべて写っているか。
    写っていれば画面の明るさ（暗転していなければ 1.0。暗転の途中は 1 未満）、写っていなければ 0.0 を返す"""
    sx, sy, stride = width / REF_W, height / REF_H, width * 4
    step = 2 if height >= REF_H else 1  # 速さのため 1 画素おきに見る。小さい画面では数字が細く、色の混ざらない画素が少ないので全部見る

    def pixels(i: int):
        left, top, right, bottom = judge_box(i)
        x0, x1 = int(left * sx), min(int(right * sx), width)
        for y in range(int(top * sy), min(int(bottom * sy), height), step):
            row = bgra[y * stride + x0 * 4:y * stride + x1 * 4]
            yield from zip(row[2::4 * step], row[1::4 * step], row[0::4 * step])  # (R, G, B)

    # 1 行目（黄色）の数字の画素で一番多い明るさから、画面全体がどれだけ暗くなっているかを求める
    r0, g0, _ = JUDGE_COLORS[0]
    reds = Counter(r for r, g, b in pixels(0) if r >= r0 * JUDGE_LEVEL_MIN
                   and b <= JUDGE_COLOR_TOL and abs(g - r * g0 / r0) <= JUDGE_COLOR_TOL)
    if not reds:
        return 0.0
    level = reds.most_common(1)[0][0] / r0
    for i, color in enumerate(JUDGE_COLORS):
        cr, cg, cb = (c * level for c in color)
        hits = sum(1 for r, g, b in pixels(i)
                   if abs(r - cr) <= JUDGE_COLOR_TOL and abs(g - cg) <= JUDGE_COLOR_TOL and abs(b - cb) <= JUDGE_COLOR_TOL)
        if hits < JUDGE_COLOR_PIXELS:
            return 0.0
    return 1.0 if level >= JUDGE_LEVEL_FULL else level


def judge_panel_visible(im) -> bool:
    """capture_game で撮った画面に、判定欄（JUDGEMENT DETAILS）の 12 行の数字がすべて写っているか。
    演出の途中や、報酬の画面（GOT REWARDS）などが重なっていて読めない画面を、OCR せずに見分けるのに使う"""
    return judge_panel_level_bgra(im.width, im.height, im.tobytes("raw", "BGRX")) > 0


def regions_unchanged(a, b, boxes: List[Tuple[int, int, int, int]], tol: int = PIXEL_TOL) -> bool:
    """capture_game で撮った 2 枚の画面で、boxes（1920x1080 基準。画面の大きさに合わせて拡大縮小する）の範囲の画素が
    変わっていないか。変わっていなければ、その範囲の数字は止まっている（読み直しても同じ値になる）"""
    from PIL import ImageChops
    if a.size != b.size:
        return False
    w, h = a.size
    for left, top, right, bottom in boxes:
        box = (left * w // REF_W, top * h // REF_H, -(-right * w // REF_W), -(-bottom * h // REF_H))  # 外側に丸める
        # RGB の画像なので、getextrema はチャンネルごとの (最小, 最大) を返す
        extrema = cast(Tuple[Tuple[int, int], ...], ImageChops.difference(a.crop(box), b.crop(box)).getextrema())
        if any(hi > tol for _, hi in extrema):
            return False
    return True
