"""Tests for the Tehran market calendar."""

from __future__ import annotations

from datetime import date, datetime, timezone

from viro.market_hours import (
    TEHRAN_TZ,
    get_market_state,
    is_market_open,
    is_trading_day,
    tehran_now,
)


def test_weekdays():
    # 2026-12-19 is Saturday, 2026-12-23 Wednesday, 2026-12-24 Thursday, 2026-12-25 Friday.
    assert date(2026, 12, 19).weekday() == 5
    assert is_trading_day(date(2026, 12, 19)) is True  # Saturday
    assert is_trading_day(date(2026, 12, 20)) is True  # Sunday
    assert is_trading_day(date(2026, 12, 21)) is True  # Monday
    assert is_trading_day(date(2026, 12, 22)) is True  # Tuesday
    assert is_trading_day(date(2026, 12, 23)) is True  # Wednesday
    assert is_trading_day(date(2026, 12, 24)) is False  # Thursday
    assert is_trading_day(date(2026, 12, 25)) is False  # Friday


def test_holiday_is_closed():
    saturday = date(2026, 12, 19)
    holidays = [20261219]
    assert is_trading_day(saturday, holidays) is False
    state = get_market_state(datetime(2026, 12, 19, 10, 0), holidays)
    assert state.is_open is False
    assert "تعطیل" in state.note_fa or "روز معاملاتی نیست" in state.note_fa


def test_session_hours():
    sat = date(2026, 12, 19)
    before = datetime(sat.year, sat.month, sat.day, 8, 59)
    at_open = datetime(sat.year, sat.month, sat.day, 9, 0)
    midday = datetime(sat.year, sat.month, sat.day, 11, 15)
    at_close = datetime(sat.year, sat.month, sat.day, 12, 30)
    after = datetime(sat.year, sat.month, sat.day, 12, 31)

    assert is_market_open(before) is False
    assert "هنوز باز نشده" in get_market_state(before).label_fa
    assert is_market_open(at_open) is True
    assert is_market_open(midday) is True
    assert get_market_state(midday).label_fa == "بازار باز است"
    assert is_market_open(at_close) is True
    assert is_market_open(after) is False
    assert get_market_state(after).label_fa == "بازار بسته است"


def test_friday_is_closed_all_day():
    friday = datetime(2026, 12, 25, 10, 0)
    state = get_market_state(friday)
    assert state.is_open is False
    assert state.is_trading_day is False


def test_utc_input_is_converted_to_tehran():
    # 06:00 UTC == 09:30 Tehran (UTC+3:30) on Saturday 2026-12-19
    utc = datetime(2026, 12, 19, 6, 0, tzinfo=timezone.utc)
    assert is_market_open(utc) is True
    # 09:00 UTC == 12:30 Tehran -> still open; 09:01 UTC == 12:31 -> closed
    assert is_market_open(datetime(2026, 12, 19, 9, 0, tzinfo=timezone.utc)) is True
    assert is_market_open(datetime(2026, 12, 19, 9, 1, tzinfo=timezone.utc)) is False
    # 05:29 UTC == 08:59 Tehran -> not open yet
    assert is_market_open(datetime(2026, 12, 19, 5, 29, tzinfo=timezone.utc)) is False


def test_tehran_now_timezone():
    now = tehran_now(datetime(2026, 12, 19, 6, 0, tzinfo=timezone.utc))
    assert now.tzinfo == TEHRAN_TZ
    assert (now.hour, now.minute) == (9, 30)
