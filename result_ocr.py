"""
リザルト画面の OCR（プレイ記録 CSV 用）

DJMAX のリザルト画面を画面キャプチャし、Overmax が教えてくれないスコア・各判定の数・
BEST COMBO・DJ POWER などを読み取ります。overmax_obs_bridge.py から任意機能として使われます。

必要なパッケージ（無くてもブリッジ本体は動き、Overmax から取れる列だけ記録します）:
  py -3 -m pip install -r requirements-ocr.txt

NEW RECORD のリザルト画面のスクリーンショット（grab_game / encode_png）は標準ライブラリだけで撮るので、
このパッケージが無くても使えます。
"""

# 外部パッケージはすべて任意で、無い環境でも編集するので、エディター（Pylance）に import のエラーを出させない
# pyright: reportMissingImports=false

from __future__ import annotations

import ctypes
import importlib.util
import re
import struct
import threading
import zlib
from collections import Counter
from typing import Any, Dict, List, Optional, Tuple, cast

REF_W, REF_H = 1920, 1080  # 読み取り位置の基準になる画面サイズ（他の解像度は拡大縮小して合わせる）
DEFAULT_WINDOW_TITLE = "DJMAX RESPECT V"

# 判定欄の 12 行（上から MAX 100%, 90%, … 10%, 1%, BREAK）
JUDGE_LABELS = ["max_100", "max_90", "max_80", "max_70", "max_60", "max_50",
                "max_40", "max_30", "max_20", "max_10", "max_1", "break"]
JUDGE_WEIGHTS = [100, 90, 80, 70, 60, 50, 40, 30, 20, 10, 1, 0]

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

# 前処理の組み合わせ（拡大率, 方式）。複数の読み取り結果を多数決にして、暗い行の取りこぼしを減らす
VARIANTS = ((4, "rgb"), (3, "rgb"), (4, "max_inv"))

# OCR（onnxruntime）が使うスレッド数。RapidOCR の既定（-1）では全コアを使い、待ちの間もスピンして CPU を手放さないため、
# リザルト画面で読むたびに CPU 使用率が 100% に張り付いていた（4 コアの計測で 1 回の読み取りに CPU 3.4 秒。1 スレッドなら 1.9 秒）。
# 1 にすると推論は呼んだスレッドの上だけで動く
OCR_THREADS = 1

# 画面の画素の比較（カウントアップ演出が終わったかを OCR せずに確かめる）。
# 同じ画面でも描画の揺らぎで値が少しだけ変わることがあるので、差がこれ以下の画素は変わっていないとみなす
# （数字が変われば、文字と背景の差でこれよりずっと大きく変わる）
PIXEL_TOL = 24


def _judge_box(i: int) -> Tuple[int, int, int, int]:
    cy = JUDGE_ROW_Y0 + JUDGE_ROW_STEP * i
    return JUDGE_ROW_X[0], cy - JUDGE_ROW_HALF, JUDGE_ROW_X[1], cy + JUDGE_ROW_HALF


# カウントアップ演出で変わる、位置の決まった読み取り範囲（判定欄の 12 行と RATE・SCORE など）。
# ここの画素が止まるまでは OCR しない（演出の途中の値を読んでも捨てるだけなので）
STILL_BOXES = [_judge_box(i) for i in range(len(JUDGE_LABELS))] + [
    ROI[k] for k in ("rate", "score", "dj_power", "dj_class_point", "speed")]

_ZERO_LIKE = "。oO〇○Ｏ"  # 0 が丸（。）などに誤認識されることがある
_PERIOD_LIKE = "。．"


def _norm_int(text: str) -> str:
    text = "".join("0" if c in _ZERO_LIKE else c for c in text)
    return re.sub(r"[^0-9]", "", text)


def _norm_float(text: str) -> str:
    text = "".join("." if c in _PERIOD_LIKE else ("0" if c in "oO〇○Ｏ" else c) for c in text)
    return re.sub(r"[^0-9.]", "", text)


# 項目の種類ごとに（正規化、形式の正規表現）。形式に合わない読み取りは票に数えない
KINDS = {
    "count": (_norm_int, re.compile(r"^\d{1,5}$")),
    "score": (_norm_int, re.compile(r"^\d{1,7}$")),
    "rate": (_norm_float, re.compile(r"^\d{1,3}\.\d{2}$")),
    "dj_power": (_norm_float, re.compile(r"^\d{1,3}\.\d{1,4}$")),
    "dj_class_point": (_norm_float, re.compile(r"^\d{3,5}\.\d{1,4}$")),
    "speed": (_norm_float, re.compile(r"^\d{1,2}\.\d$")),
}


