"""リザルト画面の読み取り結果（ResultReader.read_result の戻り値）の検証。画面上の重複する値で突き合わせ、読み間違いを見つける"""

from __future__ import annotations

from typing import Any, Dict, List, Optional, Tuple

from ..judge import JUDGE_COLUMNS, JUDGE_WEIGHTS

BREAK = JUDGE_COLUMNS.index("break")
RATE_TOL = 0.011  # RATE は小数第 2 位までなので、1 つ分のずれまでは同じとみなす


class _Rejected(Exception):
    """読み取り結果を採用できない（理由をメッセージに入れる）"""


def reconcile(reading: Dict[str, Any], overmax_rate: Optional[float] = None
              ) -> Tuple[bool, str, Optional[Dict[str, Any]]]:
    """読み取り結果を突き合わせる。戻り値は (採用できるか, 状態の説明, 確定した値)。

    ・MAX 100% と BREAK は画面の 2 か所（左の判定欄とリングの周り）に出る。MAX 90%〜1% の合計は
      リングの周りの「MAX 1~90%」と一致する。どれか 1 つだけ読めなかったときは、この関係から補う。
      リングの周りの見出しが見つからなかった値は None で、突き合わせをしない。
    ・Rate は判定の加重平均、SCORE は Rate×10000 の切り捨てで、どちらも判定の数から計算できる
      （2 枚のスクリーンショットで確認）。食い違っても記録は残し、状態に warn を付ける
      （ゲーム側の仕様差で誤って捨てないため）。
    ・BEST COMBO は 1 か所にしか出ないので、判定の数から計算した下限だけを確かめる。読めないときと下限より
      小さいときは、ほかの値は採用し、BEST COMBO だけ None にして状態に no_best_combo を付ける。
    """
    try:
        counts, inferred = _judge_counts(reading)
        _check_ranges(reading, sum(counts))
    except _Rejected as e:
        return False, f"failed:{e}", None

    warnings = _warnings(reading, counts, overmax_rate)
    best_combo = _plausible_combo(reading["best_combo"], counts)
    status = "warn:" + "+".join(warnings) if warnings else "ok"
    if inferred:
        status += ";inferred=" + "+".join(inferred)
    if best_combo is None:
        status += ";no_best_combo"
    return True, status, {
        "rate": reading["rate"], "score": reading["score"], "best_combo": best_combo, "total_notes": sum(counts),
        "judge": dict(zip(JUDGE_COLUMNS, counts)),
        "dj_power": reading.get("dj_power"),
        "dj_class_point": reading.get("dj_class_point"),
        "speed": reading.get("speed"),
        "new_record_band": bool(reading.get("new_record_band")),
        "prev_best_rate": prev_best_rate(reading),  # 自己ベストを更新していないとき・読めないときは None
    }


def _judge_counts(reading: Dict[str, Any]) -> Tuple[List[int], List[str]]:
    """左の判定欄の 12 個の数を、リングの周りの数と突き合わせる。1 つだけ読めなかったものは補う。
    戻り値は (判定の数, 補った判定の名前)"""
    judge: List[Optional[int]] = list(reading["judge"])
    inferred: List[str] = []

    # MAX 100% / BREAK は 2 か所に同じ数が出る
    for idx, ring_key in ((0, "ring_max100"), (BREAK, "ring_break")):
        ring = reading.get(ring_key)
        if ring is None:
            continue
        if judge[idx] is None:
            judge[idx] = ring
            inferred.append(JUDGE_COLUMNS[idx])
        elif judge[idx] != ring:
            raise _Rejected(f"{JUDGE_COLUMNS[idx]}_mismatch({judge[idx]}!={ring})")

    # MAX 90%〜1% の合計は「MAX 1~90%」と一致する
    ring = reading.get("ring_max1_90")
    if ring is not None:
        unknown = [i for i in range(1, BREAK) if judge[i] is None]
        known_sum = sum(v for v in judge[1:BREAK] if v is not None)
        if len(unknown) == 1:
            if ring < known_sum:
                raise _Rejected("max_1_90_sum_mismatch")
            judge[unknown[0]] = ring - known_sum
            inferred.append(JUDGE_COLUMNS[unknown[0]])
        elif not unknown and known_sum != ring:
            raise _Rejected(f"max_1_90_sum_mismatch({known_sum}!={ring})")

    missing = [name for name, v in zip(JUDGE_COLUMNS, judge) if v is None]
    if missing:
        raise _Rejected("unreadable:" + "+".join(missing))
    return [v for v in judge if v is not None], inferred


def _check_ranges(reading: Dict[str, Any], total: int) -> None:
    for name in ("rate", "score"):
        if reading.get(name) is None:
            raise _Rejected(f"unreadable:{name}")
    if total <= 0:
        raise _Rejected("no_notes")
    if not 0 <= reading["rate"] <= 100:
        raise _Rejected("rate_out_of_range")
    if not 0 <= reading["score"] <= 1_000_000:
        raise _Rejected("score_out_of_range")


def _plausible_combo(best_combo: Optional[int], counts: List[int]) -> Optional[int]:
    """BEST COMBO が判定の数とつじつまが合えばそのまま、読めていないか小さすぎれば None。

    コンボは BREAK でしか途切れないので、BREAK 以外の判定を BREAK で (BREAK + 1) 個に区切った平均より短くならない
    （記録 106 件で、0 と読み間違えた 1 件を除き例外なし）。
    BEST COMBO は判定の合計を超えることがある（実測: 判定 1226 件で 1386）ので、上限では検証しない
    """
    breaks = counts[BREAK]
    if best_combo is None or best_combo * (breaks + 1) < sum(counts) - breaks:
        return None
    return best_combo


def _warnings(reading: Dict[str, Any], counts: List[int], overmax_rate: Optional[float]) -> List[str]:
    """判定の数から計算した RATE・SCORE や、Overmax の RATE との食い違い"""
    rate, total = reading["rate"], sum(counts)
    weighted = sum(JUDGE_WEIGHTS[name] * n for name, n in zip(JUDGE_COLUMNS, counts))
    warnings: List[str] = []
    if abs(weighted / total - rate) > RATE_TOL:
        warnings.append("rate_formula")
    if abs(weighted * 10000 // total - reading["score"]) > 1:
        warnings.append("score_formula")
    if overmax_rate is not None and abs(overmax_rate - rate) > RATE_TOL:
        warnings.append("overmax_rate_differs")
    return warnings


def prev_best_rate(reading: Dict[str, Any]) -> Optional[float]:
    """リザルト画面の差（▲）から計算した、プレイ前の自己ベストの RATE。
    SCORE の差から求めた値と RATE の差が合わなければ、読み間違いとみなして None"""
    rate, score = reading.get("rate"), reading.get("score")
    rate_gain, score_gain = reading.get("rate_gain"), reading.get("score_gain")
    if rate is None or score is None or rate_gain is None or score_gain is None or score_gain > score:
        return None
    prev = (score - score_gain) // 100 / 100  # RATE は SCORE / 10000 の小数第 2 位までの切り捨て
    return prev if abs(rate - rate_gain - prev) <= RATE_TOL else None


def stable_key(record: Dict[str, Any]) -> Tuple[Any, ...]:
    """カウントアップ演出の途中でないか確かめるための比較キー"""
    return (record["rate"], record["score"], record["best_combo"], tuple(record["judge"].values()),
            record["dj_power"], record["dj_class_point"], record["prev_best_rate"])
