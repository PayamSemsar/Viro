"""Tests for the bar-chart data: real-candle aggregation, axis step, labels."""

from __future__ import annotations

from datetime import date, timedelta

from viro import chart_data
from viro.chart_data import (
    BAR_RANGES,
    axis_label_fa,
    axis_ticks,
    aggregate_bars,
    bar_info_fa,
    bar_tooltip_fa,
    label_indices,
    nice_step_toman,
)
from viro.models import Candle
from viro.textfmt import fa_number

ASCII_DIGITS = set("0123456789")


def make_candles(start: date, count: int, base: float = 200_000_000.0, step: float = 1_000_000.0):
    """Daily candles on consecutive days with a known close per day."""
    out = []
    for i in range(count):
        d = start + timedelta(days=i)
        close = base + i * step
        out.append(
            Candle(
                date=d.isoformat(),
                open=close - step / 2,
                high=close + 2_000_000.0,
                low=close - 3_000_000.0,
                close=close,
                volume=0,
            )
        )
    return out


def test_seven_ranges_with_persian_labels():
    assert [r.label_fa for r in BAR_RANGES] == [
        "روزانه",
        "۳ روز",
        "هفته",
        "ماه",
        "۳ ماه",
        "۶ ماه",
        "۱ سال",
    ]
    assert [r.key for r in BAR_RANGES] == ["daily", "3d", "week", "month", "3month", "6month", "year"]


def test_daily_bars_use_real_closes_and_last_30_days():
    candles = make_candles(date(2026, 11, 1), 40)
    series = aggregate_bars(candles, "daily")
    assert series.ok is True
    assert series.note_fa == ""  # 30 of 30 bars available
    assert len(series.bars) == 30
    assert series.bars[-1].close == candles[-1].close
    assert series.bars[-1].start_date == series.bars[-1].end_date == candles[-1].date
    assert series.bars[0].start_date == candles[-30].date
    # each daily bar = one real day and the real close of that day
    for bar, candle in zip(series.bars, candles[-30:]):
        assert bar.close == candle.close
        assert bar.days == 1
        assert bar.high == candle.high and bar.low == candle.low


def test_three_day_bars_group_three_real_days_each():
    candles = make_candles(date(2026, 1, 1), 300)
    series = aggregate_bars(candles, "3d")
    assert series.ok is True
    assert len(series.bars) == 30
    # each bucket has 3 real days (except possibly the first bucket)
    for bar in series.bars[1:]:
        assert bar.days == 3
    # close of a bar is the real close of the last day in that bucket
    by_date = {c.date: c for c in candles}
    for bar in series.bars:
        assert bar.close == by_date[bar.end_date].close
    assert series.bars[-1].end_date == candles[-1].date
    # consecutive bars do not overlap and are ordered oldest -> newest
    for older, newer in zip(series.bars, series.bars[1:]):
        assert older.end_date < newer.start_date


def test_week_bars_start_on_saturday_and_cover_the_real_days():
    candles = make_candles(date(2025, 6, 1), 400)
    series = aggregate_bars(candles, "week")
    assert series.ok is True
    assert len(series.bars) == 26
    by_date = {c.date: c for c in candles}
    for bar in series.bars:
        assert date.fromisoformat(bar.start_date).weekday() in (5, 6, 0)  # week ends on Friday
        start = date.fromisoformat(bar.start_date)
        end = date.fromisoformat(bar.end_date)
        saturday = start - timedelta(days=(start.weekday() + 2) % 7)
        assert (end - saturday).days <= 6
        assert bar.close == by_date[bar.end_date].close
        assert bar.days >= 1
    assert series.bars[-1].end_date == candles[-1].date


def test_month_quarter_halfyear_and_year_bars_group_real_candles():
    candles = make_candles(date(2014, 1, 1), 365 * 13)
    by_date = {c.date: c for c in candles}

    month = aggregate_bars(candles, "month")
    assert month.ok is True and month.note_fa == ""
    assert len(month.bars) == 24
    months = {(date.fromisoformat(b.end_date).year, date.fromisoformat(b.end_date).month) for b in month.bars}
    assert len(months) == 24  # one bar per calendar month
    for bar in month.bars:
        assert bar.close == by_date[bar.end_date].close
    assert month.bars[-1].end_date == candles[-1].date

    quarter = aggregate_bars(candles, "3month")
    assert quarter.ok is True and quarter.note_fa == ""
    assert len(quarter.bars) == 20
    for bar in quarter.bars:
        assert date.fromisoformat(bar.end_date).month in (3, 6, 9, 12)
        assert bar.close == by_date[bar.end_date].close

    half = aggregate_bars(candles, "6month")
    assert half.ok is True and half.note_fa == ""
    assert len(half.bars) == 16
    for bar in half.bars:
        assert date.fromisoformat(bar.end_date).month in (6, 12)
        assert bar.close == by_date[bar.end_date].close

    year = aggregate_bars(candles, "year")
    assert year.ok is True and year.note_fa == ""
    assert len(year.bars) == 12
    years = [date.fromisoformat(b.end_date).year for b in year.bars]
    assert years == list(range(2015, 2027))  # last 12 full years 2015..2026
    for bar in year.bars:
        assert bar.close == by_date[bar.end_date].close
    for bar in year.bars[:-1]:
        assert bar.end_date.endswith("-12-31")
    assert year.bars[-1].end_date == candles[-1].date


