"""Fixed three-per-day signal schedule (Tehran time).

Viro records exactly three signals per day, in three fixed Tehran time slots:

    09:00, 14:00, 19:00

Rules
-----
* A slot is "open" from its time until the next slot (the 19:00 slot lasts
  until midnight Tehran time). Before 09:00 no slot is open.
* While a slot is open, the app creates its signal once, from real TGJU data
  fetched at that moment, and stores it under (day, slot). The storage key
  makes a second signal for the same slot impossible.
* If the app starts (or wakes up) while a slot is open and that slot has no
  signal yet, the slot is filled right away ("catch-up") and marked as delayed
  when it is more than 5 minutes late. The slot is never filled after its
  window ends, so a missed slot stays missed and the app never invents a
  signal for a past time. The UI then shows the next slot time.
* So one day has at most three signals: 09:00, 14:00 and 19:00.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Optional

from .forecast import Forecast
from .market_hours import TEHRAN_TZ, tehran_now
from .models import SignalResult
from .simple_view import SIMPLE_ACTION_FA
from .textfmt import fa_digits

SLOT_TIMES: tuple[str, ...] = ("09:00", "14:00", "19:00")
CATCH_UP_MINUTES = 5


@dataclass(frozen=True)
class Slot:
    """One fixed signal time slot."""

    day: str  # Tehran date, ISO: "2026-12-27"
    slot: str  # "09:00" | "14:00" | "19:00"
    due_at: datetime  # Tehran timezone-aware datetime
    window_end: datetime  # exclusive end of the slot window

    @property
    def label_fa(self) -> str:
        return fa_digits(self.slot)


def _at(day: date, hhmm: str) -> datetime:
    hour, minute = (int(part) for part in hhmm.split(":"))
    return datetime(day.year, day.month, day.day, hour, minute, tzinfo=TEHRAN_TZ)


def _midnight_after(day: date) -> datetime:
    return datetime(day.year, day.month, day.day, tzinfo=TEHRAN_TZ) + timedelta(days=1)


def current_slot(now: Optional[datetime] = None) -> Optional[Slot]:
    """Return the open slot at ``now`` (Tehran time), or None before 09:00."""
    t = tehran_now(now)
    today = t.date()
    for idx, slot in enumerate(SLOT_TIMES):
        due = _at(today, slot)
        end = _at(today, SLOT_TIMES[idx + 1]) if idx + 1 < len(SLOT_TIMES) else _midnight_after(today)
        if due <= t < end:
            return Slot(day=today.isoformat(), slot=slot, due_at=due, window_end=end)
    return None


def next_slot(now: Optional[datetime] = None) -> Slot:
    """Return the next slot that has not started yet (today or tomorrow 09:00)."""
    t = tehran_now(now)
    today = t.date()
    for idx, slot in enumerate(SLOT_TIMES):
        due = _at(today, slot)
        if t < due:
            end = _at(today, SLOT_TIMES[idx + 1]) if idx + 1 < len(SLOT_TIMES) else _midnight_after(today)
            return Slot(day=today.isoformat(), slot=slot, due_at=due, window_end=end)
    tomorrow = today + timedelta(days=1)
    return Slot(
        day=tomorrow.isoformat(),
        slot=SLOT_TIMES[0],
        due_at=_at(tomorrow, SLOT_TIMES[0]),
        window_end=_at(tomorrow, SLOT_TIMES[1]),
    )


def build_signal_record(
    result: SignalResult,
    forecast: Forecast,
    reasons: list[str],
    slot: Slot,
    computed_at: datetime,
    stale: bool = False,
    note_fa: str = "",
) -> dict:
    """Build the JSON payload stored for one scheduled signal."""
    computed = tehran_now(computed_at)
    lag_sec = (computed - slot.due_at).total_seconds()
    return {
        "version": 1,
        "day": slot.day,
        "slot": slot.slot,
        "slot_label_fa": slot.label_fa,
        "due_at": slot.due_at.isoformat(timespec="minutes"),
        "computed_at": computed.isoformat(timespec="seconds"),
        "catch_up": lag_sec > CATCH_UP_MINUTES * 60,
        "action": result.action,
        "action_fa": SIMPLE_ACTION_FA.get(result.action, result.action),
        "price": result.price,
        "data_date": result.data_date,
        "score": round(result.score, 4),
        "confidence": result.confidence,
        "reasons_fa": [str(r) for r in reasons],
        "forecast": forecast.to_dict(),
        "stale": bool(stale),
        "note_fa": note_fa,
    }