def available() -> Tuple[bool, str]:
    """OCR に必要なパッケージがそろっているか。(使える, 足りないものの説明)"""
    missing = []
    for module, package in (("mss", "mss"), ("PIL", "Pillow"), ("numpy", "numpy"),
                            ("rapidocr_onnxruntime", "rapidocr-onnxruntime")):
        if importlib.util.find_spec(module) is None:
            missing.append(package)
    if missing:
        return False, "未インストール: " + ", ".join(missing)
    return True, ""


# ─────────────────────────────────────────────────────────────────────────────
# 画面キャプチャ
# ─────────────────────────────────────────────────────────────────────────────

class _RECT(ctypes.Structure):
    _fields_ = [("left", ctypes.c_long), ("top", ctypes.c_long),
                ("right", ctypes.c_long), ("bottom", ctypes.c_long)]


class _POINT(ctypes.Structure):
    _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]


_dpi_done = False


def _make_dpi_aware() -> None:
    """表示倍率が 100% 以外でも座標が物理ピクセルで揃うようにする（プロセスで 1 回だけ）"""
    global _dpi_done
    if _dpi_done:
        return
    _dpi_done = True
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception:  # noqa: BLE001 - 既に設定済み・古い Windows などは無視
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:  # noqa: BLE001
            pass


def find_game_rect(title: str = DEFAULT_WINDOW_TITLE) -> Optional[Tuple[int, int, int, int]]:
    """ゲームウィンドウのクライアント領域（left, top, width, height）。見つからなければ None"""
    try:
        user32 = ctypes.windll.user32
    except AttributeError:  # Windows 以外
        return None
    user32.FindWindowW.restype = ctypes.c_void_p
    user32.FindWindowW.argtypes = [ctypes.c_wchar_p, ctypes.c_wchar_p]
    user32.IsIconic.argtypes = [ctypes.c_void_p]
    user32.GetClientRect.argtypes = [ctypes.c_void_p, ctypes.POINTER(_RECT)]
    user32.ClientToScreen.argtypes = [ctypes.c_void_p, ctypes.POINTER(_POINT)]
    hwnd = user32.FindWindowW(None, title)
    if not hwnd or user32.IsIconic(hwnd):
        return None
    rect, pt = _RECT(), _POINT(0, 0)
    if not user32.GetClientRect(hwnd, ctypes.byref(rect)) or not user32.ClientToScreen(hwnd, ctypes.byref(pt)):
        return None
    if rect.right <= 0 or rect.bottom <= 0:
        return None
    return pt.x, pt.y, rect.right, rect.bottom


def game_is_foreground(title: str = DEFAULT_WINDOW_TITLE) -> bool:
    """ゲームのウィンドウが前面（操作中）か。前面なら、他のウィンドウが重なって写り込むことはまず無い"""
    try:
        user32 = ctypes.windll.user32
    except AttributeError:  # Windows 以外
        return False
    user32.FindWindowW.restype = ctypes.c_void_p
    user32.FindWindowW.argtypes = [ctypes.c_wchar_p, ctypes.c_wchar_p]
    user32.GetForegroundWindow.restype = ctypes.c_void_p
    hwnd = user32.FindWindowW(None, title)
    return bool(hwnd) and hwnd == user32.GetForegroundWindow()


def capture_game(title: str = DEFAULT_WINDOW_TITLE):
    """ゲーム画面を PIL.Image (RGB) で返す。ウィンドウが見つからなければプライマリモニター全体"""
    import mss
    from PIL import Image
    _make_dpi_aware()
    rect = find_game_rect(title)
    with mss.mss() as sct:  # mss はスレッドごとに作る必要がある
        if rect:
            left, top, width, height = rect
            region = {"left": left, "top": top, "width": width, "height": height}
        else:
            region = sct.monitors[1]
        shot = sct.grab(region)
    return Image.frombytes("RGB", shot.size, shot.bgra, "raw", "BGRX")


