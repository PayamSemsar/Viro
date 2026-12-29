"""Chart shapes for the Flet interface.

The shapes are drawn with ``flet.canvas`` primitives (lines, rectangles,
paths and text). Each function returns a list of shapes for a given pixel
size, so the UI can redraw on resize and the shapes can be tested without
a display.

* :func:`price_chart_shapes` — simple line chart of the closing price.
* :func:`candlestick_shapes` — daily candlesticks with SMA overlays and volume bars.
* :func:`equity_shapes` — strategy equity curve compared with buy-and-hold.

Prices are in rials.
"""

from __future__ import annotations

import math
from typing import Optional, Sequence

import flet as ft
import flet.canvas as cv

from ..models import Candle
from ..textfmt import fa_digits, fa_number

FONT = "Vazirmatn"

LRI = "\u2066"
PDI = "\u2069"


def _ltr(text: object) -> str:
    """Keep numbers and dates left-to-right inside the RTL interface."""
    return f"{LRI}{text}{PDI}"

BG = "#0d131b"
GRID = "#1c2632"
TEXT = "#cfd8e3"
MUTED = "#7d8a9c"
UP = "#46d17a"
DOWN = "#ff6b6b"
GOLD = "#e6b450"
BENCH = "#8b98aa"
OVERLAY_COLORS = ("#e6b450", "#5aa9e6", "#c084fc", "#f97316", "#2dd4bf")


def _fill(color: str) -> ft.Paint:
    return ft.Paint(color=color, style=ft.PaintingStyle.FILL, anti_alias=True)


def _stroke(color: str, width: float = 1.0) -> ft.Paint:
    return ft.Paint(
        color=color,
        stroke_width=width,
        style=ft.PaintingStyle.STROKE,
        stroke_cap=ft.StrokeCap.ROUND,
        stroke_join=ft.StrokeJoin.ROUND,
        anti_alias=True,
    )


def _style(size: int = 10, color: str = MUTED, bold: bool = False) -> ft.TextStyle:
    return ft.TextStyle(
        size=size,
        color=color,
        font_family="VazirmatnBold" if bold else FONT,
    )


def _nice_step(span: float, target_lines: int = 5) -> float:
    if span <= 0:
        return 1.0
    raw = span / max(1, target_lines)
    exp = math.floor(math.log10(raw))
    base = raw / (10**exp)
    for nice in (1, 2, 2.5, 5, 10):
        if base <= nice:
            return nice * (10**exp)
    return 10 ** (exp + 1)


def _compact_number(value: float) -> str:
    """Compact Persian number for axis labels (e.g. ۱٫۲ م)."""
    if abs(value) >= 1_000_000_000:
        return fa_digits(f"{value / 1_000_000_000:.1f}") + " میلیارد"
    if abs(value) >= 1_000_000:
        return fa_digits(f"{value / 1_000_000:.1f}") + " م"
    return fa_number(value, 0)


def _empty_shapes(width: float, height: float, text: str) -> list:
    return [
        cv.Text(
            x=width / 2,
            y=height / 2,
            value=text or "داده‌ای برای نمایش وجود ندارد.",
            alignment=ft.Alignment(0, 0),
            max_width=max(120.0, width - 40),
            text_align=ft.TextAlign.CENTER,
            style=_style(12, MUTED),
        )
    ]


def _legend(width: float, items: Sequence[tuple[str, str]], top: float = 10) -> list:
    shapes = []
    for idx, (label, color) in enumerate(items):
        shapes.append(
            cv.Text(
                x=12 + idx * 78,
                y=top,
                value=label,
                alignment=ft.Alignment(-1, -1),
                style=_style(10, color, bold=True),
            )
        )
    return shapes


def _grid(
    width: float,
    height: float,
    left: float,
    right: float,
    top: float,
    bottom: float,
    lo: float,
    hi: float,
) -> list:
    shapes = []
    step = _nice_step(hi - lo, 5)
    start = math.ceil(lo / step) * step
    price = start
    guard = 0
    while price <= hi + step * 0.001 and guard < 20:
        frac = (price - lo) / (hi - lo)
        y = bottom - frac * (bottom - top)
        shapes.append(
            cv.Line(left, y, width - right, y, _stroke(GRID, 1))
        )
        shapes.append(
            cv.Text(
                x=width - 6,
                y=y,
                value=_ltr(_compact_number(price)),
                alignment=ft.Alignment(1, 0),
                style=_style(9, MUTED),
            )
        )
        price += step
        guard += 1
    return shapes


