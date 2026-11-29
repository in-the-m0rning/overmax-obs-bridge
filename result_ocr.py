"""
リザルト画面の OCR（プレイ記録 CSV 用）

DJMAX のリザルト画面を画面キャプチャし、Overmax が教えてくれないスコア・各判定の数・
BEST COMBO・DJ POWER などを読み取ります。overmax_obs_bridge.py から任意機能として使われます。

必要なパッケージ（無くてもブリッジ本体は動き、Overmax から取れる列だけ記録します）:
  py -3 -m pip install -r requirements-ocr.txt
"""

from __future__ import annotations

import ctypes
import importlib.util
import re
import threading
from collections import Counter
from typing import Any, Dict, List, Optional, Tuple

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
    "center_max100": (600, 352, 705, 395),   # 輪の左の「MAX 100%」件数
    "center_max1_90": (1220, 352, 1320, 395),  # 輪の右の「MAX 1~90%」件数
    "top_break": (1100, 168, 1175, 212),     # 輪の右上の BREAK 件数
    "best_combo": (1110, 534, 1230, 575),
    "rate": (895, 603, 1025, 645),
    "score": (780, 708, 1145, 805),
    "dj_power": (910, 905, 1040, 948),
    "dj_class_point": (1568, 553, 1710, 595),
    "speed": (100, 725, 175, 780),
}
NEW_RECORD_BAND = (760, 852, 1160, 892)
NEW_RECORD_RATIO = 0.78  # 帯の中のオレンジ画素の割合（リザルト画面では約 0.86、それ以外はほぼ 0）

# 前処理の組み合わせ（拡大率, 方式）。複数の読み取り結果を多数決にして、暗い行の取りこぼしを減らす
VARIANTS = ((4, "rgb"), (3, "rgb"), (4, "max_inv"))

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
        for scale, mode in VARIANTS:
            c = crop.resize((crop.width * scale, crop.height * scale), Image.LANCZOS)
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
        if not votes:
            return None
        top = max(votes.values())
        return next(t for t in order if votes[t] == top)  # 同数なら先に読めた方（最も素直な前処理）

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
            im = im.resize((REF_W, REF_H), Image.LANCZOS)

        def to_int(s: Optional[str]) -> Optional[int]:
            return int(s) if s is not None else None

        def to_float(s: Optional[str]) -> Optional[float]:
            return float(s) if s is not None else None

        judge = []
        for i in range(len(JUDGE_LABELS)):
            cy = JUDGE_ROW_Y0 + JUDGE_ROW_STEP * i
            box = (JUDGE_ROW_X[0], cy - JUDGE_ROW_HALF, JUDGE_ROW_X[1], cy + JUDGE_ROW_HALF)
            judge.append(to_int(self._read_field(im, box, "count")))
        return {
            "judge": judge,
            "center_max100": to_int(self._read_field(im, ROI["center_max100"], "count")),
            "center_max1_90": to_int(self._read_field(im, ROI["center_max1_90"], "count")),
            "top_break": to_int(self._read_field(im, ROI["top_break"], "count")),
            "best_combo": to_int(self._read_field(im, ROI["best_combo"], "count")),
            "rate": to_float(self._read_field(im, ROI["rate"], "rate")),
            "score": to_int(self._read_field(im, ROI["score"], "score")),
            "dj_power": to_float(self._read_field(im, ROI["dj_power"], "dj_power")),
            "dj_class_point": to_float(self._read_field(im, ROI["dj_class_point"], "dj_class_point")),
            "speed": to_float(self._read_field(im, ROI["speed"], "speed")),
            "new_record_band": self._band_is_new_record(im),
        }


# ─────────────────────────────────────────────────────────────────────────────
# 検証
# ─────────────────────────────────────────────────────────────────────────────

def reconcile(reading: Dict[str, Any], overmax_rate: Optional[float] = None
              ) -> Tuple[bool, str, Optional[Dict[str, Any]]]:
    """読み取り結果を画面上の重複する値で突き合わせる。戻り値は (採用できるか, 状態の説明, 確定した値)。

    ・MAX 100% と BREAK は画面の 2 か所に出る。MAX 90%〜1% の合計は「MAX 1~90%」と一致する。
      どれか 1 つだけ読めなかったときは、この関係から補う。
    ・Rate は判定の加重平均、SCORE は Rate×10000 の切り捨てで、どちらも判定の数から計算できる
      （2 枚のスクリーンショットで確認）。食い違っても記録は残し、状態に warn を付ける
      （ゲーム側の仕様差で誤って捨てないため）。
    """
    j: List[Optional[int]] = list(reading["judge"])
    inferred: List[str] = []

    def fail(reason: str):
        return False, f"failed:{reason}", None

    # MAX 100% / BREAK は 2 か所の読み取りを突き合わせる
    for idx, other_key in ((0, "center_max100"), (11, "top_break")):
        other = reading.get(other_key)
        if j[idx] is None and other is not None:
            j[idx] = other
            inferred.append(JUDGE_LABELS[idx])
        elif j[idx] is not None and other is not None and j[idx] != other:
            return fail(f"{JUDGE_LABELS[idx]}_mismatch({j[idx]}!={other})")

    # MAX 90%〜1% の合計は「MAX 1~90%」と一致する
    mid = j[1:11]
    c190 = reading.get("center_max1_90")
    unknown = [i for i, v in enumerate(mid) if v is None]
    if c190 is not None:
        if len(unknown) == 1:
            value = c190 - sum(v for v in mid if v is not None)
            if value < 0:
                return fail("max_1_90_sum_mismatch")
            j[1 + unknown[0]] = value
            inferred.append(JUDGE_LABELS[1 + unknown[0]])
        elif not unknown and sum(mid) != c190:
            return fail(f"max_1_90_sum_mismatch({sum(mid)}!={c190})")

    missing = [JUDGE_LABELS[i] for i, v in enumerate(j) if v is None]
    if missing:
        return fail("unreadable:" + "+".join(missing))
    for name in ("rate", "score", "best_combo"):
        if reading.get(name) is None:
            return fail(f"unreadable:{name}")

    total = sum(j)
    rate, score, best_combo = reading["rate"], reading["score"], reading["best_combo"]
    if total <= 0:
        return fail("no_notes")
    if not 0 <= rate <= 100:
        return fail("rate_out_of_range")
    if not 0 <= score <= 1_000_000:
        return fail("score_out_of_range")
    # BEST COMBO は判定の合計を超えることがある（実測: 判定 1226 件で 1386）ので、上限では検証しない

    warnings: List[str] = []
    weighted = sum(w * n for w, n in zip(JUDGE_WEIGHTS, j))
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
        "judge": dict(zip(JUDGE_LABELS, j)),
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