# ─────────────────────────────────────────────────────────────────────────────
# スクリーンショット（NEW RECORD のリザルト画面の保存用）
# OCR のパッケージが無くても撮れるよう、標準ライブラリだけで撮って PNG にする（撮り方は mss と同じ GDI の BitBlt）
# ─────────────────────────────────────────────────────────────────────────────

class _BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [("biSize", ctypes.c_uint32), ("biWidth", ctypes.c_int32), ("biHeight", ctypes.c_int32),
                ("biPlanes", ctypes.c_uint16), ("biBitCount", ctypes.c_uint16),
                ("biCompression", ctypes.c_uint32), ("biSizeImage", ctypes.c_uint32),
                ("biXPelsPerMeter", ctypes.c_int32), ("biYPelsPerMeter", ctypes.c_int32),
                ("biClrUsed", ctypes.c_uint32), ("biClrImportant", ctypes.c_uint32)]


class _BITMAPINFO(ctypes.Structure):
    _fields_ = [("bmiHeader", _BITMAPINFOHEADER), ("bmiColors", ctypes.c_uint32 * 3)]


_gdi_cache = None


def _gdi():
    """(user32, gdi32)。ハンドルが 64 ビットでも切り詰められないよう型を指定する。
    find_game_rect が使う ctypes.windll.user32 の設定と混ざらないよう、別に読み込む"""
    global _gdi_cache
    if _gdi_cache is None:
        vp, i = ctypes.c_void_p, ctypes.c_int
        user32, gdi32 = ctypes.WinDLL("user32"), ctypes.WinDLL("gdi32")
        for func, restype, argtypes in (
            (user32.GetWindowDC, vp, [vp]),
            (user32.ReleaseDC, i, [vp, vp]),
            (user32.GetSystemMetrics, i, [i]),
            (gdi32.CreateCompatibleDC, vp, [vp]),
            (gdi32.CreateCompatibleBitmap, vp, [vp, i, i]),
            (gdi32.SelectObject, vp, [vp, vp]),
            (gdi32.BitBlt, i, [vp, i, i, i, i, vp, i, i, ctypes.c_uint32]),
            (gdi32.GetDIBits, i, [vp, vp, ctypes.c_uint, ctypes.c_uint, vp, vp, ctypes.c_uint]),
            (gdi32.DeleteObject, i, [vp]),
            (gdi32.DeleteDC, i, [vp]),
        ):
            func.restype, func.argtypes = restype, argtypes
        _gdi_cache = (user32, gdi32)
    return _gdi_cache


def grab_game(title: str = DEFAULT_WINDOW_TITLE) -> Tuple[int, int, bytes]:
    """ゲーム画面を撮り、(幅, 高さ, 上の行からの BGRA の画素) を返す。ウィンドウが見つからなければプライマリモニター全体"""
    _make_dpi_aware()
    user32, gdi32 = _gdi()
    rect = find_game_rect(title)
    if rect:
        left, top, width, height = rect
    else:
        left, top, width, height = 0, 0, user32.GetSystemMetrics(0), user32.GetSystemMetrics(1)
    srcdc = user32.GetWindowDC(None)
    if not srcdc:
        raise OSError("画面の DC を取得できませんでした")
    memdc = gdi32.CreateCompatibleDC(srcdc)
    bmp = gdi32.CreateCompatibleBitmap(srcdc, width, height)
    try:
        if not memdc or not bmp:
            raise OSError("キャプチャ用のビットマップを作れませんでした")
        old = gdi32.SelectObject(memdc, bmp)
        copied = gdi32.BitBlt(memdc, 0, 0, width, height, srcdc, left, top, 0x00CC0020 | 0x40000000)  # SRCCOPY | CAPTUREBLT
        gdi32.SelectObject(memdc, old)  # GetDIBits の前に DC から外しておく
        if not copied:
            raise OSError("画面をコピーできませんでした（BitBlt）")
        bmi = _BITMAPINFO()
        h = bmi.bmiHeader
        h.biSize, h.biWidth, h.biHeight = ctypes.sizeof(_BITMAPINFOHEADER), width, -height  # 負の高さ = 上の行から
        h.biPlanes, h.biBitCount, h.biCompression = 1, 32, 0  # BI_RGB
        buf = ctypes.create_string_buffer(width * height * 4)
        if gdi32.GetDIBits(memdc, bmp, 0, height, buf, ctypes.byref(bmi), 0) != height:  # DIB_RGB_COLORS
            raise OSError("画素を取り出せませんでした（GetDIBits）")
        return width, height, buf.raw
    finally:
        if bmp:
            gdi32.DeleteObject(bmp)
        if memdc:
            gdi32.DeleteDC(memdc)
        user32.ReleaseDC(None, srcdc)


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
        left, top, right, bottom = _judge_box(i)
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


