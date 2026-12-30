"""
リザルト画面の OCR（プレイ記録 CSV 用）

capture_game で撮ったリザルト画面から、Overmax が教えてくれないスコア・各判定の数・
BEST COMBO・DJ POWER などを読み取り、画面上の重複する値で検証します。任意機能です。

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

from .layout import (GAIN, GAIN_ARROW_TOL, JUDGE_LABELS, NEW_RECORD_BAND, NEW_RECORD_RATIO, REF_H, REF_W,
                     RING_AREA, RING_BREAK_PAD, RING_DIGIT_PAD, RING_DIGIT_SAT, RING_LABELS, RING_NUMBER_PAD,
                     RING_NUMBER_TOP, ROI, judge_box, regions_unchanged)

# JUDGE_LABELS と同じ順の、RATE の重み
JUDGE_WEIGHTS = [100, 90, 80, 70, 60, 50, 40, 30, 20, 10, 1, 0]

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

Box = Tuple[int, int, int, int]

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
        """リングの周りの見出しを文字検出で探し、{キー: 見出しの枠（1920x1080 基準）} を返す。
        文字検出（use_det）はエンジンの中に状態を持つので、同時に 2 つ以上動かさないこと"""
        import numpy as np
        x0, y0 = RING_AREA[0], RING_AREA[1]
        res, _ = self._get_engine()(np.array(im.crop(RING_AREA)), use_det=True, use_cls=False, use_rec=True)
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
    def _number_above(im, label: Tuple[int, int, int, int], key: str) -> Tuple[int, int, int, int]:
        """見出し（key は RING_LABELS のキー）のすぐ上にある数字の範囲。色のついた列（数字）があればそこに絞る"""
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

    @staticmethod
    def _gain_digits(im, area: Tuple[int, int, int, int], arrow_width: int) -> Optional[Tuple[int, int, int, int]]:
        """プレイ前の自己ベストとの差（▲29.73% など）の数字の範囲。▲ を数字と読み間違えないよう、▲ の右側に絞る。
        ▲ が見つからなければ None"""
        import numpy as np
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

    @staticmethod
    def _band_is_new_record(im) -> bool:
        import numpy as np
        a = np.asarray(im.crop(NEW_RECORD_BAND), dtype=np.int16)
        r, g, b = a[..., 0], a[..., 1], a[..., 2]
        orange = (r > 200) & (g > 80) & (g < 210) & (b < 90)
        return float(orange.mean()) >= NEW_RECORD_RATIO

    def read_result(self, im, prev: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        """リザルト画面の画像から数値を読む。読めなかった項目は None。
        prev に前回の戻り値を渡すと、そのとき読んだ画面から画素が変わっていない範囲は、読み直さずに前回の値を使う"""
        from PIL import Image
        im.load()  # 複数のスレッドから切り出すので、先に読み込んでおく
        shot = im  # 前回の画面と比べるための、大きさを変える前の画面
        if im.size != (REF_W, REF_H):
            if abs(im.width / im.height - REF_W / REF_H) > 0.02:
                raise ValueError(f"画面の縦横比が 16:9 ではありません（{im.width}x{im.height}）")
            im = im.resize((REF_W, REF_H), Image.LANCZOS)  # pyright: ignore[reportAttributeAccessIssue]

        def to_int(s: Optional[str]) -> Optional[int]:
            return int(s) if s is not None else None

        def to_float(s: Optional[str]) -> Optional[float]:
            return float(s) if s is not None else None

        # 読んだ範囲（1920x1080 基準）と種類 → (文字, その文字を読んだ画面)。使い回した値は、元の画面をそのまま引き継ぐ
        # （直前の画面と比べ続けると、少しずつ変わったときに気づけない）
        old: Dict[Tuple[Box, str], Tuple[Optional[str], Any]] = prev["fields"] if prev else {}
        fields: Dict[Tuple[Box, str], Tuple[Optional[str], Any]] = {}
        tasks: Dict[Tuple[Box, str], "Future[Optional[str]]"] = {}
        empty: List[Box] = []  # 数字が見つからず、読まなかった範囲

        def start(box: Box, kind: str) -> Tuple[Box, str]:
            """読み取りを始める（終わるのは待たない）。戻り値を text に渡すと、読めた文字になる"""
            key = (box, kind)
            if key in old and regions_unchanged(old[key][1], shot, [box]):
                fields[key] = old[key]
            else:
                tasks[key] = self._pool.submit(self._read_field, im, box, kind)
            return key

        def text(key: Optional[Tuple[Box, str]]) -> Optional[str]:
            if key is None:
                return None
            if key not in fields:
                fields[key] = (tasks[key].result(), shot)
            return fields[key][0]

        # 見出しの検出が一番長くかかるので、先に始める。見出しは動かないので、全部見つかっていて変わっていなければ探し直さない
        label_task: Optional["Future[Dict[str, Box]]"] = None
        labels: Dict[str, Box] = prev["labels"][0] if prev else {}
        labels_shot = prev["labels"][1] if prev else None
        if len(labels) < len(RING_LABELS) or not regions_unchanged(labels_shot, shot, list(labels.values())):
            label_task = self._pool.submit(self._find_ring_labels, im)

        # プレイ前の自己ベストとの差は、更新したときだけ読む
        new_record = self._band_is_new_record(im)

        def start_gain(key: str, kind: str) -> Optional[Tuple[Box, str]]:
            if not new_record:
                return None
            box = self._gain_digits(im, *GAIN[key])
            if box is None:
                empty.append(GAIN[key][0])  # ▲ があとから出たら読み直す
                return None
            return start(box, kind)

        judge = [start(judge_box(i), "count") for i in range(len(JUDGE_LABELS))]
        rate, score = start(ROI["rate"], "rate"), start(ROI["score"], "score")
        dj_power, dj_class_point = start(ROI["dj_power"], "dj_power"), start(ROI["dj_class_point"], "dj_class_point")
        speed = start(ROI["speed"], "speed")
        rate_gain, score_gain = start_gain("rate_gain", "rate"), start_gain("score_gain", "score")

        if label_task is not None:
            labels, labels_shot = label_task.result(), shot
        # 見出しが見つからない値は None（決まった位置を読むと、別の見出しの数字を拾ってしまうことがある）
        ring = {key: start(self._number_above(im, label, key), "count") for key, label in labels.items()}
        best_combo = to_int(text(ring.get("best_combo")))
        if best_combo is None:
            best_combo = to_int(text(start(ROI["best_combo"], "count")))
        reading = {
            "judge": [to_int(text(key)) for key in judge],
            "ring_max100": to_int(text(ring.get("ring_max100"))),
            "ring_max1_90": to_int(text(ring.get("ring_max1_90"))),
            "ring_break": to_int(text(ring.get("ring_break"))),
            "best_combo": best_combo,
            "rate": to_float(text(rate)),
            "score": to_int(text(score)),
            "dj_power": to_float(text(dj_power)),
            "dj_class_point": to_float(text(dj_class_point)),
            "speed": to_float(text(speed)),
            "new_record_band": new_record,
            "rate_gain": to_float(text(rate_gain)),
            "score_gain": to_int(text(score_gain)),
        }
        # 次に撮った画面で、数字が変わっていないか（読み直す必要があるか）を regions_unchanged で確かめるための範囲。
        # value_boxes は、突き合わせにだけ使うリングの周りの 3 つを除いた、記録する値の範囲
        checks = {ring[key][0] for key in ("ring_max100", "ring_max1_90", "ring_break") if key in ring}
        read_boxes = [box for box, _ in fields] + empty
        return dict(reading, read_boxes=read_boxes, value_boxes=[box for box in read_boxes if box not in checks],
                    fields=fields, labels=(labels, labels_shot))


# ─────────────────────────────────────────────────────────────────────────────
# 検証
# ─────────────────────────────────────────────────────────────────────────────

def prev_best_rate(reading: Dict[str, Any]) -> Optional[float]:
    """リザルト画面の差（▲）から計算した、プレイ前の自己ベストの RATE。
    SCORE の差から求めた値と RATE の差が合わなければ、読み間違いとみなして None"""
    rate, score = reading.get("rate"), reading.get("score")
    rate_gain, score_gain = reading.get("rate_gain"), reading.get("score_gain")
    if rate is None or score is None or rate_gain is None or score_gain is None or score_gain > score:
        return None
    prev = (score - score_gain) // 100 / 100  # RATE は SCORE / 10000 の小数第 2 位までの切り捨て
    return prev if abs(rate - rate_gain - prev) <= 0.011 else None


def reconcile(reading: Dict[str, Any], overmax_rate: Optional[float] = None
              ) -> Tuple[bool, str, Optional[Dict[str, Any]]]:
    """読み取り結果を画面上の重複する値で突き合わせる。戻り値は (採用できるか, 状態の説明, 確定した値)。

    ・MAX 100% と BREAK は画面の 2 か所（左の判定欄とリングの周り）に出る。MAX 90%〜1% の合計は
      リングの周りの「MAX 1~90%」と一致する。どれか 1 つだけ読めなかったときは、この関係から補う。
      リングの周りの見出しが見つからなかった値は None で、突き合わせをしない。
    ・Rate は判定の加重平均、SCORE は Rate×10000 の切り捨てで、どちらも判定の数から計算できる
      （2 枚のスクリーンショットで確認）。食い違っても記録は残し、状態に warn を付ける
      （ゲーム側の仕様差で誤って捨てないため）。
    ・BEST COMBO は 1 か所にしか出ないので、判定の数から計算した下限だけを確かめる。読めないときと下限より
      小さいときは、ほかの値は採用し、BEST COMBO だけ None にして状態に no_best_combo を付ける。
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
    for name in ("rate", "score"):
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
    # コンボは BREAK でしか途切れないので、BREAK 以外の判定を BREAK で (BREAK + 1) 個に区切った平均より短くならない
    # （記録 106 件で、0 と読み間違えた 1 件を除き例外なし）。
    # BEST COMBO は判定の合計を超えることがある（実測: 判定 1226 件で 1386）ので、上限では検証しない
    if best_combo is not None and best_combo * (counts[11] + 1) < total - counts[11]:
        best_combo = None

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
    if best_combo is None:
        status += ";no_best_combo"
    record = {
        "rate": rate, "score": score, "best_combo": best_combo, "total_notes": total,
        "judge": dict(zip(JUDGE_LABELS, counts)),
        "dj_power": reading.get("dj_power"),
        "dj_class_point": reading.get("dj_class_point"),
        "speed": reading.get("speed"),
        "new_record_band": bool(reading.get("new_record_band")),
        "prev_best_rate": prev_best_rate(reading),  # 自己ベストを更新していないとき・読めないときは None
    }
    return True, status, record


def stable_key(record: Dict[str, Any]) -> Tuple[Any, ...]:
    """カウントアップ演出の途中でないか確かめるための比較キー"""
    return (record["rate"], record["score"], record["best_combo"], tuple(record["judge"].values()),
            record["dj_power"], record["dj_class_point"], record["prev_best_rate"])
