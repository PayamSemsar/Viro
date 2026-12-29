"""Tests for the Jalali (Persian) calendar conversion and Persian date labels."""

from __future__ import annotations

from datetime import date, timedelta

from viro.jalali import (
    JALALI_MONTHS,
    format_jalali_date,
    format_jalali_datetime,
    format_jalali_day_and_time,
    gregorian_to_jalali,
    jalali_to_gregorian,
)

ASCII_DIGITS = set("0123456789")


def test_known_nowruz_and_date_pairs():
    # Nowruz (1 Farvardin) dates
    assert gregorian_to_jalali(2024, 3, 20) == (1403, 1, 1)
    assert gregorian_to_jalali(2025, 3, 20) == (1403, 12, 30)  # 1403 is a leap year
    assert gregorian_to_jalali(2025, 3, 21) == (1404, 1, 1)
    assert gregorian_to_jalali(2026, 3, 21) == (1405, 1, 1)
    # The date Payam's request uses as an example
    assert gregorian_to_jalali(2026, 12, 27) == (1405, 10, 6)
    assert gregorian_to_jalali(2020, 1, 1) == (1398, 10, 11)
    assert jalali_to_gregorian(1405, 10, 6) == (2026, 12, 27)
    assert jalali_to_gregorian(1403, 1, 1) == (2024, 3, 20)


def test_roundtrip_every_day_for_nineteen_years():
    day = date(2013, 1, 1)
    end = date(2031, 12, 31)
    while day <= end:
        jy, jm, jd = gregorian_to_jalali(day.year, day.month, day.day)
        assert 1 <= jm <= 12
        assert 1 <= jd <= 31
        assert jalali_to_gregorian(jy, jm, jd) == (day.year, day.month, day.day)
        day += timedelta(days=1)


def test_format_jalali_date_uses_persian_digits_and_month_names():
    assert len(JALALI_MONTHS) == 12
    text = format_jalali_date("2026-12-27")
    assert text == "۶ دی ۱۴۰۵"
    assert not (set(text) & ASCII_DIGITS)
    assert format_jalali_date("2026-12-27", with_year=False) == "۶ دی"
    assert format_jalali_date("2026-03-21") == "۱ فروردین ۱۴۰۵"
    # Years never get a thousands separator
    assert "," not in text and "٬" not in text


def test_format_jalali_datetime_converts_to_tehran_and_has_persian_time():
    assert format_jalali_datetime("2026-12-27T12:42:12+03:30") == "۶ دی ۱۴۰۵، ۱۲:۴۲"
    # 09:12 UTC == 12:42 Tehran
    assert format_jalali_datetime("2026-12-27T09:12:00+00:00") == "۶ دی ۱۴۰۵، ۱۲:۴۲"
    assert format_jalali_datetime("2026-12-27T09:05:00+03:30") == "۶ دی ۱۴۰۵، ۰۹:۰۵"
    assert format_jalali_day_and_time("2026-12-27T09:05:00+03:30") == "۶ دی، ۰۹:۰۵"
    # A date-only string still gives a readable date
    assert format_jalali_datetime("2026-12-27").startswith("۶ دی ۱۴۰۵")
    for text in (
        format_jalali_datetime("2026-12-27T12:42:12+03:30"),
        format_jalali_day_and_time("2026-12-27T12:42:12+03:30"),
    ):
        assert not (set(text) & ASCII_DIGITS)


def test_empty_or_invalid_dates_return_empty_text():
    for bad in ("", None, "not-a-date", "2026-13-45"):
        assert format_jalali_date(bad) == ""
        assert format_jalali_datetime(bad) == ""
        assert format_jalali_day_and_time(bad) == ""