def encode_png(width: int, height: int, bgra: bytes) -> bytes:
    """grab_game の画素を PNG（RGB・フィルターなし）にする"""
    rgb = bytearray(width * height * 3)
    rgb[0::3], rgb[1::3], rgb[2::3] = bgra[2::4], bgra[1::4], bgra[0::4]
    stride, view = width * 3, memoryview(rgb)
    raw = b"".join(b"\x00" + view[y * stride:(y + 1) * stride] for y in range(height))  # 各行の先頭はフィルターの種類（0）

    def chunk(tag: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)  # 8 ビット・RGB
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) + chunk(b"IDAT", zlib.compress(raw, 6)) + chunk(b"IEND", b"")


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


# ─────────────────────────────────────────────────────────────────────────────
# 読み取り
# ─────────────────────────────────────────────────────────────────────────────

class ResultReader:
    def __init__(self) -> None:
        self._engine = None
        self._lock = threading.Lock()

    def warmup(self) -> None:
        """初回の読み取りが遅くならないよう、モデルを先に読み込んでおく"""
        self._get_engine()

    def _get_engine(self):
        with self._lock:
            if self._engine is None:
                from rapidocr_onnxruntime import RapidOCR
                try:
                    self._engine = RapidOCR(intra_op_num_threads=OCR_THREADS, inter_op_num_threads=OCR_THREADS)
                except TypeError:  # スレッド数を指定できない古い版
                    self._engine = RapidOCR()
            return self._engine

    def _recognize(self, arr) -> str:
        engine = self._get_engine()
        with self._lock:
            res, _ = engine(arr, use_det=False, use_cls=False, use_rec=True)
        return res[0][0] if res else ""

    def _read_field(self, im, box: Tuple[int, int, int, int], kind: str) -> Optional[str]:
        """切り出した領域を数通りの前処理で読み、形式に合うものの多数決を返す。1 つも無ければ None"""
        import numpy as np
        from PIL import Image, ImageChops, ImageOps
        normalize, pattern = KINDS[kind]
        crop = im.crop(box)
        votes: Counter = Counter()
        order: List[str] = []
        for i, (scale, mode) in enumerate(VARIANTS):
            c = crop.resize((crop.width * scale, crop.height * scale),
                            Image.LANCZOS)  # pyright: ignore[reportAttributeAccessIssue]（Pillow の型情報に無いだけ）
            if mode == "max_inv":
                r, g, b = c.split()
                c = ImageChops.invert(ImageOps.autocontrast(
                    ImageChops.lighter(ImageChops.lighter(r, g), b), cutoff=2)).convert("RGB")
            c = ImageOps.expand(c, border=20, fill=(0, 0, 0))
            text = normalize(self._recognize(np.array(c)))
            if text and pattern.match(text):
                votes[text] += 1
                if text not in order:
                    order.append(text)
            # 残りの前処理の票がすべて 2 位に入っても 1 位が変わらないなら、残りは読まない
            # （最初の 2 つが同じ値なら 3 つ目は結果を変えない。読み取りの 3 分の 1 が省ける）
            ranked = sorted(votes.values(), reverse=True) + [0, 0]
            if ranked[0] > ranked[1] + len(VARIANTS) - 1 - i:
                break
        if not votes:
            return None
        top = max(votes.values())
        return next(t for t in order if votes[t] == top)  # 同数なら先に読めた方（最も素直な前処理）

    def _find_ring_labels(self, im) -> Dict[str, Tuple[int, int, int, int]]:
        """リングの周りの見出しを文字検出で探し、{キー: 見出しの枠（1920x1080 基準）} を返す"""
        import numpy as np
        x0, y0 = RING_AREA[0], RING_AREA[1]
        engine = self._get_engine()
        with self._lock:
            res, _ = engine(np.array(im.crop(RING_AREA)), use_det=True, use_cls=False, use_rec=True)
        found: Dict[str, Tuple[float, Tuple[int, int, int, int]]] = {}
        for box, text, score in res or []:
            t = re.sub(r"\s", "", str(text)).upper()
            if "." in t or "．" in t:  # RATE（91.90% / 100.00% など）を見出しと取り違えない
                continue
            for key, pattern in RING_LABELS:
                if pattern.search(t):
                    xs, ys = [p[0] for p in box], [p[1] for p in box]
                    rect = (int(min(xs)) + x0, int(min(ys)) + y0, int(max(xs)) + x0, int(max(ys)) + y0)
                    if key not in found or float(score) > found[key][0]:
                        found[key] = (float(score), rect)
                    break
        return {key: rect for key, (_, rect) in found.items()}

    @staticmethod
    def _number_above(im, label: Tuple[int, int, int, int]) -> Tuple[int, int, int, int]:
        """見出しのすぐ上にある数字の範囲。色のついた列（数字）があればそこに絞る"""
        import numpy as np
        left, top, right, _ = label
        box = (left - RING_NUMBER_PAD, top - RING_NUMBER_TOP, right + RING_NUMBER_PAD, top - 1)
        a = np.asarray(im.crop(box), dtype=np.int16)[:-4]  # 下端は見出しの帯の縁がかかるので除く
        cols = np.where(((a.max(axis=2) - a.min(axis=2)) > RING_DIGIT_SAT).sum(axis=0) >= 3)[0]
        if len(cols) == 0:
            return box
        return box[0] + int(cols.min()) - 10, box[1], box[0] + int(cols.max()) + 10, box[3]

    @staticmethod
    def _band_is_new_record(im) -> bool:
        import numpy as np
        a = np.asarray(im.crop(NEW_RECORD_BAND), dtype=np.int16)
        r, g, b = a[..., 0], a[..., 1], a[..., 2]
        orange = (r > 200) & (g > 80) & (g < 210) & (b < 90)
        return float(orange.mean()) >= NEW_RECORD_RATIO

    def read_result(self, im) -> Dict[str, Any]:
        """リザルト画面の画像から数値を読む。読めなかった項目は None"""
        from PIL import Image
        if im.size != (REF_W, REF_H):
            if abs(im.width / im.height - REF_W / REF_H) > 0.02:
                raise ValueError(f"画面の縦横比が 16:9 ではありません（{im.width}x{im.height}）")
            im = im.resize((REF_W, REF_H), Image.LANCZOS)  # pyright: ignore[reportAttributeAccessIssue]

        def to_int(s: Optional[str]) -> Optional[int]:
            return int(s) if s is not None else None

        def to_float(s: Optional[str]) -> Optional[float]:
            return float(s) if s is not None else None

        boxes: List[Tuple[int, int, int, int]] = []  # 数字を読んだ範囲（1920x1080 基準）

        def field(box: Tuple[int, int, int, int], kind: str) -> Optional[str]:
            boxes.append(box)
            return self._read_field(im, box, kind)

        judge = [to_int(field(_judge_box(i), "count")) for i in range(len(JUDGE_LABELS))]
        labels = self._find_ring_labels(im)

        def ring(key: str) -> Optional[int]:
            # 見出しが見つからなければ None（決まった位置を読むと、別の見出しの数字を拾ってしまうことがある）
            return to_int(field(self._number_above(im, labels[key]), "count")) if key in labels else None

        best_combo = ring("best_combo")
        if best_combo is None:
            best_combo = to_int(field(ROI["best_combo"], "count"))
        return {
            "judge": judge,
            "ring_max100": ring("ring_max100"),
            "ring_max1_90": ring("ring_max1_90"),
            "ring_break": ring("ring_break"),
            "best_combo": best_combo,
            "rate": to_float(field(ROI["rate"], "rate")),
            "score": to_int(field(ROI["score"], "score")),
            "dj_power": to_float(field(ROI["dj_power"], "dj_power")),
            "dj_class_point": to_float(field(ROI["dj_class_point"], "dj_class_point")),
            "speed": to_float(field(ROI["speed"], "speed")),
            "new_record_band": self._band_is_new_record(im),
            # regions_unchanged で、次に撮った画面の数字が変わっていないか（読み直す必要があるか）を確かめるのに使う
            "read_boxes": boxes,
        }


