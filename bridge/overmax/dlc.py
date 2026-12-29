"""収録DLC の表示名"""

from __future__ import annotations

import argparse
import json
from typing import Dict

from .endpoint import endpoint_candidates

# 収録DLC の表示名（V-Archive の DLC コード → 省略しない正式名）。
# Overmax の cache/dlcs.json はポータブル版だと見つからないことがあり、名前も一部が省略形（EMOTIONAL S. など）なので、
# ここにあるパックはこの名前を優先する。ここに無い新しいパックは dlcs.json の名前、それも無ければコードを表示する
DLC_FULL_NAMES = {
    "R": "RESPECT", "RV": "RESPECT/V", "CP": "CLEAR PASS",
    "P1": "PORTABLE 1", "P2": "PORTABLE 2", "P3": "PORTABLE 3",
    "TR": "TRILOGY", "CE": "CLAZZIQUAI EDITION", "BS": "BLACK SQUARE", "ES": "EMOTIONAL SENSE",
    "T1": "TECHNIKA 1", "T2": "TECHNIKA 2", "T3": "TECHNIKA 3", "TQ": "TECHNIKA TUNE & Q",
    "VE": "V EXTENSION", "VE2": "V EXTENSION 2", "VE3": "V EXTENSION 3",
    "VE4": "V EXTENSION 4", "VE5": "V EXTENSION 5",
    "VL": "V LIBERTY", "VL2": "V LIBERTY 2", "VL3": "V LIBERTY 3",
    "VL4": "V LIBERTY 4", "VL5": "V LIBERTY 5",
    "VS1": "V STAGE", "VS2": "V STAGE 2", "VS3": "V STAGE 3",
    "VS4": "V STAGE 4", "VS5": "V STAGE 5",
    "PLI1": "TRIBUTE Vol.1", "PLI2": "64514 Part.1", "PLI3": "TRIBUTE Vol.2", "PLI4": "64514 Part.2",
    "GC": "GROOVE COASTER", "GG": "GUILTY GEAR", "CY": "CYTUS", "DM": "DEEMO",
    "CHU": "CHUNITHM", "GF": "GIRLS' FRONTLINE", "ESTI": "ESTIMATE", "NXN": "NEXON",
    "MD": "MUSE DASH", "EZ2": "EZ2ON", "MAP": "MAPLESTORY", "FAL": "FALCOM", "TEK": "TEKKEN",
    "BA": "BLUE ARCHIVE", "ARC": "ARCAEA", "OGK": "O.N.G.E.K.I", "DNF": "DUNGEON & FIGHTER",
}


def load_dlc_names(args: argparse.Namespace) -> Dict[str, str]:
    """Overmax が保存している V-Archive の DLC 一覧（cache/dlcs.json）から、コード→収録パック名の対応を作る"""
    found = []
    for endpoint in endpoint_candidates(args.overmax_dir):
        path = endpoint.with_name("dlcs.json")
        try:
            found.append((path.stat().st_mtime, path))
        except OSError:
            continue
    for _, path in sorted(found, reverse=True):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        names = {}
        for d in data if isinstance(data, list) else []:
            if isinstance(d, dict) and d.get("dlcCode") and d.get("dlcName"):
                names[str(d["dlcCode"])] = str(d["dlcName"])
        if names:
            return names
    return {}
