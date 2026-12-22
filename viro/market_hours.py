"""Tehran stock market calendar and session state.

Trading days: Saturday to Wednesday. Session: 09:00 to 12:30 Tehran time.
Tehran has no daylight saving time (UTC+03:30 since 2022).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
from typing import Iterable, Optional

TEHRAN_TZ = timezone(timedelta(hours=3, minutes=30))
MARKET_OPEN = time(9, 0)
MARKET_CLOSE = time(12, 30)

# Python weekday(): Mon=0 ... Sat=5, Sun=6. Trading days are Sat, Sun, Mon, Tue, Wed.
TRADING_WEEKDAYS = frozenset({5, 6, 0, 1, 2})
WEEKDAY_NAMES_FA = {
    5: "شنبه",
    6: "یکشنبه",
    0: "دوشنبه",
    1: "سه‌شنبه",
    2: "چهارشنبه",
    3: "پنجشنبه",
    4: "جمعه",
}


@dataclass(frozen=True)
class MarketState:
    is_open: bool
    is_trading_day: bool
    label_fa: str
    note_fa: str
    now_tehran: datetime


def tehran_now(now: Optional[datetime] = None) -> datetime:
    """Return current time in Tehran. Naive datetimes are treated as Tehran time."""
    if now is None:
        return datetime.now(TEHRAN_TZ)
    if now.tzinfo is None:
        return now.replace(tzinfo=TEHRAN_TZ)
    return now.astimezone(TEHRAN_TZ)


def is_trading_day(day: date, holidays: Iterable[int] = ()) -> bool:
    if day.weekday() not in TRADING_WEEKDAYS:
        return False
    return int(day.strftime("%Y%m%d")) not in set(holidays)


def is_market_open(now: Optional[datetime] = None, holidays: Iterable[int] = ()) -> bool:
    return get_market_state(now, holidays).is_open


def get_market_state(now: Optional[datetime] = None, holidays: Iterable[int] = ()) -> MarketState:
    """Describe the current session state with Persian labels."""
    t = tehran_now(now)
    day = t.date()
    trading = is_trading_day(day, holidays)
    current = t.time()
    weekday = WEEKDAY_NAMES_FA[day.weekday()]

    if not trading:
        label = "بازار بسته است"
        note = f"امروز ({weekday}) روز معاملاتی نیست. آخرین سیگنال محاسبه‌شده نمایش داده می‌شود."
        return MarketState(False, False, label, note, t)
    if current < MARKET_OPEN:
        label = "بازار هنوز باز نشده است"
        note = "نشست معاملاتی امروز ساعت ۹:۰۰ به وقت تهران آغاز می‌شود. آخرین سیگنال روز قبل نمایش داده می‌شود."
        return MarketState(False, True, label, note, t)
    if current > MARKET_CLOSE:
        label = "بازار بسته است"
        note = "نشست معاملاتی امروز پایان یافته است. آخرین سیگنال امروز نمایش داده می‌شود."
        return MarketState(False, True, label, note, t)
    label = "بازار باز است"
    note = "به‌روزرسانی خودکار در ساعت بازار فعال است."
    return MarketState(True, True, label, note, t)