def _compact_toman(value_rial: float) -> str:
    """Compact Toman label for a price chart axis (e.g. ۲۴٫۹ م)."""
    toman = value_rial / 10.0
    if abs(toman) >= 1_000_000:
        return fa_digits(f"{toman / 1_000_000:.1f}") + " م"
    return fa_number(toman, 0)


def price_chart_shapes(
    width: float,
    height: float,
    candles: Sequence[Candle],
    empty_text: str = "",
) -> list:
    """Build a simple, readable line chart of the closing price (in Toman)."""
    width = max(320.0, float(width))
    height = max(200.0, float(height))
    bars = [c for c in candles if c.close > 0]
    if not bars:
        return _empty_shapes(width, height, empty_text or "قیمتی برای نمایش وجود ندارد.")

    left, right, top, bottom = 10.0, 86.0, 18.0, 24.0
    plot_w = max(10.0, width - left - right)
    plot_h = max(40.0, height - top - bottom)
    values = [c.close for c in bars]
    lo, hi = min(values), max(values)
    if hi <= lo:
        hi = lo + 1.0
    pad = (hi - lo) * 0.06
    lo -= pad
    hi += pad

    shapes: list = []
    step = _nice_step(hi - lo, 5)
    price = math.ceil(lo / step) * step
    guard = 0
    while price <= hi + step * 0.001 and guard < 20:
        frac = (price - lo) / (hi - lo)
        y = (height - bottom) - frac * plot_h
        shapes.append(cv.Line(left, y, width - right, y, _stroke(GRID, 1)))
        shapes.append(
            cv.Text(
                x=width - 6,
                y=y,
                value=_ltr(_compact_toman(price)),
                alignment=ft.Alignment(1, 0),
                style=_style(9, MUTED),
            )
        )
        price += step
        guard += 1

    n = len(values)
    denom = max(1, n - 1)

    def x_of(i: int) -> float:
        return left + (i / denom) * plot_w

    def y_of(v: float) -> float:
        return (height - bottom) - ((v - lo) / (hi - lo)) * plot_h

    if n >= 2:
        elements = [
            cv.Path.MoveTo(x_of(0), y_of(values[0])),
            *[cv.Path.LineTo(x_of(i), y_of(v)) for i, v in enumerate(values[1:], start=1)],
        ]
        shapes.append(cv.Path(elements=elements, paint=_stroke(GOLD, 2.4)))
    last_x, last_y = x_of(n - 1), y_of(values[-1])
    shapes.append(cv.Rect(x=last_x - 3, y=last_y - 3, width=6, height=6, paint=_fill(GOLD)))

    y_date = height - 18
    shapes.append(
        cv.Text(
            x=left + 2,
            y=y_date,
            value=_ltr(fa_digits(bars[0].date)),
            alignment=ft.Alignment(-1, -1),
            style=_style(9, MUTED),
        )
    )
    shapes.append(
        cv.Text(
            x=width - right - 2,
            y=y_date,
            value=_ltr(fa_digits(bars[-1].date)),
            alignment=ft.Alignment(1, -1),
            style=_style(9, MUTED),
        )
    )
    if n >= 3:
        mid = bars[n // 2]
        shapes.append(
            cv.Text(
                x=left + plot_w / 2,
                y=y_date,
                value=_ltr(fa_digits(mid.date)),
                alignment=ft.Alignment(0, -1),
                style=_style(9, MUTED),
            )
        )
    return shapes


def candlestick_shapes(
    width: float,
    height: float,
    candles: Sequence[Candle],
    overlays: Optional[dict[str, Sequence[Optional[float]]]] = None,
    title: str = "",
    empty_text: str = "",
) -> list:
    """Build canvas shapes for a candlestick chart.

    ``overlays`` maps a legend label (e.g. ``SMA۲۰``) to a list of values
    aligned with ``candles`` (``None`` skips a point on the line).
    """
    width = max(320.0, float(width))
    height = max(200.0, float(height))
    bars = list(candles)
    if not bars:
        return _empty_shapes(width, height, empty_text)

    left, right, top, bottom = 10.0, 72.0, 30.0, 22.0
    plot_w = max(10.0, width - left - right)
    usable_h = max(60.0, height - top - bottom)
    vol_h = max(24.0, usable_h * 0.16)
    price_top = top
    price_bottom = height - bottom - vol_h - 10.0
    vol_top = price_bottom + 8.0
    vol_bottom = height - bottom

    lo = min(c.low for c in bars)
    hi = max(c.high for c in bars)
    overlay_series: list[tuple[str, str, list[Optional[float]]]] = []
    for idx, (name, values) in enumerate((overlays or {}).items()):
        series = list(values)
        overlay_series.append((name, OVERLAY_COLORS[idx % len(OVERLAY_COLORS)], series))
        for v in series:
            if v is not None:
                lo = min(lo, v)
                hi = max(hi, v)
    if hi <= lo:
        hi = lo + 1.0
    pad = (hi - lo) * 0.06
    lo -= pad
    hi += pad

    def y_of(price: float) -> float:
        return price_bottom - (price - lo) / (hi - lo) * (price_bottom - price_top)

    shapes: list = []
    shapes.extend(_grid(width, height, left, width - right, price_top, price_bottom, lo, hi))

    if title:
        shapes.append(
            cv.Text(
                x=width - 10,
                y=10,
                value=title,
                alignment=ft.Alignment(1, -1),
                style=_style(12, TEXT, bold=True),
            )
        )

    legend_items: list[tuple[str, str]] = [("SMA۲۰", OVERLAY_COLORS[0]), ("SMA۵۰", OVERLAY_COLORS[1])]
    for idx in range(2, len(overlay_series)):
        legend_items.append((overlay_series[idx][0], overlay_series[idx][1]))
    shapes.extend(_legend(width, legend_items))

    n = len(bars)
    step = plot_w / max(1, n)
    body_w = max(2.0, min(14.0, step * 0.62))
    max_vol = max((c.volume for c in bars), default=0.0)

    for i, c in enumerate(bars):
        x_center = left + (i + 0.5) * step
        color = UP if c.close >= c.open else DOWN
        wick_top = y_of(c.high)
        wick_bottom = y_of(c.low)
        shapes.append(cv.Line(x_center, wick_top, x_center, wick_bottom, _stroke(color, 1.0)))
        y_open, y_close = y_of(c.open), y_of(c.close)
        body_top = min(y_open, y_close)
        body_h = max(1.0, abs(y_close - y_open))
        shapes.append(
            cv.Rect(
                x=x_center - body_w / 2,
                y=body_top,
                width=body_w,
                height=body_h,
                paint=_fill(color),
            )
        )
        if max_vol > 0 and c.volume > 0:
            vh = max(1.0, (c.volume / max_vol) * (vol_bottom - vol_top))
            shapes.append(
                cv.Rect(
                    x=x_center - body_w / 2,
                    y=vol_bottom - vh,
                    width=body_w,
                    height=vh,
                    paint=_fill("#2c4a3c" if c.close >= c.open else "#4a2c30"),
                )
            )

    for _name, color, series in overlay_series:
        elements = []
        started = False
        for i, v in enumerate(series):
            if v is None:
                started = False
                continue
            x = left + (i + 0.5) * step
            y = y_of(v)
            if not started:
                elements.append(cv.Path.MoveTo(x, y))
                started = True
            else:
                elements.append(cv.Path.LineTo(x, y))
        if len(elements) >= 2:
            shapes.append(cv.Path(elements=elements, paint=_stroke(color, 1.6)))

    # date labels: first, middle and last candle
    if n >= 1:
        y_date = height - 18
        first = _ltr(fa_digits(bars[0].date))
        last = _ltr(fa_digits(bars[-1].date))
        shapes.append(
            cv.Text(
                x=left + 2,
                y=y_date,
                value=first,
                alignment=ft.Alignment(-1, -1),
                style=_style(9, MUTED),
            )
        )
        shapes.append(
            cv.Text(
                x=width - right - 2,
                y=y_date,
                value=last,
                alignment=ft.Alignment(1, -1),
                style=_style(9, MUTED),
            )
        )
        if n >= 3:
            mid = bars[n // 2]
            shapes.append(
                cv.Text(
                    x=left + plot_w / 2,
                    y=y_date,
                    value=_ltr(fa_digits(mid.date)),
                    alignment=ft.Alignment(0, -1),
                    style=_style(9, MUTED),
                )
            )
    return shapes


def equity_shapes(
    width: float,
    height: float,
    equity_curve: Sequence[tuple[str, float]],
    benchmark_curve: Sequence[tuple[str, float]] = (),
    initial_capital: float = 0.0,
    empty_text: str = "",
) -> list:
    """Build canvas shapes for the backtest equity chart (strategy vs buy-and-hold)."""
    width = max(320.0, float(width))
    height = max(180.0, float(height))
    equity = list(equity_curve or [])
    bench = list(benchmark_curve or [])
    if not equity:
        return _empty_shapes(width, height, empty_text or "برای دیدن نمودار، بک‌تست را اجرا کنید.")

    left, right, top, bottom = 10.0, 72.0, 30.0, 22.0
    plot_w = max(10.0, width - left - right)
    plot_h = max(40.0, height - top - bottom)

    values = [v for _, v in equity] + [v for _, v in bench]
    if initial_capital > 0:
        values.append(initial_capital)
    lo, hi = min(values), max(values)
    if hi <= lo:
        hi = lo + 1.0
    pad = (hi - lo) * 0.06
    lo -= pad
    hi += pad

    def y_of(value: float) -> float:
        return (height - bottom) - (value - lo) / (hi - lo) * plot_h

    shapes: list = []
    shapes.extend(_grid(width, height, left, width - right, top, height - bottom, lo, hi))
    shapes.append(
        cv.Text(
            x=width - 10,
            y=10,
            value="مقایسه سرمایه (ریال)",
            alignment=ft.Alignment(1, -1),
            style=_style(12, TEXT, bold=True),
        )
    )
    shapes.extend(_legend(width, [("استراتژی", UP), ("نگه داشتن صندوق", BENCH)]))

    n = len(equity)
    denom = max(1, n - 1)

    def x_of(i: int, count: int) -> float:
        if count <= 1:
            return left
        return left + i / max(1, count - 1) * plot_w

    if initial_capital > 0 and lo <= initial_capital <= hi:
        y0 = y_of(initial_capital)
        shapes.append(cv.Line(left, y0, width - right, y0, _stroke("#3a4757", 1)))

    if len(bench) >= 2:
        elements = [
            cv.Path.MoveTo(x_of(0, len(bench)), y_of(bench[0][1])),
            *[cv.Path.LineTo(x_of(i, len(bench)), y_of(v)) for i, (_, v) in enumerate(bench[1:], start=1)],
        ]
        shapes.append(cv.Path(elements=elements, paint=_stroke(BENCH, 1.6)))

    if len(equity) >= 2:
        elements = [
            cv.Path.MoveTo(x_of(0, n), y_of(equity[0][1])),
            *[cv.Path.LineTo(x_of(i, n), y_of(v)) for i, (_, v) in enumerate(equity[1:], start=1)],
        ]
        shapes.append(cv.Path(elements=elements, paint=_stroke(UP, 2.0)))

    if n >= 1:
        y_date = height - 18
        shapes.append(
            cv.Text(
                x=left + 2,
                y=y_date,
                value=_ltr(fa_digits(equity[0][0])),
                alignment=ft.Alignment(-1, -1),
                style=_style(9, MUTED),
            )
        )
        shapes.append(
            cv.Text(
                x=width - right - 2,
                y=y_date,
                value=_ltr(fa_digits(equity[-1][0])),
                alignment=ft.Alignment(1, -1),
                style=_style(9, MUTED),
            )
        )
        if n >= 3:
            mid = equity[n // 2]
            shapes.append(
                cv.Text(
                    x=left + plot_w / 2,
                    y=y_date,
                    value=_ltr(fa_digits(mid[0])),
                    alignment=ft.Alignment(0, -1),
                    style=_style(9, MUTED),
                )
            )
    return shapes