def test_short_or_empty_history_is_reported_honestly():
    short = make_candles(date(2026, 12, 1), 10)
    daily = aggregate_bars(short, "daily")
    assert daily.ok is True
    assert len(daily.bars) == 10
    assert "فقط ۱۰ میله از ۳۰" in daily.note_fa
    assert "تاریخچه کوتاه" in daily.note_fa

    year = aggregate_bars(short, "year")
    assert year.ok is False
    assert year.note_fa.startswith("داده کافی برای بازه «۱ سال» موجود نیست")
    assert "۱۰ روز داده واقعی TGJU" in year.note_fa
    assert len(year.bars) == 1  # one real bucket, not enough for a chart

    week = aggregate_bars(short, "week")
    assert week.ok is True  # 2 weeks of data -> 2 real bars, with an honest note
    assert "فقط ۲ میله از ۲۶" in week.note_fa

    empty = aggregate_bars([], "month")
    assert empty.ok is False
    assert empty.bars == ()
    assert "داده کافی" in empty.note_fa
    # bad rows are ignored, never invented
    bad = [Candle(date="bad", open=1, high=1, low=1, close=1, volume=0)]
    assert aggregate_bars(bad, "daily").ok is False


def test_axis_step_is_clean_and_example_one_million_toman():
    # 23M..27M Toman -> clean 1,000,000 Toman steps
    ticks, step = axis_ticks(23_000_000, 27_000_000)
    assert step == 1_000_000
    assert ticks == [23e6, 24e6, 25e6, 26e6, 27e6]
    assert all(b - a == step for a, b in zip(ticks, ticks[1:]))

    # A narrower typical gold range still gets clean steps and covers [low, high]
    ticks, step = axis_ticks(24_000_000, 26_700_000)
    assert step in (250_000, 500_000, 1_000_000)
    assert ticks[0] <= 24_000_000 and ticks[-1] >= 26_700_000
    assert all(b - a == step for a, b in zip(ticks, ticks[1:]))
    assert 3 <= len(ticks) <= 10
    for tick in ticks:
        assert tick % step == 0
        assert tick == round(tick)  # whole Toman, no decimals

    # never closer than 1000 Toman, even for a tiny span
    ticks, step = axis_ticks(24_000_010, 24_000_020)
    assert step == 1_000
    assert len(ticks) >= 2
    # flat series still gets at least two ticks
    ticks, step = axis_ticks(25_000_000, 25_000_000)
    assert len(ticks) >= 2
    assert ticks[0] < 25_000_000 < ticks[-1]
    # nice steps are always 1/2/2.5/5 x 10^n
    for span in (100_000, 500_000, 1_500_000, 3_000_000, 7_000_000, 40_000_000):
        step = nice_step_toman(span)
        mantissa = step / 10 ** len(str(int(step))) * 10
        assert mantissa in (1.0, 2.0, 2.5, 5.0, 10.0)
    # reversed input works the same
    assert axis_ticks(27_000_000, 23_000_000) == axis_ticks(23_000_000, 27_000_000)


def test_axis_labels_are_persian_digits_without_ascii():
    ticks, _step = axis_ticks(23_000_000, 27_000_000)
    labels = [axis_label_fa(t) for t in ticks]
    assert labels[0] == fa_number(23_000_000)
    assert "۲۳" in labels[0] and "۰۰۰" in labels[0]
    for label in labels:
        assert not (set(label) & ASCII_DIGITS)
    assert axis_label_fa(25_000_000).endswith("۰۰۰")


def test_tooltip_and_hover_text_have_jalali_date_price_and_toman():
    candles = make_candles(date(2026, 12, 20), 8, base=246_791_000.0)
    series = aggregate_bars(candles, "daily")
    last = series.bars[-1]
    tooltip = bar_tooltip_fa(last)
    lines = tooltip.split("\n")
    assert len(lines) == 2
    assert lines[0] == "۶ دی ۱۴۰۵"  # 2026-12-27 in Jalali
    assert lines[1].startswith("قیمت: ")
    assert lines[1].endswith(" تومان")
    assert fa_number(last.close / 10.0) in lines[1]
    assert not (set(tooltip) & ASCII_DIGITS)

    info = bar_info_fa(last)
    assert "۶ دی ۱۴۰۵" in info
    assert "تومان" in info
    assert "—" in info

    # multi-day bar shows the whole Jalali interval
    month = aggregate_bars(make_candles(date(2026, 11, 1), 40), "month")
    text = bar_tooltip_fa(month.bars[-1])
    head = text.split("\n")[0]
    assert " تا " in head
    assert head.startswith("۱۰ آذر ۱۴۰۵") and head.endswith("۱۹ آذر ۱۴۰۵")
    assert not (set(text) & ASCII_DIGITS)


def test_label_indices_always_include_the_newest_bar():
    assert label_indices(0, 10) == []
    assert label_indices(5, 10) == [0, 1, 2, 3, 4]
    picked = label_indices(30, 10)
    assert picked[-1] == 29
    assert len(picked) == 10
    assert all(b - a >= 3 for a, b in zip(picked, picked[1:]))
    assert chart_data.DEFAULT_BAR_RANGE in {r.key for r in BAR_RANGES}
