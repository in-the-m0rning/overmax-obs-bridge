"""
リザルト画面の OCR（プレイ記録 CSV 用）

capture_game で撮ったリザルト画面から、Overmax が教えてくれないスコア・各判定の数・
BEST COMBO・DJ POWER などを読み取ります（読んだ値の検証は reconcile.py）。任意機能です。

ResultReader.read_result の流れ:
  1. 位置の決まった数字（判定欄・RATE・SCORE など）と、リングの周りの見出しの検出を、同時に始める
  2. 見出しが見つかったら、そのすぐ上の数字（MAX 100% など）も読み始める
  3. すべて終わるのを待ってまとめる
前回の画面から画素が変わっていない範囲は、読み直さずに前回の値を使う（_Fields）。

必要なパッケージ（無くてもブリッジ本体は動き、Overmax から取れる列だけ記録します）:
  py -3 -m pip install -r requirements-ocr.txt
"""

# 外部パッケージはすべて任意で、無い環境でも編集するので、エディター（Pylance）に import のエラーを出させない
# pyright: reportMissingImports=false

from __future__ import annotations

import importlib.util
import os
import re
import threading
from collections import Counter
from concurrent.futures import Future, ThreadPoolExecutor
from typing import Any, Dict, List, Optional, Tuple

from ..judge import JUDGE_COLUMNS
from .layout import GAIN, REF_H, REF_W, RING_AREA, RING_LABELS, ROI, Box, judge_box, regions_unchanged
from .locate import band_is_new_record, gain_digits, number_above

# 前処理の組み合わせ（拡大率, 方式）。複数の読み取り結果を多数決にして、暗い行の取りこぼしを減らす
VARIANTS = ((4, "rgb"), (3, "rgb"), (4, "max_inv"))

