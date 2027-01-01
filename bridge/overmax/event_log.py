"""Overmax から届いたイベントの記録（bridge_events.log。表示がおかしいときの原因調査用）"""

from __future__ import annotations

import json
import os
import time
from pathlib import Path
from typing import Any, Dict

from ..state import BridgeState


class EventLog:
    """イベントを 1 行ずつ JSON で追記する。max_bytes を超えたら .1 に移して新しく始める"""

    def __init__(self, path: Path, max_bytes: int = 1_000_000) -> None:
        self.path = path
        self.max_bytes = max_bytes

    def write(self, env: Dict[str, Any], state: BridgeState) -> None:
        line = json.dumps({
            "time": time.strftime("%Y-%m-%d %H:%M:%S"),
            "type": env.get("type"),
            "payload": env.get("payload"),
            "bridge_scene": state.snapshot()["display_scene"],
        }, ensure_ascii=False)
        try:
            if self.path.exists() and self.path.stat().st_size > self.max_bytes:
                os.replace(self.path, self.path.with_name(self.path.name + ".1"))
            with self.path.open("a", encoding="utf-8") as f:
                f.write(line + "\n")
        except OSError:
            pass
