"""JSON file that keeps the last saved signals (default: 10, newest first).

The file lives in the Viro data directory next to ``viro.db``
(``data/signals_history.json`` in the project folder next to the app source,
or the ``VIRO_DATA_DIR`` folder / ``--data-dir`` folder when set), so it survives
closing and reopening the app and works on both operating systems.

Older signals are dropped when the list grows past ``max_items``.
"""

from __future__ import annotations

import json
import os
import threading
from pathlib import Path
from typing import Iterable, Optional

MAX_SAVED_SIGNALS = 10
HISTORY_FILENAME = "signals_history.json"


def _key(record: dict) -> tuple[str, str]:
    return (str(record.get("day", "")), str(record.get("slot", "")))


def _clean(items: Iterable[object]) -> list[dict]:
    out: list[dict] = []
    for item in items or []:
        if not isinstance(item, dict):
            continue
        if not item.get("day") or not item.get("slot"):
            continue
        out.append(dict(item))
    out.sort(key=_key, reverse=True)
    return out


class SignalHistory:
    """Read/write the last signals in one small JSON file (thread-safe)."""

    def __init__(self, path: Path | str, max_items: int = MAX_SAVED_SIGNALS) -> None:
        self.path = Path(path)
        self.max_items = max(1, int(max_items))
        self._lock = threading.RLock()

    def load(self) -> list[dict]:
        """Saved signals, newest first. Missing or broken file -> empty list."""
        with self._lock:
            try:
                raw = json.loads(self.path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                return []
            items = raw.get("signals") if isinstance(raw, dict) else raw
            if not isinstance(items, list):
                return []
            return _clean(items)[: self.max_items]

    def save(self, records: Iterable[dict]) -> list[dict]:
        """Replace the file content (sorted newest first, trimmed to max_items)."""
        with self._lock:
            clean = _clean(records)[: self.max_items]
            self.path.parent.mkdir(parents=True, exist_ok=True)
            payload = {"version": 1, "max_items": self.max_items, "signals": clean}
            tmp = self.path.with_name(self.path.name + ".tmp")
            tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
            os.replace(tmp, self.path)
            return clean

    def add(self, record: dict) -> bool:
        """Add one signal once (keyed by day + slot). Returns False for a duplicate."""
        with self._lock:
            items = self.load()
            if any(_key(existing) == _key(record) for existing in items):
                return False
            items.append(dict(record))
            self.save(items)
            return True

    def list(self, limit: Optional[int] = None) -> list[dict]:
        items = self.load()
        if limit is not None and int(limit) > 0:
            return items[: int(limit)]
        return items

    def count(self) -> int:
        return len(self.load())