# OCR（onnxruntime）が使うスレッド数。RapidOCR の既定（-1）では全コアを使い、待ちの間もスピンして CPU を手放さないため、
# リザルト画面で読むたびに CPU 使用率が 100% に張り付いていた（4 コアの計測で 1 回の読み取りに CPU 3.4 秒。1 スレッドなら 1.9 秒）。
# 1 にすると推論は呼んだスレッドの上だけで動く
OCR_THREADS = 1
# 同時に読む数。1 回の読み取りは数字 23 か所と見出しの検出で CPU を 1.6 秒使い、1 つずつだとそのまま 1.6 秒かかる。
# 同時に読んでも CPU を使う量の合計は変わらない。ゲームや配信ソフトの邪魔をしないよう論理コア数の 4 分の 1 までにし、
# 見出しの検出（0.55 秒。分けられない）より短くはならないので 3 で止める
OCR_WORKERS = max(1, min(3, (os.cpu_count() or 1) // 4))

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


class ResultReader:
    def __init__(self) -> None:
        self._engine = None
        self._lock = threading.Lock()  # エンジンを二重に作らないためのロック。文字の読み取りは複数のスレッドから同時に呼んでよい
        self._pool = ThreadPoolExecutor(OCR_WORKERS, thread_name_prefix="ocr")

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
        res, _ = self._get_engine()(arr, use_det=False, use_cls=False, use_rec=True)
        return res[0][0] if res else ""

    def _read_field(self, im, box: Box, kind: str) -> Optional[str]:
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

    def _find_ring_labels(self, im) -> Dict[str, Box]:
        """リングの周りの見出しを文字検出で探し、{キー: 見出しの枠（1920x1080 基準）} を返す。
        文字検出（use_det）はエンジンの中に状態を持つので、同時に 2 つ以上動かさないこと"""
        import numpy as np
        x0, y0 = RING_AREA[0], RING_AREA[1]
        res, _ = self._get_engine()(np.array(im.crop(RING_AREA)), use_det=True, use_cls=False, use_rec=True)
        found: Dict[str, Tuple[float, Box]] = {}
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

    def read_result(self, im, prev: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        """リザルト画面の画像から数値を読む。読めなかった項目は None。
        prev に前回の戻り値を渡すと、そのとき読んだ画面から画素が変わっていない範囲は、読み直さずに前回の値を使う"""
        im.load()  # 複数のスレッドから切り出すので、先に読み込んでおく
        shot, im = im, _fit_to_reference(im)  # shot は、次の画面と比べるための、大きさを変える前の画面
        fields = _Fields(self, im, shot, prev["fields"] if prev else {})

        # 見出しの検出が一番長くかかるので、先に始める。見出しは動かないので、全部見つかっていて変わっていなければ探し直さない
        label_task: Optional["Future[Dict[str, Box]]"] = None
        labels, labels_shot = prev["labels"] if prev else ({}, None)
        if len(labels) < len(RING_LABELS) or not regions_unchanged(labels_shot, shot, list(labels.values())):
            label_task = self._pool.submit(self._find_ring_labels, im)

        # 位置の決まった数字。プレイ前の自己ベストとの差は、更新したときだけ読む
        new_record = band_is_new_record(im)
        judge = [fields.start(judge_box(i), "count") for i in range(len(JUDGE_COLUMNS))]
        fixed = {name: fields.start(ROI[name], name) for name in ("rate", "score", "dj_power", "dj_class_point", "speed")}
        rate_gain = fields.start_gain("rate_gain", "rate") if new_record else None
        score_gain = fields.start_gain("score_gain", "score") if new_record else None

        # リングの周りの数字。見出しが見つからない値は None（決まった位置を読むと、別の見出しの数字を拾ってしまうことがある）
        if label_task is not None:
            labels, labels_shot = label_task.result(), shot
        ring = {key: fields.start(number_above(im, label, key), "count") for key, label in labels.items()}
        best_combo = fields.integer(ring.get("best_combo"))
        if best_combo is None:
            best_combo = fields.integer(fields.start(ROI["best_combo"], "count"))

        reading = {
            "judge": [fields.integer(key) for key in judge],
            "ring_max100": fields.integer(ring.get("ring_max100")),
            "ring_max1_90": fields.integer(ring.get("ring_max1_90")),
            "ring_break": fields.integer(ring.get("ring_break")),
            "best_combo": best_combo,
            "rate": fields.decimal(fixed["rate"]),
            "score": fields.integer(fixed["score"]),
            "dj_power": fields.decimal(fixed["dj_power"]),
            "dj_class_point": fields.decimal(fixed["dj_class_point"]),
            "speed": fields.decimal(fixed["speed"]),
            "new_record_band": new_record,
            "rate_gain": fields.decimal(rate_gain),
            "score_gain": fields.integer(score_gain),
        }
        # 次に撮った画面で、数字が変わっていないか（読み直す必要があるか）を regions_unchanged で確かめるための範囲。
        # value_boxes は、突き合わせにだけ使うリングの周りの 3 つを除いた、記録する値の範囲
        checks = {ring[key][0] for key in ("ring_max100", "ring_max1_90", "ring_break") if key in ring}
        read_boxes = fields.boxes()
        return dict(reading, read_boxes=read_boxes, value_boxes=[box for box in read_boxes if box not in checks],
                    fields=fields.done, labels=(labels, labels_shot))


def _fit_to_reference(im):
    """読み取り位置の基準（1920x1080）に大きさを合わせる"""
    from PIL import Image
    if im.size == (REF_W, REF_H):
        return im
    if abs(im.width / im.height - REF_W / REF_H) > 0.02:
        raise ValueError(f"画面の縦横比が 16:9 ではありません（{im.width}x{im.height}）")
    return im.resize((REF_W, REF_H), Image.LANCZOS)  # pyright: ignore[reportAttributeAccessIssue]


FieldKey = Tuple[Box, str]  # 読む範囲（1920x1080 基準）と種類（KINDS のキー）


class _Fields:
    """1 枚の画面の、数字ごとの読み取り。start で始め（終わるのは待たない）、integer・decimal で終わるのを待って値を受け取る"""

    def __init__(self, reader: ResultReader, im, shot, old: Dict[FieldKey, Tuple[Optional[str], Any]]) -> None:
        self._reader, self._im, self._shot = reader, im, shot
        # 読めた文字と、その文字を読んだ画面。old は前回の分で、使い回した値は元の画面をそのまま引き継ぐ
        # （直前の画面と比べ続けると、少しずつ変わったときに気づけない）
        self._old = old
        self.done: Dict[FieldKey, Tuple[Optional[str], Any]] = {}
        self._tasks: Dict[FieldKey, "Future[Optional[str]]"] = {}
        self._empty: List[Box] = []  # 数字が見つからず、読まなかった範囲

    def start(self, box: Box, kind: str) -> FieldKey:
        """読み取りを始める。前回から画素が変わっていなければ、前回の値を使う"""
        key = (box, kind)
        if key in self._old and regions_unchanged(self._old[key][1], self._shot, [box]):
            self.done[key] = self._old[key]
        else:
            self._tasks[key] = self._reader._pool.submit(self._reader._read_field, self._im, box, kind)
        return key

    def start_gain(self, key: str, kind: str) -> Optional[FieldKey]:
        """プレイ前の自己ベストとの差（key は GAIN のキー）を読み始める。▲ が無ければ None"""
        box = gain_digits(self._im, key)
        if box is None:
            self._empty.append(GAIN[key][0])  # ▲ があとから出たら読み直す
            return None
        return self.start(box, kind)

    def _text(self, key: Optional[FieldKey]) -> Optional[str]:
        if key is None:
            return None
        if key not in self.done:
            self.done[key] = (self._tasks[key].result(), self._shot)
        return self.done[key][0]

    def integer(self, key: Optional[FieldKey]) -> Optional[int]:
        text = self._text(key)
        return int(text) if text is not None else None

    def decimal(self, key: Optional[FieldKey]) -> Optional[float]:
        text = self._text(key)
        return float(text) if text is not None else None

    def boxes(self) -> List[Box]:
        """読んだ範囲（数字が見つからなかった範囲も含む）"""
        return [box for box, _ in self.done] + self._empty
