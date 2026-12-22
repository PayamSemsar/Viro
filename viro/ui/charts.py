"""Custom-painted charts (candlesticks + equity curve) using QPainter only."""

from __future__ import annotations

from typing import Optional, Sequence

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QPainter, QPen, QPolygonF
from PySide6.QtWidgets import QSizePolicy, QWidget

from ..models import Candle
from ..textfmt import fa_digits, fa_number

BG = QColor("#12161c")
GRID = QColor("#1f2630")
TEXT = QColor("#cfd6e0")
MUTED = QColor("#7f8b9c")
UP = QColor("#4fd168")
DOWN = QColor("#ff6b6b")
OVERLAY_COLORS = ["#e3b341", "#5aa9e6", "#c084fc", "#f97316", "#2dd4bf"]


def _nice_step(span: float, target_lines: int = 5) -> float:
    if span <= 0:
        return 1.0
    raw = span / max(1, target_lines)
    import math

    exp = math.floor(math.log10(raw))
    base = raw / (10 ** exp)
    for nice in (1, 2, 2.5, 5, 10):
        if base <= nice:
            return nice * (10 ** exp)
    return 10 ** (exp + 1)


def _compact_number(value: float) -> str:
    """Compact Persian number for axis labels (e.g. ۱٫۲ م)."""
    if abs(value) >= 1_000_000_000:
        return fa_digits(f"{value / 1_000_000_000:.1f}") + " میلیارد"
    if abs(value) >= 1_000_000:
        return fa_digits(f"{value / 1_000_000:.1f}") + " م"
    if abs(value) >= 1_000:
        return fa_digits(f"{value / 1_000:.0f}") + " هـ"
    return fa_number(value, 0)


