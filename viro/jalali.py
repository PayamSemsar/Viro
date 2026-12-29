"""Jalali (Solar Hijri / Persian) calendar helpers and Persian date formatting.

Pure Python, no third-party library. The conversion is the standard jalaali
arithmetic algorithm (used by jalaali-js) and is checked by round-trip tests.

All dates shown in the interface (chart axis, tooltips, price card, signal
card, history) are formatted here with Persian digits, for example:

    2026-12-27          -> «۶ دی ۱۴۰۵»
    2026-12-27T12:42    -> «۶ دی ۱۴۰۵، ۱۲:۴۲»  (time converted to Tehran)
"""

from __future__ import annotations

from datetime import date, datetime
from typing import Optional

from .market_hours import TEHRAN_TZ
from .textfmt import fa_digits

JALALI_MONTHS: tuple[str, ...] = (
    "فروردین",
    "اردیبهشت",
    "خرداد",
    "تیر",
    "مرداد",
    "شهریور",
    "مهر",
    "آبان",
    "آذر",
    "دی",
    "بهمن",
    "اسفند",
)


def gregorian_to_jalali(gy: int, gm: int, gd: int) -> tuple[int, int, int]:
    """Convert a Gregorian date to Jalali (jy, jm, jd)."""
    g_days_in_month = (0, 31, 59, 90, 120, 151, 181, 212, 243, 273, 304, 334)
    gy2 = gy + 1 if gm > 2 else gy
    days = (
        355666
        + 365 * gy
        + (gy2 + 3) // 4
        - (gy2 + 99) // 100
        + (gy2 + 399) // 400
        + gd
        + g_days_in_month[gm - 1]
    )
    jy = -1595 + 33 * (days // 12053)
    days %= 12053
    jy += 4 * (days // 1461)
    days %= 1461
    if days > 365:
        jy += (days - 1) // 365
        days = (days - 1) % 365
    if days < 186:
        jm = 1 + days // 31
        jd = 1 + days % 31
    else:
        jm = 7 + (days - 186) // 30
        jd = 1 + (days - 186) % 30
    return jy, jm, jd


def jalali_to_gregorian(jy: int, jm: int, jd: int) -> tuple[int, int, int]:
    """Convert a Jalali date to Gregorian (gy, gm, gd)."""
    jy += 1595
    days = (
        -355668
        + 365 * jy
        + (jy // 33) * 8
        + ((jy % 33) + 3) // 4
        + jd
        + ((jm - 1) * 31 if jm < 7 else (jm - 7) * 30 + 186)
    )
    gy = 400 * (days // 146097)
    days %= 146097
    if days > 36524:
        days -= 1
        gy += 100 * (days // 36524)
        days %= 36524
        if days >= 365:
            days += 1
    gy += 4 * (days // 1461)
    days %= 1461
    if days > 365:
        gy += (days - 1) // 365
        days = (days - 1) % 365
    gd = days + 1
    leap = (gy % 4 == 0 and gy % 100 != 0) or (gy % 400 == 0)
    month_days = (0, 31, 29 if leap else 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31)
    gm = 0
    while gm < 13 and gd > month_days[gm]:
        gd -= month_days[gm]
        gm += 1
    return gy, gm, gd


def _parse_date_only(value: object) -> Optional[date]:
    """Parse the date part of an ISO date/datetime string (Gregorian)."""
    if not value:
        return None
    text = str(value).strip()
    if not text:
        return None
    try:
        return date.fromisoformat(text[:10])
    except ValueError:
        return None


def _parse_datetime_tehran(value: object) -> Optional[datetime]:
    """Parse an ISO datetime (or date) and convert it to Tehran time."""
    if not value:
        return None
    text = str(value).strip()
    if not text:
        return None
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        day = _parse_date_only(text)
        if day is None:
            return None
        return datetime(day.year, day.month, day.day, tzinfo=TEHRAN_TZ)
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=TEHRAN_TZ)
    return parsed.astimezone(TEHRAN_TZ)


def format_jalali_date(value: object, with_year: bool = True) -> str:
    """Format an ISO date like «۶ دی ۱۴۰۵» (or «۶ دی» without year)."""
    day = _parse_date_only(value)
    if day is None:
        return ""
    jy, jm, jd = gregorian_to_jalali(day.year, day.month, day.day)
    text = f"{fa_digits(jd)} {JALALI_MONTHS[jm - 1]}"
    if with_year:
        text += f" {fa_digits(jy)}"
    return text


def format_jalali_datetime(value: object, with_year: bool = True) -> str:
    """Format an ISO datetime like «۶ دی ۱۴۰۵، ۱۲:۴۲» in Tehran time."""
    parsed = _parse_datetime_tehran(value)
    if parsed is None:
        return ""
    jy, jm, jd = gregorian_to_jalali(parsed.year, parsed.month, parsed.day)
    text = f"{fa_digits(jd)} {JALALI_MONTHS[jm - 1]}"
    if with_year:
        text += f" {fa_digits(jy)}"
    text += f"، {fa_digits(f'{parsed.hour:02d}')}:{fa_digits(f'{parsed.minute:02d}')}"
    return text


def format_jalali_day_and_time(value: object) -> str:
    """Short Jalali date without year plus time, e.g. «۶ دی، ۱۴:۰۰»."""
    parsed = _parse_datetime_tehran(value)
    if parsed is None:
        return ""
    _jy, jm, jd = gregorian_to_jalali(parsed.year, parsed.month, parsed.day)
    text = (
        f"{fa_digits(jd)} {JALALI_MONTHS[jm - 1]}، "
        f"{fa_digits(f'{parsed.hour:02d}')}:{fa_digits(f'{parsed.minute:02d}')}"
    )
    return text