# ─────────────────────────────────────────────────────────────────────────────
# 検証
# ─────────────────────────────────────────────────────────────────────────────

def reconcile(reading: Dict[str, Any], overmax_rate: Optional[float] = None
              ) -> Tuple[bool, str, Optional[Dict[str, Any]]]:
    """読み取り結果を画面上の重複する値で突き合わせる。戻り値は (採用できるか, 状態の説明, 確定した値)。

    ・MAX 100% と BREAK は画面の 2 か所（左の判定欄とリングの周り）に出る。MAX 90%〜1% の合計は
      リングの周りの「MAX 1~90%」と一致する。どれか 1 つだけ読めなかったときは、この関係から補う。
      リングの周りの見出しが見つからなかった値は None で、突き合わせをしない。
    ・Rate は判定の加重平均、SCORE は Rate×10000 の切り捨てで、どちらも判定の数から計算できる
      （2 枚のスクリーンショットで確認）。食い違っても記録は残し、状態に warn を付ける
      （ゲーム側の仕様差で誤って捨てないため）。
    """
    j: List[Optional[int]] = list(reading["judge"])
    inferred: List[str] = []

    def fail(reason: str):
        return False, f"failed:{reason}", None

    # MAX 100% / BREAK は 2 か所の読み取りを突き合わせる
    for idx, other_key in ((0, "ring_max100"), (11, "ring_break")):
        other = reading.get(other_key)
        if j[idx] is None and other is not None:
            j[idx] = other
            inferred.append(JUDGE_LABELS[idx])
        elif j[idx] is not None and other is not None and j[idx] != other:
            return fail(f"{JUDGE_LABELS[idx]}_mismatch({j[idx]}!={other})")

    # MAX 90%〜1% の合計は「MAX 1~90%」と一致する
    mid = j[1:11]
    c190 = reading.get("ring_max1_90")
    unknown = [i for i, v in enumerate(mid) if v is None]
    mid_sum = sum(v for v in mid if v is not None)
    if c190 is not None:
        if len(unknown) == 1:
            value = c190 - mid_sum
            if value < 0:
                return fail("max_1_90_sum_mismatch")
            j[1 + unknown[0]] = value
            inferred.append(JUDGE_LABELS[1 + unknown[0]])
        elif not unknown and mid_sum != c190:
            return fail(f"max_1_90_sum_mismatch({mid_sum}!={c190})")

    missing = [JUDGE_LABELS[i] for i, v in enumerate(j) if v is None]
    if missing:
        return fail("unreadable:" + "+".join(missing))
    for name in ("rate", "score", "best_combo"):
        if reading.get(name) is None:
            return fail(f"unreadable:{name}")

    counts = [v for v in j if v is not None]  # 上の missing の確認で、None が残っていないと分かっている
    total = sum(counts)
    rate, score, best_combo = reading["rate"], reading["score"], reading["best_combo"]
    if total <= 0:
        return fail("no_notes")
    if not 0 <= rate <= 100:
        return fail("rate_out_of_range")
    if not 0 <= score <= 1_000_000:
        return fail("score_out_of_range")
    # BEST COMBO は判定の合計を超えることがある（実測: 判定 1226 件で 1386）ので、上限では検証しない

    warnings: List[str] = []
    weighted = sum(w * n for w, n in zip(JUDGE_WEIGHTS, counts))
    if abs(weighted / total - rate) > 0.011:
        warnings.append("rate_formula")
    if abs(weighted * 10000 // total - score) > 1:
        warnings.append("score_formula")
    if overmax_rate is not None and abs(overmax_rate - rate) > 0.011:
        warnings.append("overmax_rate_differs")

    status = "warn:" + "+".join(warnings) if warnings else "ok"
    if inferred:
        status += ";inferred=" + "+".join(inferred)
    record = {
        "rate": rate, "score": score, "best_combo": best_combo, "total_notes": total,
        "judge": dict(zip(JUDGE_LABELS, counts)),
        "dj_power": reading.get("dj_power"),
        "dj_class_point": reading.get("dj_class_point"),
        "speed": reading.get("speed"),
        "new_record_band": bool(reading.get("new_record_band")),
    }
    return True, status, record


def stable_key(record: Dict[str, Any]) -> Tuple[Any, ...]:
    """カウントアップ演出の途中でないか確かめるための比較キー"""
    return (record["rate"], record["score"], record["best_combo"], tuple(record["judge"].values()),
            record["dj_power"], record["dj_class_point"])