class CandlestickChart(QWidget):
    """Candlestick chart with SMA overlays and volume bars."""

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setMinimumHeight(300)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self._candles: list[Candle] = []
        self._overlays: dict[str, list[Optional[float]]] = {}
        self._title = ""
        self._empty_text = "داده‌ای برای نمایش وجود ندارد. دکمه «به‌روزرسانی» را بزنید."

    def set_data(
        self,
        candles: Sequence[Candle],
        title: str = "",
        overlays: Optional[dict[str, Sequence[Optional[float]]]] = None,
        max_bars: int = 90,
    ) -> None:
        bars = list(candles)[-max_bars:]
        offset = len(candles) - len(bars)
        self._candles = bars
        self._overlays = {}
        for name, values in (overlays or {}).items():
            self._overlays[name] = list(values[offset:]) if len(values) >= offset else []
        self._title = title
        self.update()

    def clear(self, text: str = "") -> None:
        self._candles = []
        self._overlays = {}
        self._title = ""
        if text:
            self._empty_text = text
        self.update()

    def paintEvent(self, event) -> None:  # noqa: N802 (Qt naming)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing, True)
        rect = self.rect()
        painter.fillRect(rect, BG)
        painter.setPen(QPen(QColor("#232a34"), 1))
        painter.drawRoundedRect(rect.adjusted(0, 0, -1, -1), 10, 10)

        w, h = rect.width(), rect.height()
        if not self._candles:
            painter.setPen(MUTED)
            painter.drawText(rect, Qt.AlignCenter, self._empty_text)
            painter.end()
            return

        left, right, top, bottom = 12, 74, 32, 24
        plot_w = max(10, w - left - right)
        price_top = top
        vol_h = max(28, int((h - top - bottom) * 0.18))
        price_bottom = h - bottom - vol_h - 10
        vol_top = price_bottom + 8
        vol_bottom = h - bottom

        lo = min(c.low for c in self._candles)
        hi = max(c.high for c in self._candles)
        for values in self._overlays.values():
            for v in values:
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

        # --- title ------------------------------------------------------ #
        painter.setPen(TEXT)
        title_font = QFont(self.font())
        title_font.setBold(True)
        title_font.setPointSize(max(9, self.font().pointSize() + 1))
        painter.setFont(title_font)
        painter.drawText(QRectF(left, 6, w - left - right, 20), Qt.AlignRight | Qt.AlignVCenter, self._title)

        # --- grid and price axis --------------------------------------- #
        small = QFont(self.font())
        small.setPointSize(max(7, self.font().pointSize() - 2))
        painter.setFont(small)
        step = _nice_step(hi - lo, 5)
        tick = (int(lo / step) + 1) * step
        while tick < hi:
            y = y_of(tick)
            painter.setPen(QPen(GRID, 1, Qt.DashLine))
            painter.drawLine(QPointF(left, y), QPointF(left + plot_w, y))
            painter.setPen(MUTED)
            painter.drawText(QRectF(left + plot_w + 6, y - 9, right - 8, 18), Qt.AlignLeft | Qt.AlignVCenter, fa_number(tick, 0))
            tick += step

        # --- candles ---------------------------------------------------- #
        n = len(self._candles)
        slot = plot_w / max(1, n)
        body_w = max(1.5, slot * 0.62)
        max_vol = max((c.volume for c in self._candles), default=0.0) or 1.0
        for i, c in enumerate(self._candles):
            cx = left + slot * (i + 0.5)
            color = UP if c.close >= c.open else DOWN
            painter.setPen(QPen(color, 1))
            painter.drawLine(QPointF(cx, y_of(c.high)), QPointF(cx, y_of(c.low)))
            y_open, y_close = y_of(c.open), y_of(c.close)
            top_y, height = min(y_open, y_close), max(1.5, abs(y_close - y_open))
            painter.setBrush(color)
            painter.setPen(Qt.NoPen)
            painter.drawRect(QRectF(cx - body_w / 2, top_y, body_w, height))
            # volume bar
            vh = (c.volume / max_vol) * (vol_bottom - vol_top)
            vol_color = QColor(color)
            vol_color.setAlpha(120)
            painter.setBrush(vol_color)
            painter.drawRect(QRectF(cx - body_w / 2, vol_bottom - vh, body_w, vh))

        # --- overlays --------------------------------------------------- #
        for idx, (name, values) in enumerate(self._overlays.items()):
            color = QColor(OVERLAY_COLORS[idx % len(OVERLAY_COLORS)])
            painter.setBrush(Qt.NoBrush)
            painter.setPen(QPen(color, 1.6))
            poly = QPolygonF()
            for i in range(min(n, len(values))):
                v = values[i]
                if v is None:
                    if poly.size() >= 2:
                        painter.drawPolyline(poly)
                    poly = QPolygonF()
                    continue
                poly.append(QPointF(left + slot * (i + 0.5), y_of(v)))
            if poly.size() >= 2:
                painter.drawPolyline(poly)

        # --- time axis -------------------------------------------------- #
        painter.setPen(MUTED)
        painter.drawLine(QPointF(left, vol_bottom), QPointF(left + plot_w, vol_bottom))
        labels = min(5, n)
        for k in range(labels):
            idx = round(k * (n - 1) / max(1, labels - 1)) if labels > 1 else 0
            cx = left + slot * (idx + 0.5)
            text = fa_digits(self._candles[idx].date[2:])  # YY-MM-DD
            align = Qt.AlignCenter
            text_rect = QRectF(cx - 42, vol_bottom + 4, 84, 16)
            painter.drawText(text_rect, align, text)

        # --- legend ----------------------------------------------------- #
        lx = left
        ly = h - 6
        for idx, name in enumerate(self._overlays.keys()):
            color = QColor(OVERLAY_COLORS[idx % len(OVERLAY_COLORS)])
            painter.setPen(QPen(color, 2))
            painter.drawLine(QPointF(lx, 18), QPointF(lx + 14, 18))
            painter.setPen(TEXT)
            painter.drawText(QRectF(lx + 18, 9, 110, 18), Qt.AlignLeft | Qt.AlignVCenter, name)
            lx += 96
        painter.end()


