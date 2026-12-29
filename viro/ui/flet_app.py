"""Simple Flet interface for Viro: 18-karat gold only.

The window fits completely on screen and never scrolls. It shows:

* the current price of one gram of 18-karat gold in Toman and today's change,
* a simple menu with two pages: «نمودار قیمت» (a bar chart with seven ranges:
  روزانه، ۳ روز، هفته، ماه، ۳ ماه، ۶ ماه، ۱ سال, hover tooltips with date, price
  and Toman unit, a right-side price axis with clean Persian-number ticks and
  Jalali dates under the bars) and «سیگنال‌ها» (the current scheduled signal
  with its reasons and direction forecast, plus the history of stored
  signals, newest first).

All dates in the interface are Jalali (Persian calendar) with Persian digits —
see ``viro.jalali``. The price block only shows the live TGJU price of the
latest successful fetch; on a TGJU error it shows «—» and a clear Persian
error, and the time of the last successful update. The «به‌روزرسانی» button
refreshes the price and the chart but never creates a signal on its own —
signals are only created in the three daily slots.

Signals are stored three times a day at fixed Tehran times (09:00, 14:00,
19:00) — see ``viro.scheduled_signals``. The forecast is a fixed formula on
real TGJU closes — see ``viro.forecast``.

When the window is resized, the chart, the font sizes and the number of
visible history rows adapt to the window height. A longer history is shown
with pages («جدیدتر» / «قدیمی‌تر») instead of scrolling.

The data comes from the same TGJU source and the same signal engine as before.
The fund list, bourse pulse, buying guide and detailed backtest code still
exist in the project but are not shown here.
"""

from __future__ import annotations

import asyncio
import logging
import os
import queue
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

import flet as ft

from .. import chart_data
from ..config import APP_NAME_FA, APP_TAGLINE, AppPaths, Settings
from ..data.gold18 import GOLD18_KEY
from ..data.service import MarketService
from ..jalali import (
    format_jalali_date,
    format_jalali_datetime,
    format_jalali_day_and_time,
)
from ..models import Candle, Gold18Quote
from ..simple_view import SIMPLE_ACTION_FA
from ..textfmt import fa_digits, fa_number, fa_pct

logger = logging.getLogger(__name__)

# --------------------------------------------------------------------------- #
# Theme
# --------------------------------------------------------------------------- #
FONT = "Vazirmatn"
FONT_BOLD = "VazirmatnBold"

BG = "#0b0f15"
PANEL = "#121923"
PANEL_ALT = "#17212d"
PANEL_DEEP = "#0d141c"
BORDER = "#243040"
TEXT = "#e8eef5"
MUTED = "#8b98aa"
GOLD = "#e6b450"
GREEN = "#46d17a"
RED = "#ff6b6b"
AMBER = "#e3b341"
DARK_TEXT = "#10151c"

CHIP_GREEN = "#123524"
CHIP_RED = "#3a191d"
CHIP_AMBER = "#332b16"
CHIP_MUTED = "#222e3c"

ACTION_COLORS = {"BUY": GREEN, "SELL": RED, "HOLD": AMBER}
ACTION_BACKGROUNDS = {"BUY": CHIP_GREEN, "SELL": CHIP_RED, "HOLD": CHIP_AMBER}

GOLD_BTN = ft.ButtonStyle(
    bgcolor=GOLD,
    color=DARK_TEXT,
    elevation=0,
    shape=ft.RoundedRectangleBorder(radius=10),
    padding=ft.Padding.symmetric(horizontal=14, vertical=9),
    text_style=ft.TextStyle(font_family=FONT_BOLD, size=14, color=DARK_TEXT),
)

# Menu pages: (key, Persian label). The price block stays above the menu.
PAGES = (
    ("chart", "نمودار قیمت"),
    ("signals", "سیگنال‌ها"),
)
DEFAULT_PAGE = "chart"

HISTORY_NOTE_FA = (
    "سیگنال‌ها هر روز در ۳ نوبت (۰۹:۰۰، ۱۴:۰۰، ۱۹:۰۰ به وقت تهران) ثبت می‌شوند. "
    "نتیجه گذشته تضمین آینده نیست."
)

# --------------------------------------------------------------------------- #
# Responsive layout (no scroll: everything fits the window height)
# --------------------------------------------------------------------------- #
DEFAULT_WINDOW = (1440.0, 900.0)
BASE_WINDOW_HEIGHT = 900.0
MIN_SCALE = 0.90
MAX_SCALE = 1.15
MAX_HISTORY_ROWS = 8


@dataclass(frozen=True)
class Layout:
    """Sizes derived from the window height/width."""

    width: float
    height: float
    scale: float
    font_price: float
    font_action: float
    chart_width: float
    chart_height: float
    history_rows: int
    row_height: float
    max_reasons: int
    content_height: float
    chart_estimate: float
    signals_estimate: float
    chart_plot_height: float
    chart_plot_width: float
    chart_axis_width: float


