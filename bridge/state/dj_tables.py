"""V-Archive から取った DJ CLASS と、譜面ごとの DJ POWER（取得は varchive/fetcher.py）"""

from __future__ import annotations

import time
from typing import Any, Dict, Optional, Tuple

from ..djclass import dj_class_tier

# 譜面 1 つ分の (DJ POWER, その譜面の最大値)。分からない値は None
DjPower = Tuple[Optional[float], Optional[float]]


class DjClassTable:
    """ボタン数（"4B" など）ごとの DJ CLASS。必ず BridgeState のロックの中で使う"""

    FIELDS = ("dj_class", "power_sum", "power_conversion", "max_power", "no_data")

    def __init__(self) -> None:
        self.enabled = False  # ニックネームかトークンが設定されているか
        self.nickname: Optional[str] = None
        self.modes: Dict[str, Dict[str, Any]] = {}

    def set(self, mode: str, info: Dict[str, Any]) -> Tuple[Dict[str, Any], bool]:
        """取れた値を保存する。戻り値は (前の値, 値が変わったか)。

        すでに値を知っていたボタンで値が変わったら changed_ms と変わる前の値（prev_class・prev_power_conversion・prev_power_sum）をつけ、
        HTML が CLASS UP などの演出を出せるようにする。初めて取れたときは演出の対象にしない
        """
        prev = self.modes.get(mode) or {}
        new = {k: info.get(k) for k in self.FIELDS}
        new["tier"] = dj_class_tier(new["dj_class"])  # ランク（文字色とエンブレム）
        new["fetched_ms"] = int(time.time() * 1000)
        new["error"] = None
        changed = any(prev.get(k) != new[k] for k in self.FIELDS)
        if changed and prev.get("dj_class") and new.get("dj_class"):
            new.update(changed_ms=new["fetched_ms"], prev_class=prev.get("dj_class"),
                       prev_power_conversion=prev.get("power_conversion"), prev_power_sum=prev.get("power_sum"))
        else:  # 前に変わったときの値を引き継ぐ
            new.update({k: prev.get(k) for k in ("changed_ms", "prev_class", "prev_power_conversion", "prev_power_sum")})
        self.modes[mode] = new
        return prev, changed

    def set_error(self, mode: str, error: str) -> bool:
        """取得に失敗したことだけを記録する（前回の値は消さない。配信画面を空にしないため）。変わったら True"""
        cur = self.modes.get(mode) or {}
        if cur.get("error") == error:
            return False
        self.modes[mode] = dict(cur, error=error)
        return True

    def snapshot(self, mode: Optional[str]) -> Dict[str, Any]:
        """/state.json の dj_class。mode は今の（曲が無いときは最後に見た）譜面のボタン数"""
        return {"enabled": self.enabled, "nickname": self.nickname, "mode": mode,
                "modes": {m: dict(v) for m, v in self.modes.items()}}


class DjPowerTable:
    """譜面ごとの DJ POWER。必ず BridgeState のロックの中で使う"""

    def __init__(self) -> None:
        # ボタン数 → {(song_id, 難易度): (DJ POWER, その譜面の最大値)}
        self._powers: Dict[str, Dict[Tuple[Any, Any], DjPower]] = {}
        # レベルごとの DJ POWER の最大値。(SC か, レベル) → 最大値。V-Archive はプレイした譜面しか返さないので、
        # 取れた記録から集めておき、記録の無い譜面の最大値に使う（最大値は SC かどうかとレベルだけで決まる）
        self._limits: Dict[Tuple[bool, Any], float] = {}

    def get(self, song_id: Any, mode: Any, diff: Any, level: Any) -> DjPower:
        """譜面の (DJ POWER, 最大値)。未プレイ・未取得なら DJ POWER は None"""
        power, limit = self._powers.get(mode or "", {}).get((song_id, diff), (None, None))
        if limit is None:
            limit = self._limits.get((diff == "SC", level))
        return power, limit

    def merge(self, mode: str, powers: Dict[Tuple[Any, Any], DjPower], limits: Dict[Tuple[bool, Any], float]) -> None:
        """V-Archive から取れた分を反映する（渡された譜面だけを書き換える）"""
        self._powers.setdefault(mode, {}).update(powers)
        self._limits.update(limits)

    def raise_to(self, song_id: Any, mode: str, diff: Any, level: Any, power: float) -> bool:
        """リザルト画面から読んだ DJ POWER を反映する。読み間違いを表示しないよう、手元の値より低い値と、
        譜面の最大値を超える値は使わない。反映したら True"""
        old, limit = self.get(song_id, mode, diff, level)
        if (old is not None and power <= old) or (limit is not None and power > limit):
            return False
        self._powers.setdefault(mode, {})[(song_id, diff)] = (power, limit)
        return True
