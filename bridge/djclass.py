"""DJ CLASS のボタン数とランクの一覧"""

from __future__ import annotations

import re
from typing import Any, Optional

DJCLASS_MODES = ("4B", "5B", "6B", "8B")
# DJ CLASS のランク（上から順）。キーは HTML の data-tier（colors.css の文字色）と、
# エンブレム画像 djclass_emblems/{キー}.png の名前に使う
DJCLASS_TIERS = (
    ("lord", "THE LORD OF DJMAX"), ("beat-maestro", "BEAT MAESTRO"), ("showstopper", "SHOWSTOPPER"),
    ("headliner", "HEADLINER"), ("trend-setter", "TREND SETTER"), ("professional", "PROFESSIONAL"),
    ("high-class", "HIGH CLASS"), ("pro-dj", "PRO DJ"), ("middleman", "MIDDLEMAN"), ("street-dj", "STREET DJ"),
    ("rookie", "ROOKIE"), ("amateur", "AMATEUR"), ("trainee", "TRAINEE"), ("beginner", "BEGINNER"),
)


def dj_class_tier(name: Any) -> Optional[str]:
    """V-Archive の DJ CLASS（"HIGH CLASS II" など）からランクのキー（"high-class"）を決める。
    段階の数字（II・3 など）や空白・大文字小文字の違いは無視し、ランク名で始まるかで判断する"""
    if not isinstance(name, str):
        return None
    norm = re.sub(r"[^A-Z]", "", name.upper())
    if norm.startswith("THELORD"):
        return "lord"
    for key, label in sorted(DJCLASS_TIERS, key=lambda t: -len(t[1])):  # 長い名前から（PRO DJ と PROFESSIONAL など）
        if norm.startswith(re.sub(r"[^A-Z]", "", label)):
            return key
    return None