class EquityChart(QWidget):
    """Equity curve: strategy vs buy-and-hold benchmark."""

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setMinimumHeight(230)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self._equity: list[tuple[str, float]] = []
        self._benchmark: list[tuple[str, float]] = []
        self._initial = 0.0

    def set_data(
        self,
        equity: Sequence[tuple[str, float]],
        benchmark: Sequence[tuple[str, float]],
        initial: float,
    ) -> None:
        self._equity = list(equity)
        self._benchmark = list(benchmark)
        self._initial = float(initial or 0.0)
        self.update()

    def clear(self) -> None:
        self._equity = []
        self._benchmark = []
        self.update()

    def paintEvent(self, event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing, True)
        rect = self.rect()
        painter.fillRect(rect, BG)
        painter.setPen(QPen(QColor("#232a34"), 1))
        painter.drawRoundedRect(rect.adjusted(0, 0, -1, -1), 10, 10)
        w, h = rect.width(), rect.height()

        if len(self._equity) < 2:
            painter.setPen(MUTED)
            painter.drawText(rect, Qt.AlignCenter, "برای مشاهده نمودار، بک‌تست را اجرا کنید.")
            painter.end()
            return

        left, right, top, bottom = 14, 84, 30, 24
        plot_w = max(10, w - left - right)
        plot_bottom = h - bottom
        plot_top = top
        values = [v for _, v in self._equity] + [v for _, v in self._benchmark]
        lo, hi = min(values), max(values)
        if hi <= lo:
            hi = lo + 1
        pad = (hi - lo) * 0.08
        lo -= pad
        hi += pad

        def y_of(v: float) -> float:
            return plot_bottom - (v - lo) / (hi - lo) * (plot_bottom - plot_top)

        small = QFont(self.font())
        small.setPointSize(max(7, self.font().pointSize() - 2))
        painter.setFont(small)

        step = _nice_step(hi - lo, 4)
        tick = (int(lo / step) + 1) * step
        while tick < hi:
            y = y_of(tick)
            painter.setPen(QPen(GRID, 1, Qt.DashLine))
            painter.drawLine(QPointF(left, y), QPointF(left + plot_w, y))
            painter.setPen(MUTED)
            painter.drawText(QRectF(left + plot_w + 6, y - 9, right - 8, 18), Qt.AlignLeft | Qt.AlignVCenter, _compact_number(tick))
            tick += step

        def x_of(i: int, n: int) -> float:
            return left + plot_w * (i / max(1, n - 1))

        # benchmark (dashed gray)
        painter.setBrush(Qt.NoBrush)
        painter.setPen(QPen(QColor("#8b97a8"), 1.6, Qt.DashLine))
        poly = QPolygonF([QPointF(x_of(i, len(self._benchmark)), y_of(v)) for i, (_, v) in enumerate(self._benchmark)])
        painter.drawPolyline(poly)

        # strategy (gold, filled)
        n = len(self._equity)
        pts = [QPointF(x_of(i, n), y_of(v)) for i, (_, v) in enumerate(self._equity)]
        painter.setPen(QPen(QColor("#e3b341"), 2.0))
        painter.drawPolyline(QPolygonF(pts))

        # legend
        painter.setPen(QPen(QColor("#e3b341"), 2))
        painter.drawLine(QPointF(left + 4, 15), QPointF(left + 20, 15))
        painter.setPen(TEXT)
        painter.drawText(QRectF(left + 24, 6, 90, 18), Qt.AlignLeft | Qt.AlignVCenter, "استراتژی")
        painter.setPen(QPen(QColor("#8b97a8"), 2, Qt.DashLine))
        painter.drawLine(QPointF(left + 110, 15), QPointF(left + 126, 15))
        painter.setPen(TEXT)
        painter.drawText(QRectF(left + 130, 6, 130, 18), Qt.AlignLeft | Qt.AlignVCenter, "نگه داشتن صندوق")

        # x labels: first and last date
        painter.setPen(MUTED)
        painter.drawText(QRectF(left, plot_bottom + 4, 120, 16), Qt.AlignLeft, fa_digits(self._equity[0][0]))
        painter.drawText(QRectF(left + plot_w - 120, plot_bottom + 4, 120, 16), Qt.AlignRight, fa_digits(self._equity[-1][0]))
        painter.end()
