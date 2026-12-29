"""Data for the bar price chart: real TGJU candles grouped into time ranges.

Every option of the chart's range menu is a **time interval per bar**:

     روزانه   each bar = one trading day        (last 30 bars)
     ۳ روز    each bar = a 3-day bucket          (last 30 bars)
     هفته     each bar = one week (Saturday start, Iranian week)  (last 26 bars)
     ماه      each bar = one calendar month      (last 24 bars)
     ۳ ماه    each bar = one quarter (3 months)  (last 20 bars)
     ۶ ماه    each bar = one half-year           (last 16 bars)
     ۱ سال    each bar = one calendar year       (last 12 bars)

The height of a bar is the **real closing price of the last TGJU day in that
interval** (rials per gram; the UI divides by 10 for Toman). Nothing is
invented: if the stored TGJU history is shorter than the requested range, the
series carries an honest Persian note (or ``ok=False`` when fewer than two
bars exist and the chart shows a message instead of bars).

This module is pure Python (no Flet), so tests check it without a display.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Optional, Sequence

from .jalali import format_jalali_date
from .models import Candle
from .textfmt import fa_digits, fa_number


@dataclass(frozen=True)
class BarRange:
    """One option of the range menu."""

    key: str
    label_fa: str
    bucket: str  # "day" | "3day" | "week" | "month" | "3month" | "6month" | "year"
    target_bars: int


BAR_RANGES: tuple[BarRange, ...] = (
    BarRange("daily", "روزانه", "day", 30),
    BarRange("3d", "۳ روز", "3day", 30),
    BarRange("week", "هفته", "week", 26),
    BarRange("month", "ماه", "month", 24),
    BarRange("3month", "۳ ماه", "3month", 20),
    BarRange("6month", "۶ ماه", "6month", 16),
    BarRange("year", "۱ سال", "year", 12),
)
DEFAULT_BAR_RANGE = "month"
_RANGE_BY_KEY = {r.key: r for r in BAR_RANGES}


@dataclass(frozen=True)
class Bar:
    """One bar: a real time interval and the real TGJU close at its end."""

    start_date: str  # first TGJU day in the interval (ISO)
    end_date: str  # last TGJU day in the interval (ISO)
    close: float  # rials per gram (real close of end_date)
    high: float
    low: float
    days: int  # number of TGJU daily rows in the interval


@dataclass(frozen=True)
class BarSeries:
    """Aggregated bars for one range."""

    range_key: str
    label_fa: str
    bars: tuple[Bar, ...]  # oldest first
    target_bars: int
    ok: bool
    note_fa: str = ""
    source_days: int = 0  # number of usable TGJU daily rows in the input


def _bucket_key(day: date, bucket: str) -> tuple:
    if bucket == "day":
        return (day.isoformat(),)
    if bucket == "3day":
        return ("3d", day.toordinal() // 3)
    if bucket == "week":
        # Iranian week starts on Saturday (Python weekday: Sat=5).
        start = day - timedelta(days=(day.weekday() + 2) % 7)
        return ("w", start.isoformat())
    if bucket == "month":
        return ("m", day.year, day.month)
    if bucket == "3month":
        return ("q", day.year, (day.month - 1) // 3)
    if bucket == "6month":
        return ("h", day.year, (day.month - 1) // 6)
    if bucket == "year":
        return ("y", day.year)
    raise ValueError(f"نوع بازه نمودار ناشناخته است: {bucket}")


def aggregate_bars(candles: Sequence[Candle], range_key: str = DEFAULT_BAR_RANGE) -> BarSeries:
    """Group real TGJU candles into bars of the chosen interval."""
    spec = _RANGE_BY_KEY.get(range_key) or _RANGE_BY_KEY[DEFAULT_BAR_RANGE]
    rows: list[tuple[date, Candle]] = []
    for candle in candles or []:
        if candle is None or not candle.close or candle.close <= 0 or not candle.date:
            continue
        try:
            day = date.fromisoformat(str(candle.date)[:10])
        except ValueError:
            continue
        rows.append((day, candle))
    rows.sort(key=lambda item: (item[0], item[1].date))
    source_days = len(rows)

    groups: dict[tuple, list[Candle]] = {}
    order: list[tuple] = []
    for day, candle in rows:
        key = _bucket_key(day, spec.bucket)
        if key not in groups:
            groups[key] = []
            order.append(key)
        groups[key].append(candle)

    all_bars: list[Bar] = []
    for key in order:
        items = groups[key]
        first, last = items[0], items[-1]
        highs = [c.high if c.high > 0 else c.close for c in items]
        lows = [c.low if c.low > 0 else c.close for c in items]
        all_bars.append(
            Bar(
                start_date=str(first.date)[:10],
                end_date=str(last.date)[:10],
                close=float(last.close),
                high=float(max(highs)),
                low=float(min(lows)),
                days=len(items),
            )
        )

    bars = tuple(all_bars[-spec.target_bars :])
    if len(bars) < 2:
        note = (
            f"داده کافی برای بازه «{spec.label_fa}» موجود نیست: "
            f"فقط {fa_number(source_days)} روز داده واقعی TGJU ذخیره شده است."
        )
        return BarSeries(
            range_key=spec.key,
            label_fa=spec.label_fa,
            bars=bars,
            target_bars=spec.target_bars,
            ok=False,
            note_fa=note,
            source_days=source_days,
        )

    note = ""
    if len(bars) < spec.target_bars:
        note = (
            f"در بازه «{spec.label_fa}» فقط {fa_number(len(bars))} میله از "
            f"{fa_number(spec.target_bars)} میله موجود است؛ تاریخچه کوتاه‌تر است."
        )
    return BarSeries(
        range_key=spec.key,
        label_fa=spec.label_fa,
        bars=bars,
        target_bars=spec.target_bars,
        ok=True,
        note_fa=note,
        source_days=source_days,
    )


# --------------------------------------------------------------------------- #
# Price axis (right side, Toman)
# --------------------------------------------------------------------------- #
AXIS_TARGET_TICKS = 6
NICE_FACTORS: tuple[float, ...] = (1.0, 2.0, 2.5, 5.0, 10.0)
MIN_TOMAN_STEP = 1_000.0  # Toman; never show ticks closer than 1000 Toman


def nice_step_toman(span_toman: float, target: int = AXIS_TARGET_TICKS) -> float:
    """A clean step (1, 2, 2.5 or 5 × 10^n Toman) for the given price span."""
    target = max(1, int(target))
    span = max(float(span_toman or 0.0), MIN_TOMAN_STEP)
    raw = span / target
    exp = math.floor(math.log10(raw))
    base = raw / (10**exp)
    step = 10 ** (exp + 1)
    for factor in NICE_FACTORS:
        if base <= factor + 1e-12:
            step = factor * (10**exp)
            break
    step = max(float(step), float(MIN_TOMAN_STEP))
    # Keep steps as clean multiples of 1000 Toman (no floating dust).
    if step >= 1_000:
        step = round(step / 1_000.0) * 1_000.0
    return float(step)


def axis_ticks(
    low_toman: float, high_toman: float, target: int = AXIS_TARGET_TICKS
) -> tuple[list[float], float]:
    """Return (ticks, step) covering [low, high] in Toman, bottom to top."""
    low = float(low_toman or 0.0)
    high = float(high_toman or 0.0)
    if high < low:
        low, high = high, low
    step = nice_step_toman(high - low, target)
    if high <= low:
        start = math.floor((low - step) / step) * step
        end = math.ceil((high + step) / step) * step
    else:
        start = math.floor(low / step + 1e-9) * step
        end = math.ceil(high / step - 1e-9) * step
    if end <= start:
        end = start + step
    ticks: list[float] = []
    value = start
    guard = 0
    while value <= end + step * 1e-6 and guard < 40:
        ticks.append(round(value, 4))
        value += step
        guard += 1
    return ticks, step


def axis_label_fa(tick_toman: float) -> str:
    """Persian label for one price tick (Toman, thousands separators)."""
    return fa_number(tick_toman)


def bar_tooltip_fa(bar: Bar, price_toman: Optional[float] = None) -> str:
    """Tooltip text: Jalali date/interval, price and Toman unit."""
    if bar.start_date == bar.end_date:
        when = format_jalali_date(bar.end_date)
    else:
        when = f"{format_jalali_date(bar.start_date)} تا {format_jalali_date(bar.end_date)}"
    toman = bar.close / 10.0 if price_toman is None else float(price_toman)
    return f"{when}\nقیمت: {fa_number(toman)} تومان"


def bar_info_fa(bar: Bar, price_toman: Optional[float] = None) -> str:
    """One-line hover text shown inside the chart: date — price Toman."""
    if bar.start_date == bar.end_date:
        when = format_jalali_date(bar.end_date)
    else:
        when = f"{format_jalali_date(bar.start_date)} تا {format_jalali_date(bar.end_date)}"
    toman = bar.close / 10.0 if price_toman is None else float(price_toman)
    return f"{when} — {_ltr(fa_number(toman))} تومان"


def _ltr(text: object) -> str:
    return f"\u2066{text}\u2069"


def label_indices(count: int, max_labels: int) -> list[int]:
    """Indices of bars that get a date label on the x axis (always the last)."""
    if count <= 0:
        return []
    max_labels = max(1, int(max_labels))
    if count <= max_labels:
        return list(range(count))
    step = math.ceil(count / max_labels)
    return sorted({count - 1 - j * step for j in range((count + step - 1) // step) if count - 1 - j * step >= 0})


def fa_digits_safe(text: str) -> str:
    return fa_digits(text)