def compute_layout(width: Optional[float] = None, height: Optional[float] = None) -> Layout:
    """Compute font sizes, chart height and history page size from the window size.

    The estimates include the fixed chrome (header, price block, menu, status
    bar, padding) and the chrome of each card. Tests check that the estimated
    heights fit inside the window; the browser check verified the real render.
    """
    w = float(width or 0) or DEFAULT_WINDOW[0]
    h = float(height or 0) or DEFAULT_WINDOW[1]
    w = max(820.0, w)
    h = max(600.0, h)
    scale = max(MIN_SCALE, min(MAX_SCALE, h / BASE_WINDOW_HEIGHT))

    header_h = 62.0 * scale
    price_h = 140.0 * scale
    menu_h = 44.0 * scale
    status_h = 28.0 * scale
    content_pad = 20.0
    content_h = max(200.0, h - header_h - price_h - menu_h - status_h - content_pad)
    content_w = max(320.0, w - 36.0)

    # chart card: card padding 12*2, range header row, card spacing, box padding 8*2
    chart_chrome = 24.0 * scale + 32.0 * scale + 6.0 * scale + 16.0 * scale
    chart_h = max(180.0, content_h - chart_chrome)
    axis_w = round(104.0 * scale)
    chart_w = max(240.0, content_w - 24.0 * scale - 16.0 * scale - axis_w - 6.0 * scale)
    # inside the chart box: hover info line + plot area + x-axis date labels
    # (the 10 px safety margin keeps the date labels inside the box at any size)
    chart_plot_h = max(100.0, chart_h - 16.0 * scale - 2.0 * scale - 26.0 * scale - 10.0)

    max_reasons = 3
    # signal card: fixed chrome + action badge + 3 reason lines + 3 forecast lines + note
    signal_card_h = 250.0 * scale + 8.0
    # history card: padding, title, pager, note
    history_chrome = 86.0 * scale + 20.0
    row_h = 28.0 * scale + 4.0
    rows_space = content_h - signal_card_h - history_chrome - 12.0
    history_rows = max(1, int(rows_space // row_h))
    history_rows = min(history_rows, MAX_HISTORY_ROWS)
    signals_estimate = signal_card_h + history_chrome + history_rows * row_h + 12.0

    return Layout(
        width=w,
        height=h,
        scale=scale,
        font_price=round(46 * scale, 1),
        font_action=round(28 * scale, 1),
        chart_width=chart_w,
        chart_height=chart_h,
        history_rows=history_rows,
        row_height=row_h,
        max_reasons=max_reasons,
        content_height=content_h,
        chart_estimate=chart_chrome + chart_h,
        signals_estimate=signals_estimate,
        chart_plot_height=chart_plot_h,
        chart_plot_width=chart_w,
        chart_axis_width=axis_w,
    )


LRI = "\u2066"
PDI = "\u2069"
_BIDI_STRIP = str.maketrans("", "", "\u200e\u200f\u2066\u2067\u2068\u2069")


def _ltr(text: object) -> str:
    """Keep a number or date left-to-right inside the RTL Persian interface."""
    return f"{LRI}{text}{PDI}"


def _change_color(value: Optional[float]) -> str:
    if value is None:
        return MUTED
    if value > 0:
        return GREEN
    if value < 0:
        return RED
    return MUTED


def _format_stamp(value: str) -> str:
    """Kept for older callers; dates in the UI are formatted in Jalali."""
    if not value:
        return ""
    text = format_jalali_datetime(value) if "T" in str(value) else format_jalali_date(value)
    return _ltr(text) if text else ""


class ViroFletApp:
    """State and controls of the simple Viro window."""

    def __init__(
        self,
        service: MarketService,
        paths: AppPaths,
        settings: Settings,
        start_timers: bool = True,
    ) -> None:
        self.service = service
        self.service.settings = settings
        self.paths = paths
        self.settings = settings
        self.page: Optional[ft.Page] = None

        self.gold_quote: Optional[Gold18Quote] = None
        self.gold_candles: list[Candle] = []
        self.gold_range_key = chart_data.DEFAULT_BAR_RANGE
        self._chart_series: Optional[chart_data.BarSeries] = None
        self._hover_index: Optional[int] = None
        # True only after a successful (or confirmed fresh) TGJU fetch; on an
        # error the old stored price is never shown as today's price.
        self._price_is_live = False
        self.scheduled: list[dict] = []
        self.history_page = 0

        self._window_size = DEFAULT_WINDOW
        self.layout = compute_layout(*DEFAULT_WINDOW)
        self._chrome_texts: list[tuple[ft.Text, float]] = []

        self._refreshing = False
        self._closed = False
        self._queue: queue.Queue = queue.Queue()
        self._timers_enabled = start_timers
        self._task = None
        self._last_auto_refresh = time.monotonic()
        self._last_slot_attempt = 0.0
        self.current_page = DEFAULT_PAGE

        self._build_ui()
        self._load_gold18_view()

    # ------------------------------------------------------------------ #
    # Build UI
    # ------------------------------------------------------------------ #
    def _txt(
        self,
        value: str = "",
        size: float = 13.5,
        color: str = TEXT,
        bold: bool = False,
        track: bool = False,
        **kwargs,
    ) -> ft.Text:
        """Create a right-to-left Persian text scaled to the window height.

        ``track=True`` registers the text so its size follows later resizes.
        Card texts are rebuilt on resize instead (track stays False).
        """
        align = kwargs.pop("text_align", ft.TextAlign.RIGHT)
        text = ft.Text(
            value=value,
            size=round(size * self.layout.scale, 1),
            color=color,
            font_family=FONT_BOLD if bold else FONT,
            rtl=True,
            text_align=align,
            **kwargs,
        )
        if track:
            self._chrome_texts.append((text, size))
        return text

    def _card(self, content, title: str = "", expand: bool = False) -> ft.Container:
        s = self.layout.scale
        controls = []
        if title:
            controls.append(self._txt(title, 14, GOLD, True))
        controls.append(content)
        return ft.Container(
            expand=True if expand else None,
            bgcolor=PANEL,
            border=ft.Border.all(1, BORDER),
            border_radius=12,
            padding=12 * s,
            content=ft.Column(
                controls=controls,
                spacing=4 * s,
                rtl=True,
                expand=True,
                horizontal_alignment=ft.CrossAxisAlignment.STRETCH,
            ),
        )

    def _build_price_block(self) -> ft.Container:
        self.lbl_price = self._txt("—", 46, GOLD, True, track=True)
        self.lbl_price_unit = self._txt("تومان برای هر گرم", 15, MUTED, track=True)
        self.lbl_change = self._txt("—", 15, TEXT, True, track=True, text_align=ft.TextAlign.CENTER)
        self.change_badge = ft.Container(
            padding=ft.Padding.symmetric(horizontal=12, vertical=5),
            border_radius=10,
            bgcolor=CHIP_MUTED,
            content=self.lbl_change,
        )
        self.lbl_price_meta = self._txt("منبع: TGJU (api.tgju.org)", 12.5, MUTED, track=True)
        self.lbl_price_error = self._txt("", 13.5, AMBER, track=True)

        # A wrapping Row must not contain an expanding child (Flutter shows an
        # error box); keep this row non-wrapping and use the expander spacer.
        top_row = ft.Row(
            controls=[
                self._txt("طلای ۱۸ عیار (هر گرم)", 15, TEXT, True, track=True),
                ft.Container(expand=True),
                self.lbl_price_meta,
            ],
            rtl=True,
            spacing=10,
            vertical_alignment=ft.CrossAxisAlignment.CENTER,
        )
        price_row = ft.Row(
            controls=[self.lbl_price, self.lbl_price_unit, self.change_badge],
            rtl=True,
            wrap=True,
            spacing=14,
            run_spacing=6,
            vertical_alignment=ft.CrossAxisAlignment.CENTER,
        )
        return ft.Container(
            bgcolor=PANEL,
            border=ft.Border.all(1, GOLD),
            border_radius=12,
            padding=12,
            content=ft.Column(
                controls=[top_row, price_row, self.lbl_price_error],
                spacing=3,
                rtl=True,
                horizontal_alignment=ft.CrossAxisAlignment.STRETCH,
            ),
        )

    def _build_chart_card(self) -> ft.Container:
        s = self.layout.scale
        self.range_buttons: dict[str, tuple[ft.Container, ft.Text]] = {}
        buttons = []
        for spec in chart_data.BAR_RANGES:
            text = self._txt(spec.label_fa, 12.5, TEXT, True, text_align=ft.TextAlign.CENTER)
            button = ft.Container(
                content=text,
                padding=ft.Padding.symmetric(horizontal=11 * s, vertical=4 * s),
                border_radius=14,
                bgcolor=PANEL_ALT,
                ink=True,
                on_click=lambda e, k=spec.key: self.set_gold_range(k),
            )
            self.range_buttons[spec.key] = (button, text)
            buttons.append(button)
        # No expand=True child here: this row wraps, and Flutter cannot expand
        # inside a Wrap. That rendered an error box and hid the whole chart.
        header = ft.Row(
            controls=[
                self._txt("نمودار قیمت (تومان)", 14, GOLD, True),
                *buttons,
            ],
            rtl=True,
            wrap=True,
            spacing=6,
            run_spacing=4,
            vertical_alignment=ft.CrossAxisAlignment.CENTER,
        )
        self.lbl_chart_info = self._txt(self._chart_default_hint(), 12.5, MUTED)
        self.chart_area = ft.Container(expand=True, content=ft.Container())
        chart_box = ft.Container(
            expand=True,
            bgcolor=PANEL_DEEP,
            border=ft.Border.all(1, BORDER),
            border_radius=10,
            padding=8 * s,
            content=ft.Column(
                controls=[self.lbl_chart_info, self.chart_area],
                spacing=2 * s,
                rtl=True,
                expand=True,
                horizontal_alignment=ft.CrossAxisAlignment.STRETCH,
            ),
        )
        self._style_gold_range_buttons()
        return self._card(
            ft.Column(
                controls=[header, chart_box],
                spacing=6 * s,
                rtl=True,
                expand=True,
                horizontal_alignment=ft.CrossAxisAlignment.STRETCH,
            ),
            expand=True,
        )

    def _build_signal_card(self) -> ft.Container:
        s = self.layout.scale
        self.lbl_signal_action = self._txt("—", self.layout.font_action, TEXT, True, text_align=ft.TextAlign.CENTER)
        self.signal_badge = ft.Container(
            padding=ft.Padding.symmetric(horizontal=20 * s, vertical=6 * s),
            border_radius=10,
            bgcolor=PANEL_ALT,
            content=self.lbl_signal_action,
        )
        self.lbl_signal_slot = self._txt("", 12, MUTED)
        head = ft.Row(
            controls=[
                self._txt("سیگنال فعلی", 14, GOLD, True),
                ft.Container(expand=True),
                self.lbl_signal_slot,
            ],
            rtl=True,
            spacing=8,
            vertical_alignment=ft.CrossAxisAlignment.CENTER,
        )
        self.lbl_signal_hint = self._txt("هنوز سیگنالی ثبت نشده است.", 13.5, TEXT, True)
        self.lbl_signal_price = self._txt("", 13, GOLD, True)
        self.lbl_signal_time = self._txt("", 12, MUTED)
        info = ft.Column(
            controls=[self.lbl_signal_hint, self.lbl_signal_price, self.lbl_signal_time],
            spacing=1,
            tight=True,
            rtl=True,
            expand=True,
            horizontal_alignment=ft.CrossAxisAlignment.START,
        )
        signal_row = ft.Row(
            controls=[self.signal_badge, info],
            rtl=True,
            spacing=10 * s,
            vertical_alignment=ft.CrossAxisAlignment.CENTER,
        )
        self.lbl_reasons_title = self._txt("دلیل سیگنال", 12, MUTED)
        self.reasons_list = ft.Column(
            controls=[],
            spacing=1,
            rtl=True,
            tight=True,
            horizontal_alignment=ft.CrossAxisAlignment.STRETCH,
        )
        self.lbl_forecast = self._txt("", 13.5, TEXT, True)
        self.lbl_forecast_conf = self._txt("", 12, MUTED)
        self.lbl_forecast_basis = self._txt("", 12, MUTED)
        self.lbl_signal_note = self._txt("", 12, AMBER)
        body = ft.Column(
            controls=[
                head,
                signal_row,
                self.lbl_reasons_title,
                self.reasons_list,
                self.lbl_forecast,
                self.lbl_forecast_conf,
                self.lbl_forecast_basis,
                self.lbl_signal_note,
            ],
            spacing=2.5 * s,
            rtl=True,
            horizontal_alignment=ft.CrossAxisAlignment.STRETCH,
        )
        return self._card(body, expand=False)

    def _pager_button(self, label: str, on_click) -> ft.Container:
        s = self.layout.scale
        text = self._txt(label, 12.5, TEXT, True, text_align=ft.TextAlign.CENTER)
        return ft.Container(
            content=text,
            padding=ft.Padding.symmetric(horizontal=12 * s, vertical=5 * s),
            border_radius=12,
            bgcolor=PANEL_ALT,
            ink=True,
            on_click=on_click,
        )

    def _build_history_card(self) -> ft.Container:
        s = self.layout.scale
        self.history_list = ft.Column(
            controls=[],
            spacing=4 * s,
            rtl=True,
            tight=True,
            horizontal_alignment=ft.CrossAxisAlignment.STRETCH,
        )
        self.lbl_history_page = self._txt("", 12, MUTED, text_align=ft.TextAlign.CENTER)
        self.btn_newer = self._pager_button("جدیدتر", lambda e: self.set_history_page(self.history_page - 1))
        self.btn_older = self._pager_button("قدیمی‌تر", lambda e: self.set_history_page(self.history_page + 1))
        pager = ft.Row(
            controls=[
                self.btn_newer,
                ft.Container(expand=True),
                self.lbl_history_page,
                ft.Container(expand=True),
                self.btn_older,
            ],
            rtl=True,
            spacing=8,
            vertical_alignment=ft.CrossAxisAlignment.CENTER,
        )
        self.lbl_history_note = self._txt(HISTORY_NOTE_FA, 12, MUTED)
        content = ft.Column(
            controls=[self.history_list, pager, self.lbl_history_note],
            spacing=4 * s,
            rtl=True,
            expand=True,
            horizontal_alignment=ft.CrossAxisAlignment.STRETCH,
        )
        return self._card(content, title="تاریخچه سیگنال‌ها", expand=True)

    def _build_pages(self) -> None:
        s = self.layout.scale
        self.chart_page = ft.Column(
            controls=[self._build_chart_card()],
            spacing=0,
            rtl=True,
            expand=True,
            horizontal_alignment=ft.CrossAxisAlignment.STRETCH,
        )
        self.signals_page = ft.Column(
            controls=[self._build_signal_card(), self._build_history_card()],
            spacing=8 * s,
            rtl=True,
            expand=True,
            horizontal_alignment=ft.CrossAxisAlignment.STRETCH,
        )
        self.pages = {"chart": self.chart_page, "signals": self.signals_page}
        if hasattr(self, "main_page"):
            self.main_page.controls = [self.pages[self.current_page]]

    def _build_ui(self) -> None:
        # ---------------- header ---------------- #
        self.lbl_updated = self._txt("", 12.5, MUTED, track=True)
        brand = ft.Column(
            controls=[
                self._txt(APP_NAME_FA, 24, GOLD, True, track=True),
                self._txt(APP_TAGLINE, 12.5, MUTED, track=True),
            ],
            spacing=0,
            tight=True,
            rtl=True,
            horizontal_alignment=ft.CrossAxisAlignment.START,
        )
        self.btn_refresh = ft.FilledButton(
            content="به‌روزرسانی",
            icon=ft.Icons.REFRESH,
            style=GOLD_BTN,
            height=38,
            on_click=lambda e: self.start_refresh(force_gold=True),
        )
        header = ft.Container(
            bgcolor=PANEL,
            border=ft.Border.only(bottom=ft.BorderSide(1, BORDER)),
            padding=ft.Padding.symmetric(horizontal=20, vertical=6),
            content=ft.Row(
                controls=[brand, ft.Container(expand=True), self.lbl_updated, self.btn_refresh],
                rtl=True,
                spacing=10,
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
            ),
        )

        # ---------------- current price (always visible) ---------------- #
        self.price_block = self._build_price_block()
        price_section = ft.Container(
            padding=ft.Padding.only(left=16, right=16, top=8),
            content=self.price_block,
        )

        # ---------------- menu: chart page / signals page ---------------- #
        self.menu_buttons: dict[str, tuple[ft.Container, ft.Text]] = {}
        menu_controls = []
        for key, label in PAGES:
            text = self._txt(label, 14, TEXT, True, track=True, text_align=ft.TextAlign.CENTER)
            button = ft.Container(
                content=text,
                padding=ft.Padding.symmetric(horizontal=18, vertical=5),
                border_radius=16,
                bgcolor=PANEL_ALT,
                ink=True,
                on_click=lambda e, k=key: self.set_page(k),
            )
            self.menu_buttons[key] = (button, text)
            menu_controls.append(button)
        self.menu_bar = ft.Container(
            bgcolor=PANEL,
            border=ft.Border.only(bottom=ft.BorderSide(1, BORDER)),
            padding=ft.Padding.symmetric(horizontal=20, vertical=4),
            content=ft.Row(
                controls=menu_controls,
                rtl=True,
                wrap=True,
                spacing=8,
                run_spacing=6,
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
            ),
        )

        # ---------------- page bodies (no scroll: everything must fit) ---------------- #
        self._build_pages()

        # main_page has no scroll mode on purpose: the window must never scroll.
        self.main_page = ft.Column(
            controls=[self.pages[self.current_page]],
            expand=True,
            spacing=0,
            rtl=True,
            horizontal_alignment=ft.CrossAxisAlignment.STRETCH,
        )
        self.content = ft.Container(
            expand=True,
            padding=ft.Padding.only(left=16, right=16, top=8, bottom=6),
            content=self.main_page,
        )
        self._style_menu_buttons()

        # ---------------- status bar ---------------- #
        self.status = self._txt("آماده", 12, MUTED, track=True, expand=True)
        self.progress = ft.ProgressRing(width=13, height=13, stroke_width=2, color=GOLD, visible=False)
        status_bar = ft.Container(
            bgcolor="#070b10",
            border=ft.Border.only(top=ft.BorderSide(1, BORDER)),
            padding=ft.Padding.symmetric(horizontal=20, vertical=4),
            content=ft.Row(
                controls=[self.status, self.progress],
                rtl=True,
                spacing=8,
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
            ),
        )

        self.root = ft.Container(
            expand=True,
            bgcolor=BG,
            content=ft.Column(
                controls=[header, price_section, self.menu_bar, self.content, status_bar],
                expand=True,
                spacing=0,
                rtl=True,
                horizontal_alignment=ft.CrossAxisAlignment.STRETCH,
            ),
        )

    def _style_menu_buttons(self) -> None:
        for key, (button, text) in self.menu_buttons.items():
            selected = key == self.current_page
            button.bgcolor = GOLD if selected else PANEL_ALT
            text.color = DARK_TEXT if selected else TEXT

    def set_page(self, key: str) -> None:
        """Switch between the chart page and the signals page."""
        if key not in self.pages:
            return
        self.current_page = key
        self._style_menu_buttons()
        self.main_page.controls = [self.pages[key]]
        if key == "chart":
            # Redraw the bars for the current layout when the chart becomes visible.
            self._redraw_gold_chart()
        self._update()

    def _style_gold_range_buttons(self) -> None:
        for key, (button, text) in self.range_buttons.items():
            selected = key == self.gold_range_key
            button.bgcolor = GOLD if selected else PANEL_ALT
            text.color = DARK_TEXT if selected else TEXT

    # ------------------------------------------------------------------ #
    # Responsive layout
    # ------------------------------------------------------------------ #
    def _apply_layout(self) -> None:
        """Recompute sizes from the window size and rebuild the cards."""
        self.layout = compute_layout(*self._window_size)
        for text, base in self._chrome_texts:
            text.size = round(base * self.layout.scale, 1)
        self._build_pages()
        self._render_current_signal()
        self._render_history()
        self._redraw_gold_chart()

    def _on_page_resize(self, event=None) -> None:
        width = float(getattr(event, "width", 0) or 0)
        height = float(getattr(event, "height", 0) or 0)
        if (width <= 0 or height <= 0) and self.page is not None:
            width = width or float(getattr(self.page, "width", 0) or 0)
            height = height or float(getattr(self.page, "height", 0) or 0)
        if width < 400 or height < 400:
            return
        if (width, height) == self._window_size:
            return
        self._window_size = (width, height)
        self._apply_layout()
        self._update()

    # ------------------------------------------------------------------ #
    # Page mounting
    # ------------------------------------------------------------------ #
    def build(self, page: ft.Page) -> None:
        """Configure the page and mount the application."""
        self.page = page
        page.title = f"{APP_NAME_FA} | قیمت و سیگنال طلای ۱۸ عیار"
        page.theme_mode = ft.ThemeMode.DARK
        page.rtl = True
        page.bgcolor = BG
        page.theme = ft.Theme(
            font_family=FONT,
            color_scheme=ft.ColorScheme(
                primary=GOLD,
                on_primary=DARK_TEXT,
                secondary=GOLD,
                on_secondary=DARK_TEXT,
                surface=PANEL,
                on_surface=TEXT,
                on_surface_variant=MUTED,
                outline=BORDER,
                outline_variant=BORDER,
                error=RED,
                on_error="#ffffff",
                primary_container=PANEL_ALT,
                on_primary_container=TEXT,
                secondary_container=PANEL_ALT,
                on_secondary_container=TEXT,
            ),
        )
        page.fonts = {
            FONT: "fonts/Vazirmatn-Regular.ttf",
            FONT_BOLD: "fonts/Vazirmatn-Bold.ttf",
        }
        # Always open maximised, but keep it resizable and responsive.
        page.window.maximized = True
        page.window.width = int(DEFAULT_WINDOW[0])
        page.window.height = int(DEFAULT_WINDOW[1])
        page.window.min_width = 1000
        page.window.min_height = 680
        page.window.resizable = True
        page.window.bgcolor = BG
        # Adapt fonts, chart and history rows when the window is resized.
        page.on_resize = self._on_page_resize
        width = float(getattr(page, "width", 0) or 0)
        height = float(getattr(page, "height", 0) or 0)
        if width >= 400 and height >= 400 and (width, height) != self._window_size:
            self._window_size = (width, height)
            self._apply_layout()
        page.add(self.root)

        self._load_gold18_view()
        self._update()

        if self._timers_enabled:
            self._task = page.run_task(self._background_loop)

    def _update(self) -> None:
        if self.page is None:
            return
        try:
            self.page.update()
        except Exception:  # pragma: no cover - window closed while updating
            logger.debug("page.update failed (window closed?)", exc_info=True)

    # ------------------------------------------------------------------ #
    # Gold price, chart and signal
    # ------------------------------------------------------------------ #
    def _load_gold18_view(self) -> None:
        quote = self.service.gold18_quote()
        self.gold_quote = quote
        self._render_gold18_quote(quote)
        self._update_updated_label()

        # All stored real TGJU candles (not only one year) so the yearly bars
        # and the other ranges are built from real history.
        self.gold_candles = self.service.storage.get_candles(GOLD18_KEY)
        self.scheduled = self.service.scheduled_signals()
        self._render_current_signal()
        self._render_history()
        self._redraw_gold_chart()
        self._update()

    @staticmethod
    def _is_price_live(quote: Gold18Quote) -> bool:
        """True only when the last TGJU fetch succeeded and no error is pending."""
        return bool(quote.price > 0 and quote.fetched_at and not quote.error)

    def _render_gold18_quote(self, quote: Gold18Quote) -> None:
        live = self._is_price_live(quote)
        self._price_is_live = live
        if live:
            self.lbl_price.value = _ltr(fa_number(quote.price / 10.0))
            if quote.change_pct is not None:
                self.lbl_change.value = _ltr(fa_pct(quote.change_pct))
                self.lbl_change.color = _change_color(quote.change_pct)
                if quote.change_pct > 0:
                    self.change_badge.bgcolor = CHIP_GREEN
                elif quote.change_pct < 0:
                    self.change_badge.bgcolor = CHIP_RED
                else:
                    self.change_badge.bgcolor = CHIP_MUTED
            else:
                self.lbl_change.value = "—"
                self.lbl_change.color = MUTED
                self.change_badge.bgcolor = CHIP_MUTED
        else:
            # Never show an old stored price as today's price.
            self.lbl_price.value = "—"
            self.lbl_change.value = "—"
            self.lbl_change.color = MUTED
            self.change_badge.bgcolor = CHIP_MUTED

        meta = ["منبع: TGJU (api.tgju.org)"]
        if live and quote.date:
            meta.append(f"تاریخ قیمت: {_ltr(format_jalali_date(quote.date))}")
        self.lbl_price_meta.value = " | ".join(meta)

        if live:
            self.lbl_price_error.value = ""
        elif quote.error:
            if quote.price > 0:
                self.lbl_price_error.value = (
                    f"دریافت قیمت لحظه‌ای TGJU ناموفق بود: {quote.error} — "
                    "قیمت امروز در دسترس نیست؛ قیمت قدیمی نمایش داده نمی‌شود. دکمه «به‌روزرسانی» را بزنید."
                )
            else:
                self.lbl_price_error.value = f"قیمت امروز در دسترس نیست: {quote.error}"
        else:
            self.lbl_price_error.value = (
                "قیمت امروز در دسترس نیست: هنوز دریافت موفقی از TGJU انجام نشده است؛ دکمه «به‌روزرسانی» را بزنید."
            )

    def _next_slot_hint_fa(self) -> str:
        slot = self.service.next_slot()
        return f"نوبت بعدی سیگنال: {_ltr(format_jalali_date(slot.day))} ساعت {slot.label_fa}"

    def _render_current_signal(self) -> None:
        records = self.scheduled
        hint = self._next_slot_hint_fa()
        if not records:
            self.lbl_signal_action.value = "—"
            self.lbl_signal_action.color = MUTED
            self.signal_badge.bgcolor = PANEL_ALT
            self.lbl_signal_slot.value = ""
            self.lbl_signal_hint.value = f"هنوز سیگنالی ثبت نشده است. {hint}"
            self.lbl_signal_price.value = ""
            self.lbl_signal_time.value = ""
            self.reasons_list.controls = []
            self.lbl_forecast.value = ""
            self.lbl_forecast_conf.value = ""
            self.lbl_forecast_basis.value = ""
            self.lbl_signal_note.value = ""
            return

        rec = records[0]
        action = str(rec.get("action", "HOLD"))
        self.lbl_signal_action.value = SIMPLE_ACTION_FA.get(action, "—")
        self.lbl_signal_action.color = ACTION_COLORS.get(action, TEXT)
        self.signal_badge.bgcolor = ACTION_BACKGROUNDS.get(action, PANEL_ALT)
        self.lbl_signal_slot.value = (
            f"نوبت {fa_digits(rec.get('slot', ''))} — {_ltr(format_jalali_date(str(rec.get('day', ''))))}"
        )
        self.lbl_signal_hint.value = hint

        price = float(rec.get("price") or 0.0)
        if price > 0:
            self.lbl_signal_price.value = (
                f"قیمت: {_ltr(fa_number(price / 10.0))} تومان برای هر گرم"
            )
        else:
            self.lbl_signal_price.value = ""

        parts = []
        if rec.get("data_date"):
            parts.append(f"تاریخ قیمت: {_ltr(format_jalali_date(str(rec['data_date'])))}")
        if rec.get("computed_at"):
            parts.append(f"زمان ثبت: {_ltr(format_jalali_datetime(str(rec['computed_at'])))}")
        if rec.get("catch_up"):
            parts.append("با تأخیر")
        self.lbl_signal_time.value = " | ".join(parts)

        reasons = [str(r) for r in (rec.get("reasons_fa") or [])][: self.layout.max_reasons]
        self.reasons_list.controls = [
            self._txt(f"• {text}", 13, TEXT) for text in reasons
        ]

        forecast = rec.get("forecast") or {}
        direction = str(forecast.get("direction") or "insufficient")
        self.lbl_forecast.value = str(forecast.get("message_fa") or "پیش‌بینی جهت ممکن نیست.")
        self.lbl_forecast.color = {"up": GREEN, "down": RED, "flat": AMBER}.get(direction, MUTED)
        self.lbl_forecast_conf.value = str(forecast.get("confidence_fa") or "")
        self.lbl_forecast_basis.value = str(forecast.get("basis_fa") or "")
        self.lbl_signal_note.value = str(rec.get("note_fa") or "")

    # ------------------------------------------------------------------ #
    # Signal history (newest first, paged instead of scrolling)
    # ------------------------------------------------------------------ #
    def _history_pages(self) -> int:
        size = max(1, self.layout.history_rows)
        return max(1, (len(self.scheduled) + size - 1) // size)

    def set_history_page(self, page: int) -> None:
        pages = self._history_pages()
        page = max(0, min(pages - 1, int(page)))
        if page == self.history_page:
            return
        self.history_page = page
        self._render_history()
        self._update()

    def _render_history(self) -> None:
        if not hasattr(self, "history_list"):
            return
        size = max(1, self.layout.history_rows)
        records = self.scheduled
        if not records:
            self.history_list.controls = [
                self._txt(
                    "هنوز سیگنالی ثبت نشده است. سیگنال‌ها در نوبت‌های ۰۹:۰۰، ۱۴:۰۰ و ۱۹:۰۰ به وقت تهران ثبت می‌شوند.",
                    13,
                    MUTED,
                )
            ]
            self.lbl_history_page.value = ""
            self.btn_newer.opacity = 0.35
            self.btn_older.opacity = 0.35
            return
        pages = self._history_pages()
        self.history_page = max(0, min(self.history_page, pages - 1))
        start = self.history_page * size
        items = records[start : start + size]
        self.history_list.controls = [self._history_row(rec) for rec in items]
        self.lbl_history_page.value = (
            f"صفحه {fa_digits(self.history_page + 1)} از {fa_digits(pages)}"
        )
        self.btn_newer.opacity = 1.0 if self.history_page > 0 else 0.35
        self.btn_older.opacity = 1.0 if self.history_page < pages - 1 else 0.35

    def _history_row(self, rec: dict) -> ft.Container:
        s = self.layout.scale
        action = str(rec.get("action", "HOLD"))
        if action == "BUY":
            color, background = GREEN, CHIP_GREEN
        elif action == "SELL":
            color, background = RED, CHIP_RED
        else:
            color, background = AMBER, CHIP_AMBER
        badge = ft.Container(
            padding=ft.Padding.symmetric(horizontal=9 * s, vertical=1 * s),
            border_radius=7,
            bgcolor=background,
            content=self._txt(SIMPLE_ACTION_FA.get(action, "—"), 12, color, True, text_align=ft.TextAlign.CENTER),
        )
        day = str(rec.get("day", ""))
        slot = str(rec.get("slot", ""))
        stamp = _ltr(f"{format_jalali_date(day)}، {fa_digits(slot)}")
        price = float(rec.get("price") or 0.0)
        controls: list = [
            badge,
            self._txt(stamp, 12.5, TEXT, True),
            self._txt(f"{_ltr(fa_number(price / 10.0))} تومان", 12.5, TEXT),
        ]
        if rec.get("catch_up"):
            controls.append(self._txt("با تأخیر", 12, AMBER))
        if rec.get("stale"):
            controls.append(self._txt("قیمت ذخیره‌شده", 12, AMBER))
        forecast = rec.get("forecast") or {}
        direction = str(forecast.get("direction") or "insufficient")
        pct = forecast.get("expected_pct")
        if direction in ("up", "down") and pct is not None:
            word = "بالا" if direction == "up" else "پایین"
            fc_text = f"{word} {_ltr(fa_pct(abs(float(pct)), 1, signed=False))}"
            fc_color = GREEN if direction == "up" else RED
        elif direction == "flat":
            fc_text, fc_color = "تقریباً ثابت", AMBER
        else:
            fc_text, fc_color = "بدون پیش‌بینی", MUTED
        controls.extend([ft.Container(expand=True), self._txt(fc_text, 12.5, fc_color, True)])
        return ft.Container(
            bgcolor=PANEL_ALT,
            border_radius=8,
            padding=ft.Padding.symmetric(horizontal=10 * s, vertical=4 * s),
            content=ft.Row(
                controls=controls,
                rtl=True,
                spacing=8,
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
            ),
        )

    # ------------------------------------------------------------------ #
    # Chart
    # ------------------------------------------------------------------ #
    def _chart_default_hint(self) -> str:
        return "برای دیدن تاریخ و قیمت هر بازه، موس را روی میله ببرید یا روی آن کلیک کنید."

    def _series(self) -> chart_data.BarSeries:
        return chart_data.aggregate_bars(self.gold_candles, self.gold_range_key)

    def set_gold_range(self, key: str) -> None:
        """Switch the bar range in one click (no scrolling needed)."""
        if key not in {spec.key for spec in chart_data.BAR_RANGES}:
            return
        self.gold_range_key = key
        self._style_gold_range_buttons()
        self._redraw_gold_chart()
        self._update()

    def _redraw_gold_chart(self) -> None:
        """Rebuild the bar chart from real TGJU candles for the chosen range."""
        if not hasattr(self, "chart_area"):
            return
        s = self.layout.scale
        series = self._series()
        self._chart_series = series
        self._hover_index = None
        empty_text = "قیمتی برای نمایش نیست. دکمه «به‌روزرسانی» را بزنید."
        note = series.note_fa if self.gold_candles else empty_text
        self.lbl_chart_info.value = note or self._chart_default_hint()
        self.lbl_chart_info.color = AMBER if note else MUTED
        if not series.ok or not series.bars:
            message = note or empty_text
            self.chart_area.content = ft.Container(
                alignment=ft.Alignment(0, 0),
                content=self._txt(message, 13, MUTED, text_align=ft.TextAlign.CENTER),
            )
            return

        bars = series.bars
        toman = [bar.close / 10.0 for bar in bars]
        low, high = min(toman), max(toman)
        ticks, step = chart_data.axis_ticks(low, high)
        plot_lo = min(ticks[0], low)
        plot_hi = max(ticks[-1], high)
        if plot_hi <= plot_lo:
            plot_hi = plot_lo + max(step, 1.0)
        span = plot_hi - plot_lo
        plot_w = float(self.layout.chart_plot_width)
        axis_w = float(self.layout.chart_axis_width)
        x_h = round(26 * s)
        axis_label_h = round(17 * s)

        def weight(value: float) -> int:
            return max(0, min(1000, int(round((value - plot_lo) / span * 1000))))

        # Grid lines at every tick. Equal flex gaps put the first/last line
        # exactly at the top/bottom of the plot, whatever the real box height is.
        grid_children: list = []
        for i in range(len(ticks)):
            grid_children.append(ft.Container(height=1, bgcolor=BORDER))
            if i < len(ticks) - 1:
                grid_children.append(ft.Container(expand=1))
        grid = ft.Container(
            left=0,
            right=0,
            top=0,
            bottom=0,
            content=ft.Column(controls=grid_children, spacing=0),
        )

        # Right-side price axis: labels follow the plot height automatically.
        axis_items: list = []
        for i, tick in enumerate(reversed(ticks)):
            axis_items.append(
                ft.Container(
                    height=axis_label_h,
                    alignment=ft.Alignment(-1, 0),
                    content=self._txt(chart_data.axis_label_fa(tick), 12, MUTED),
                )
            )
            if i < len(ticks) - 1:
                axis_items.append(ft.Container(expand=1))
        axis_col = ft.Column(
            controls=[
                ft.Container(
                    expand=True,
                    content=ft.Column(controls=axis_items, spacing=0),
                ),
                ft.Container(height=x_h),
            ],
            spacing=0,
            width=axis_w,
        )

        count = len(bars)
        gap = max(1.0, round(3.5 * s, 1)) if count <= 40 else 1.0
        bar_controls: list = []
        for index, bar in enumerate(bars):
            bar_w = max(1, weight(toman[index]))
            empty_w = max(0, 1000 - bar_w)
            inner: list = []
            if empty_w > 0:
                inner.append(ft.Container(expand=empty_w))
            inner.append(
                ft.Container(
                    expand=bar_w,
                    bgcolor=GOLD,
                    border_radius=ft.BorderRadius.only(top_left=3, top_right=3),
                )
            )
            bar_controls.append(
                ft.Container(
                    expand=True,
                    padding=ft.Padding.symmetric(horizontal=gap),
                    tooltip=ft.Tooltip(
                        message=chart_data.bar_tooltip_fa(bar),
                        padding=10,
                        wait_duration=100,
                        show_duration=30000,
                        bgcolor=PANEL,
                        text_style=ft.TextStyle(font_family=FONT, size=13, color=TEXT),
                    ),
                    on_hover=lambda e, idx=index: self._on_bar_hover(e, idx),
                    on_click=lambda e, idx=index: self._show_bar_info(idx),
                    content=ft.Column(controls=inner, spacing=0),
                )
            )
        bars_row = ft.Row(
            controls=bar_controls,
            rtl=False,
            spacing=2,
            left=0,
            right=0,
            top=0,
            bottom=0,
            vertical_alignment=ft.CrossAxisAlignment.STRETCH,
        )
        plot = ft.Stack(controls=[grid, bars_row], expand=True)

        # Jalali date labels under the bars (only every k-th bar, always the last).
        max_labels = max(2, int(plot_w // max(1.0, 92.0 * s)))
        labeled = set(chart_data.label_indices(count, max_labels))
        label_cells: list = []
        for index, bar in enumerate(bars):
            value = format_jalali_date(bar.end_date) if index in labeled else ""
            label_cells.append(
                ft.Container(
                    expand=True,
                    alignment=ft.Alignment(0, 1),
                    content=self._txt(
                        value,
                        12,
                        MUTED,
                        text_align=ft.TextAlign.CENTER,
                        no_wrap=True,
                        max_lines=1,
                        overflow=ft.TextOverflow.VISIBLE,
                    ),
                )
            )
        labels_row = ft.Row(
            controls=label_cells,
            rtl=False,
            spacing=2,
            height=x_h,
            vertical_alignment=ft.CrossAxisAlignment.START,
        )
        plot_col = ft.Column(
            controls=[plot, labels_row],
            spacing=0,
            expand=True,
            tight=False,
            horizontal_alignment=ft.CrossAxisAlignment.STRETCH,
        )
        # rtl Row: first child (axis) is on the right side of the plot.
        chart_row = ft.Row(
            controls=[axis_col, plot_col],
            rtl=True,
            spacing=6 * s,
            vertical_alignment=ft.CrossAxisAlignment.STRETCH,
            expand=True,
            data={
                "bars": count,
                "step_toman": step,
                "ticks": list(ticks),
                "plot_lo": plot_lo,
                "plot_hi": plot_hi,
            },
        )
        self.chart_area.content = chart_row

    def _on_bar_hover(self, event, index: int) -> None:
        """Hovering a bar shows its date, price and Toman unit in the chart."""
        data = str(getattr(event, "data", "") or "").strip().lower()
        if data == "false":
            self._reset_chart_info()
        else:
            self._show_bar_info(index)

    def _show_bar_info(self, index: int) -> None:
        series = self._chart_series
        if series is None or not (0 <= index < len(series.bars)):
            return
        self._hover_index = index
        self.lbl_chart_info.value = chart_data.bar_info_fa(series.bars[index])
        self.lbl_chart_info.color = GOLD
        self._update()

    def _reset_chart_info(self) -> None:
        self._hover_index = None
        series = self._chart_series
        if series is None:
            return
        note = series.note_fa if self.gold_candles else ""
        self.lbl_chart_info.value = note or self._chart_default_hint()
        self.lbl_chart_info.color = AMBER if note else MUTED
        self._update()

    # ------------------------------------------------------------------ #
    # Header / status
    # ------------------------------------------------------------------ #
    def _update_updated_label(self) -> None:
        fetched = self.service.storage.get_meta("gold18_fetched_at", "")
        if fetched:
            self.lbl_updated.value = (
                f"آخرین به‌روزرسانی موفق TGJU: {_ltr(format_jalali_datetime(fetched))}"
            )
        else:
            self.lbl_updated.value = "هنوز به‌روزرسانی موفقی انجام نشده"

    # ------------------------------------------------------------------ #
    # Background loop
    # ------------------------------------------------------------------ #
    async def _startup_refresh(self) -> None:
        await asyncio.sleep(0.3)
        if not self._closed:
            # Startup may fill the open daily signal slot (three fixed slots a day).
            self.start_refresh(force_gold=False, create_signal=True)

    async def _background_loop(self) -> None:
        while not self._closed:
            try:
                now = time.monotonic()
                changed = self._drain_refresh_queue()
                if not self._refreshing:
                    if self.service.has_pending_slot():
                        # A fixed signal time slot (09:00/14:00/19:00 Tehran) is open
                        # and has no signal yet: fetch TGJU and record it once. Retry
                        # at most once a minute when TGJU is unreachable.
                        if now - self._last_slot_attempt >= 60:
                            self._last_slot_attempt = now
                            self.start_refresh(force_gold=True, create_signal=True)
                    elif self.settings.auto_refresh:
                        interval = max(15, int(self.settings.refresh_interval_sec))
                        if now - self._last_auto_refresh >= interval:
                            self._last_auto_refresh = now
                            self.start_refresh(force_gold=False)
                if changed:
                    self._update()
            except Exception:  # pragma: no cover - keep the window alive
                logger.exception("خطا در حلقه پس‌زمینه")
            await asyncio.sleep(0.15)

    def close(self) -> None:
        self._closed = True

    # ------------------------------------------------------------------ #
    # Refresh in a background thread (TGJU only)
    # ------------------------------------------------------------------ #
    def start_refresh(self, force_gold: bool = True, create_signal: bool = False) -> None:
        """Fetch live TGJU price in a background thread.

        The «به‌روزرسانی» button and automatic refreshes call this with
        ``create_signal=False``: they refresh the price and the chart and never
        create a signal. Only the daily slot logic (startup catch-up and the
        pending-slot check of the background loop) passes ``create_signal=True``.
        """
        if self._refreshing:
            return
        self._refreshing = True
        self.btn_refresh.content = "در حال به‌روزرسانی…"
        self.btn_refresh.disabled = True
        self.progress.visible = True
        self.status.value = "در حال دریافت قیمت از TGJU…"
        self._queue = queue.Queue()
        thread = threading.Thread(
            target=self._refresh_worker,
            args=(force_gold, create_signal),
            daemon=True,
        )
        thread.start()
        self._update()

    def _refresh_worker(self, force_gold: bool = True, create_signal: bool = False) -> None:
        try:
            if create_signal:
                scheduled = self.service.run_scheduled_signal()
                summary = scheduled.get("summary")
                if not scheduled.get("fetched") or summary is None:
                    summary = self.service.sync_gold18(force=force_gold)
                if scheduled.get("created"):
                    summary["slot_created"] = scheduled.get("record") or {}
                elif scheduled.get("reason") == "no_data":
                    summary["slot_error"] = scheduled.get("error") or "سیگنال این نوبت ثبت نشد."
            else:
                # Plain refresh: live TGJU price and chart only, no new signal.
                summary = self.service.sync_gold18(force=force_gold)
        except Exception as exc:  # keep the window alive on unexpected errors
            summary = {
                "ok": False,
                "skipped": False,
                "error": f"{type(exc).__name__}: {exc}",
                "price": 0.0,
            }
        self._queue.put(("done", summary))

    def _drain_refresh_queue(self) -> bool:
        changed = False
        while True:
            try:
                message = self._queue.get_nowait()
            except queue.Empty:
                break
            changed = True
            if message[0] == "done":
                self._finish_refresh()
                summary = message[1] or {}
                self._apply_refresh_summary(summary)
                self._load_gold18_view()
            elif message[0] == "error":
                self._finish_refresh()
                self.status.value = str(message[1])
        if changed:
            self._update()
        return changed

    def _apply_refresh_summary(self, summary: dict) -> None:
        record = summary.get("slot_created")
        if record:
            action = str(record.get("action", "HOLD"))
            self.status.value = (
                f"سیگنال نوبت {fa_digits(record.get('slot', ''))} ثبت شد: "
                f"{SIMPLE_ACTION_FA.get(action, '')}."
            )
            if summary.get("error"):
                self.status.value += " قیمت لحظه‌ای TGJU دریافت نشد؛ آخرین قیمت ذخیره‌شده استفاده شد."
            return
        if summary.get("error"):
            self.status.value = f"دریافت قیمت از TGJU ناموفق بود: {summary['error']}"
        elif summary.get("slot_error"):
            self.status.value = f"سیگنال این نوبت ثبت نشد: {summary['slot_error']}"
        elif summary.get("skipped"):
            self.status.value = "قیمت تازه بود؛ دوباره دریافت نشد."
        elif summary.get("ok"):
            self.status.value = "قیمت طلای ۱۸ عیار از TGJU به‌روز شد."
        else:
            self.status.value = "به‌روزرسانی انجام نشد."

    def _finish_refresh(self) -> None:
        self._refreshing = False
        self.btn_refresh.content = "به‌روزرسانی"
        self.btn_refresh.disabled = False
        self.progress.visible = False


def run(
    service: MarketService,
    paths: AppPaths,
    settings: Settings,
    auto_refresh: bool = True,
    start_timers: bool = True,
) -> int:
    """Start the Flet desktop application (or the Flet web server when VIRO_FLET_VIEW=web)."""

    def main(page: ft.Page) -> None:
        app = ViroFletApp(service, paths, settings, start_timers=start_timers)
        app.build(page)
        if auto_refresh:
            page.run_task(app._startup_refresh)

    view = (
        ft.AppView.WEB_BROWSER
        if os.environ.get("VIRO_FLET_VIEW", "").strip().lower() == "web"
        else ft.AppView.FLET_APP
    )
    assets_dir = str(Path(__file__).resolve().parent.parent / "resources")
    port_text = os.environ.get("VIRO_FLET_PORT", "").strip()
    port = int(port_text) if port_text.isdigit() else 0
    ft.run(main, name="Viro", assets_dir=assets_dir, view=view, port=port)
    return 0
