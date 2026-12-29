"""ゲーム画面のキャプチャ（OCR 用の capture_game と、スクリーンショット用の grab_game / encode_png）"""

# 外部パッケージはすべて任意で、無い環境でも編集するので、エディター（Pylance）に import のエラーを出させない
# pyright: reportMissingImports=false

from __future__ import annotations

import ctypes
import struct
import zlib
from typing import Optional, Tuple

DEFAULT_WINDOW_TITLE = "DJMAX RESPECT V"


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
