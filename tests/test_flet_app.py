"""Tests for the simple Flet interface (18-karat gold only).

Flet controls are plain Python objects, so the UI logic is tested without a
display and without opening a real window. Real browser rendering was checked
separately (see docs/TESTING.md).
"""

from __future__ import annotations

import asyncio
import queue
import time
from datetime import datetime
from unittest.mock import patch

import flet as ft
from conftest import candles_from_closes, zigzag_closes
from viro import chart_data
from viro.config import AppPaths, Settings
from viro.data.gold18 import GOLD18_KEY, Gold18Error
from viro.data.service import MarketService
from viro.data.storage import Storage
from viro.jalali import format_jalali_date, format_jalali_datetime
from viro.market_hours import TEHRAN_TZ
from viro.simple_view import SIMPLE_ACTION_FA
from viro.textfmt import fa_digits, fa_number, fa_pct
from viro.ui import flet_app

ASCII_DIGITS = set("0123456789")
JALALI_MONTHS = (
    "فروردین", "اردیبهشت", "خرداد", "تیر", "مرداد", "شهریور",
    "مهر", "آبان", "آذر", "دی", "بهمن", "اسفند",
)

# Words that must not appear in the simple interface. Technical names that
# the reasons use on purpose (RSI, SMA, EMA, MACD, ...) are allowed now.
FORBIDDEN_WORDS = (
    "صندوق",
    "بورس",
    "TSETMC",
    "بک‌تست",
    "کجا بخریم",
    "نبض",
    "تضمین سود",
    "سود تضمین",
    "قطعاً",
)


class FakeClient:
    """The simple window does not use TSETMC at all."""

    def ping(self):
        return False


class FakeGoldClient:
    def __init__(self, bars=None, fail=None):
        self.bars = (
            bars
            if bars is not None
            else candles_from_closes(zigzag_closes(320, base=20_000_000.0))
        )
        self.fail = fail
        self.calls = 0

    def fetch_daily(self):
        self.calls += 1
        if self.fail is not None:
            raise self.fail
        return list(self.bars)


class FakeWindow:
    def __init__(self):
        self.maximized = False
        self.width = None
        self.height = None
        self.min_width = None
        self.min_height = None
        self.resizable = None
        self.bgcolor = None


class FakePage:
    def __init__(self):
        self.window = FakeWindow()
        self.updated = 0
        self.tasks = []
        self.title = ""
        self.theme_mode = None
        self.rtl = False
        self.bgcolor = None
        self.theme = None
        self.fonts = None
        self.controls = []
        self.on_resize = None

    def update(self, *controls):
        self.updated += 1

    def add(self, *controls):
        self.controls.extend(controls)

    def run_task(self, handler, *args, **kwargs):
        self.tasks.append(handler)
        return None


def tehran(y, m, d, h, mi=0):
    return datetime(y, m, d, h, mi, tzinfo=TEHRAN_TZ)


def make_app(tmp_path, gold_client=None, start_timers=False):
    paths = AppPaths.create(tmp_path / "data")
    settings = Settings().sanitize()
    settings.auto_refresh = False
    service = MarketService(
        FakeClient(),
        Storage(paths.db_path),
        settings,
        gold_client=gold_client or FakeGoldClient(),
    )
    app = flet_app.ViroFletApp(service, paths, settings, start_timers=start_timers)
    return app, service, paths


def add_slots(app, service, *moments):
    """Create scheduled signals at the given Tehran datetimes and reload the view."""
    for moment in moments:
        service.run_scheduled_signal(now=moment)
    app._load_gold18_view()


def collect_values(control):
    out = []
    value = getattr(control, "value", None)
    if isinstance(value, str):
        out.append(value)
    content = getattr(control, "content", None)
    if content is not None and not isinstance(content, (str, int, float)):
        out.extend(collect_values(content))
    for child in getattr(control, "controls", None) or []:
        out.extend(collect_values(child))
    return out


def plain(texts) -> str:
    return "\n".join(texts).translate(flet_app._BIDI_STRIP)


def _ltr_clean(text: str) -> str:
    return str(text).translate(flet_app._BIDI_STRIP)


def walk_controls(control, seen=None):
    if seen is None:
        seen = set()
    if control is None or isinstance(control, (str, int, float)) or id(control) in seen:
        return
    seen.add(id(control))
    yield control
    for child in getattr(control, "controls", None) or []:
        yield from walk_controls(child, seen)
    content = getattr(control, "content", None)
    if content is not None and not isinstance(content, (str, int, float)):
        yield from walk_controls(content, seen)


def chart_tooltips(app):
    """Tooltip messages of the chart bars (in order)."""
    out = []
    for control in walk_controls(app.chart_area):
        tip = getattr(control, "tooltip", None)
        if isinstance(tip, ft.Tooltip):
            out.append(tip.message)
    return out


# --------------------------------------------------------------------- #
# Price chart shapes (pure)
# --------------------------------------------------------------------- #
# --------------------------------------------------------------------- #
# Layout: fits the window, never scrolls
# --------------------------------------------------------------------- #
def test_layout_fits_window_without_scroll_at_many_sizes():
    sizes = [(1000, 680), (1280, 720), (1366, 768), (1440, 900), (1920, 1080), (2560, 1440)]
    for width, height in sizes:
        layout = flet_app.compute_layout(width, height)
        assert layout.chart_height >= 180
        assert layout.chart_estimate <= height, (width, height)
        assert layout.signals_estimate <= height, (width, height)
        assert layout.signals_estimate <= layout.content_height + 80
        assert layout.history_rows >= 1
        assert layout.max_reasons == 3
        assert flet_app.MIN_SCALE <= layout.scale <= flet_app.MAX_SCALE
        assert layout.chart_width >= 320
        assert layout.chart_plot_height >= 100
        assert layout.chart_plot_width >= 240
        assert layout.chart_axis_width >= 60
    # bigger window -> bigger fonts and more visible rows
    small = flet_app.compute_layout(1000, 680)
    large = flet_app.compute_layout(1920, 1080)
    assert small.scale == flet_app.MIN_SCALE
    assert large.scale == flet_app.MAX_SCALE
    assert small.font_price < large.font_price
    assert small.history_rows < large.history_rows
    assert small.chart_height < large.chart_height


def test_fonts_are_large_enough_to_read_on_small_and_default_windows(tmp_path):
    app, service, _paths = make_app(tmp_path)
    service.sync_gold18(force=True)
    add_slots(app, service, tehran(2026, 12, 27, 14))
    page = FakePage()
    app.build(page)
    for width, height, floor in ((1000, 680, 10.5), (1440, 900, 12.0)):
        app._on_page_resize(type("E", (), {"width": width, "height": height})())
        sizes = []
        for root in (app.root, app.chart_page, app.signals_page):
            for control in walk_controls(root):
                if isinstance(control, ft.Text) and control.value:
                    assert control.size >= floor, (width, height, control.value, control.size)
                    sizes.append(control.size)
        assert sizes
        for control in walk_controls(app.chart_area):
            tip = getattr(control, "tooltip", None)
            if isinstance(tip, ft.Tooltip):
                assert tip.text_style.size >= 12
                break
        else:  # pragma: no cover - chart always has bars here
            raise AssertionError("chart tooltip not found")


def test_no_control_in_the_tree_scrolls(tmp_path):
    app, service, _paths = make_app(tmp_path)
    service.sync_gold18(force=True)
    add_slots(app, service, tehran(2026, 12, 27, 9), tehran(2026, 12, 27, 14))

    for root in (app.root, app.chart_page, app.signals_page):
        for control in walk_controls(root):
            assert not isinstance(control, ft.ListView)
            scroll = getattr(control, "scroll", None)
            assert not scroll, f"{type(control).__name__} has scroll={scroll!r}"
    assert app.main_page.scroll is None
    assert app.content.content is app.main_page


# --------------------------------------------------------------------- #
# Build, menu and pages
# --------------------------------------------------------------------- #
def test_app_builds_menu_pages_and_maximises_window(tmp_path):
    app, *_ = make_app(tmp_path)
    page = FakePage()
    app.build(page)

    assert page.window.maximized is True
    assert page.window.resizable is True
    assert page.window.min_width == 1000
    assert page.window.min_height == 680
    assert page.rtl is True
    assert "ویرو" in page.title and "۱۸ عیار" in page.title
    assert "Vazirmatn" in page.fonts
    assert page.controls  # root mounted
    assert page.tasks == []  # timers disabled in this test
    assert page.on_resize == app._on_page_resize

    assert list(app.menu_buttons) == ["chart", "signals"]
    assert app.menu_buttons["chart"][1].value == "نمودار قیمت"
    assert app.menu_buttons["signals"][1].value == "سیگنال‌ها"
    assert app.current_page == "chart"
    assert app.menu_buttons["chart"][0].bgcolor == flet_app.GOLD
    assert app.menu_buttons["signals"][0].bgcolor == flet_app.PANEL_ALT
    assert app.main_page.controls == [app.chart_page]
    assert app.content.content is app.main_page
    root_controls = app.root.content.controls
    assert root_controls[1].content is app.price_block
    assert root_controls[2] is app.menu_bar
    assert root_controls[3] is app.content

    for attr in (
        "nav_buttons",
        "fund_list",
        "pulse_values",
        "buy_channels_list",
        "gold_reasons_list",
        "backtest_page",
        "settings_page",
        "lbl_gold_score",
        "lbl_gold_conf",
        "lbl_gold_levels",
        "lbl_badge",
    ):
        assert not hasattr(app, attr), attr


def test_build_with_timers_registers_background_task(tmp_path):
    app, *_ = make_app(tmp_path, start_timers=True)
    page = FakePage()
    app.build(page)
    assert page.tasks == [app._background_loop]


def test_page_shows_chart_signal_reasons_forecast_and_history(tmp_path):
    app, service, _paths = make_app(tmp_path)
    service.sync_gold18(force=True)
    add_slots(app, service, tehran(2026, 12, 27, 14))

    assert app.main_page.scroll is None
    assert app.main_page.controls == [app.chart_page]
    assert len(app.chart_page.controls) == 1  # the chart card only
    assert len(app.signals_page.controls) == 2  # current signal + history

    price_text = plain(collect_values(app.price_block))
    menu_text = plain(collect_values(app.menu_bar))
    chart_text = plain(collect_values(app.chart_page))
    signals_text = plain(collect_values(app.signals_page))
    assert "طلای ۱۸ عیار" in price_text
    for heading in (
        "نمودار قیمت (تومان)", "روزانه", "۳ روز", "هفته", "ماه", "۳ ماه", "۶ ماه", "۱ سال",
    ):
        assert heading in chart_text
    # all dates on the chart are Jalali, no Gregorian year leaks in
    assert any(month in chart_text for month in JALALI_MONTHS)
    assert "2025" not in chart_text and "2026" not in chart_text
    for heading in ("سیگنال فعلی", "دلیل سیگنال", "تاریخچه سیگنال‌ها", "پیش‌بینی", "سطح اطمینان"):
        assert heading in signals_text
    for heading in ("نمودار قیمت", "سیگنال‌ها"):
        assert heading in menu_text
    assert "سیگنال فعلی" not in chart_text
    assert "تاریخچه سیگنال‌ها" not in chart_text
    assert "نمودار قیمت (تومان)" not in signals_text
    for word in FORBIDDEN_WORDS:
        for text in (price_text, menu_text, chart_text, signals_text):
            assert word not in text, word
    assert "تاریخچه" in plain(collect_values(app.history_list)) or app.history_list.controls


def test_menu_switches_between_chart_and_signals_pages(tmp_path):
    app, service, _paths = make_app(tmp_path)
    service.sync_gold18(force=True)
    add_slots(app, service, tehran(2026, 12, 27, 9))

    assert app.current_page == "chart"
    assert app.main_page.controls == [app.chart_page]
    assert app.chart_area.content.data["bars"] >= 2
    assert app.history_list.controls

    app.set_page("signals")
    assert app.current_page == "signals"
    assert app.main_page.controls == [app.signals_page]
    assert app.menu_buttons["signals"][0].bgcolor == flet_app.GOLD
    assert app.menu_buttons["signals"][1].color == flet_app.DARK_TEXT
    assert app.menu_buttons["chart"][0].bgcolor == flet_app.PANEL_ALT
    assert app.menu_buttons["chart"][1].color == flet_app.TEXT
    assert app.history_list.controls

    app.set_page("chart")
    assert app.current_page == "chart"
    assert app.main_page.controls == [app.chart_page]
    assert app.menu_buttons["chart"][0].bgcolor == flet_app.GOLD
    assert app.chart_area.content.data["bars"] >= 2
    assert chart_tooltips(app)

    current = app.main_page.controls
    app.set_page("unknown")
    assert app.current_page == "chart"
    assert app.main_page.controls is current


def test_no_wrapping_row_has_an_expanding_child(tmp_path):
    """Regression: Flutter cannot expand inside a Wrap; it shows an error box."""
    app, service, _paths = make_app(tmp_path)
    service.sync_gold18(force=True)
    add_slots(app, service, tehran(2026, 12, 27, 9))

    wrapped = []
    for root in (app.root, app.chart_page, app.signals_page):
        for control in walk_controls(root):
            if isinstance(control, ft.Row) and control.wrap:
                wrapped.append(control)
    assert wrapped  # range buttons, price row, menu
    for row in wrapped:
        for child in row.controls:
            assert not getattr(child, "expand", None), (
                "expanding child inside a wrapping Row breaks the layout"
            )


def test_initial_empty_state_guides_user(tmp_path):
    app, *_ = make_app(tmp_path)
    assert app.lbl_price.value == "—"
    assert app.lbl_change.value == "—"
    assert "TGJU (api.tgju.org)" in app.lbl_price_meta.value
    assert "در دسترس نیست" in app.lbl_price_error.value
    assert "به‌روزرسانی" in app.lbl_price_error.value
    assert app.lbl_signal_action.value == "—"
    assert "هنوز سیگنالی ثبت نشده" in app.lbl_signal_hint.value
    assert "نوبت بعدی سیگنال" in app.lbl_signal_hint.value
    assert app.lbl_signal_price.value == ""
    assert app.lbl_signal_time.value == ""
    assert app.reasons_list.controls == []
    assert app.lbl_forecast.value == ""
    chart_text = plain(collect_values(app.chart_area))
    assert "به‌روزرسانی" in chart_text
    assert app._price_is_live is False
    history_text = plain(collect_values(app.history_list))
    assert "هنوز سیگنالی ثبت نشده" in history_text
    assert app.lbl_updated.value.startswith("هنوز به‌روزرسانی")


# --------------------------------------------------------------------- #
# Price, chart and signal
# --------------------------------------------------------------------- #
def test_gold_price_change_chart_and_signal_render(tmp_path):
    app, service, _paths = make_app(tmp_path)
    summary = service.sync_gold18(force=True)
    assert summary["ok"] is True
    add_slots(app, service, tehran(2026, 12, 27, 14, 0), tehran(2026, 12, 27, 14, 1))

    quote = service.gold18_quote()
    strip = flet_app._BIDI_STRIP
    assert quote.price == service.storage.get_candles(GOLD18_KEY, 1)[0].close
    assert app.lbl_price.value.translate(strip) == fa_number(quote.price / 10.0)
    assert "تومان" in app.lbl_price_unit.value
    assert app.lbl_change.value.translate(strip) == fa_pct(quote.change_pct)
    assert app.lbl_change.color in {flet_app.GREEN, flet_app.RED}
    meta = app.lbl_price_meta.value.translate(strip)
    assert "TGJU (api.tgju.org)" in meta
    assert _ltr_clean(format_jalali_date(quote.date)) in _ltr_clean(meta)
    assert not (set(meta) & ASCII_DIGITS)
    assert app.lbl_price_error.value == ""
    assert _ltr_clean(format_jalali_datetime(quote.fetched_at)) in _ltr_clean(app.lbl_updated.value)
    assert "آخرین به‌روزرسانی موفق TGJU" in app.lbl_updated.value

    assert app._chart_series is not None and app._chart_series.ok
    tooltips = chart_tooltips(app)
    assert len(tooltips) == len(app._chart_series.bars)
    assert all("قیمت:" in t and "تومان" in t for t in tooltips)

    rec = app.scheduled[0]
    action = rec["action"]
    assert app.lbl_signal_action.value == SIMPLE_ACTION_FA[action]
    assert app.lbl_signal_action.value in {"بخر", "بفروش", "نگه دار"}
    assert app.lbl_signal_action.color == flet_app.ACTION_COLORS[action]
    assert app.signal_badge.bgcolor == flet_app.ACTION_BACKGROUNDS[action]
    assert "نوبت ۱۴:۰۰" in app.lbl_signal_slot.value.translate(strip)
    assert "۶ دی ۱۴۰۵" in app.lbl_signal_slot.value.translate(strip)
    assert "نوبت بعدی سیگنال" in app.lbl_signal_hint.value

    reason_texts = [c.value for c in app.reasons_list.controls]
    assert 1 <= len(reason_texts) <= 3
    assert all(t.startswith("• ") for t in reason_texts)
    joined = plain(reason_texts)
    assert any(token in joined for token in ("RSI", "EMA", "SMA", "MACD", "روند ۲۰روزه", "بولینگر"))
    for word in FORBIDDEN_WORDS:
        assert word not in joined

    price_line = app.lbl_signal_price.value.translate(strip)
    assert fa_number(rec["price"] / 10.0) in price_line
    assert "تومان" in price_line
    when = app.lbl_signal_time.value.translate(strip)
    assert "تاریخ قیمت" in when and format_jalali_date(rec["data_date"]) in when
    assert "زمان ثبت" in when and "۶ دی ۱۴۰۵، ۱۴:۰۰" in when
    assert "2026" not in when

    forecast = rec["forecast"]
    assert app.lbl_forecast.value == forecast["message_fa"]
    assert app.lbl_forecast.color == {
        "up": flet_app.GREEN,
        "down": flet_app.RED,
        "flat": flet_app.AMBER,
    }.get(forecast["direction"], flet_app.MUTED)
    assert "سطح اطمینان" in app.lbl_forecast_conf.value
    assert "تضمین" in app.lbl_forecast_conf.value  # the "not a guarantee" sentence
    assert app.lbl_forecast_basis.value.startswith("فرمول:")
    assert app.lbl_signal_note.value == ""


def test_signal_action_labels_and_forecast_colors_are_mapped(tmp_path):
    app, service, _paths = make_app(tmp_path)
    service.sync_gold18(force=True)
    add_slots(app, service, tehran(2026, 12, 27, 9))
    base = dict(app.scheduled[0])
    cases = (
        ("BUY", "بخر", flet_app.GREEN, flet_app.CHIP_GREEN, "up", flet_app.GREEN),
        ("SELL", "بفروش", flet_app.RED, flet_app.CHIP_RED, "down", flet_app.RED),
        ("HOLD", "نگه دار", flet_app.AMBER, flet_app.CHIP_AMBER, "flat", flet_app.AMBER),
        ("HOLD", "نگه دار", flet_app.AMBER, flet_app.CHIP_AMBER, "insufficient", flet_app.MUTED),
    )
    for action, label, color, background, direction, fc_color in cases:
        forecast = dict(base["forecast"])
        forecast["direction"] = direction
        if direction == "insufficient":
            forecast["message_fa"] = "پیش‌بینی جهت ممکن نیست: داده کافی نیست."
            forecast["expected_pct"] = None
            forecast["confidence_fa"] = ""
        rec = dict(base, action=action, forecast=forecast)
        app.scheduled = [rec]
        app._render_current_signal()
        assert app.lbl_signal_action.value == label
        assert app.lbl_signal_action.color == color
        assert app.signal_badge.bgcolor == background
        assert app.lbl_forecast.color == fc_color


def test_chart_range_buttons_switch_in_one_click_and_are_honest(tmp_path):
    app, service, _paths = make_app(tmp_path)
    service.sync_gold18(force=True)
    app._load_gold18_view()

    labels = [text.value for _button, text in (app.range_buttons[spec.key] for spec in chart_data.BAR_RANGES)]
    assert labels == ["روزانه", "۳ روز", "هفته", "ماه", "۳ ماه", "۶ ماه", "۱ سال"]
    assert app.gold_range_key == chart_data.DEFAULT_BAR_RANGE
    assert app.range_buttons[app.gold_range_key][0].bgcolor == flet_app.GOLD

    seen = {}
    for spec in chart_data.BAR_RANGES:
        app.set_gold_range(spec.key)
        assert app.gold_range_key == spec.key
        assert app.range_buttons[spec.key][0].bgcolor == flet_app.GOLD
        assert app.range_buttons[spec.key][1].color == flet_app.DARK_TEXT
        for other, (button, _text) in app.range_buttons.items():
            if other != spec.key:
                assert button.bgcolor == flet_app.PANEL_ALT
        series = app._chart_series
        assert series.range_key == spec.key
        assert series.label_fa == spec.label_fa
        expected = chart_data.aggregate_bars(app.gold_candles, spec.key)
        assert [b.close for b in series.bars] == [b.close for b in expected.bars]
        seen[spec.key] = (len(series.bars), series.ok, series.note_fa)
        if series.ok:
            assert len(chart_tooltips(app)) == len(series.bars)
            assert app.chart_area.content.data["bars"] == len(series.bars)
        else:
            assert "داده کافی برای بازه" in plain(collect_values(app.chart_area))
            assert "داده کافی" in app.lbl_chart_info.value

    # 320 synthetic days: daily has all 30 bars; long ranges say honestly what is missing
    assert seen["daily"] == (30, True, "")
    assert seen["3d"][0] == 30 and seen["3d"][1] is True
    assert seen["week"][1] is True and seen["week"][0] == 26
    assert seen["month"][1] is True and "تاریخچه کوتاه‌تر" in seen["month"][2]
    # the yearly range honestly says that the history is shorter than 12 years
    assert (not seen["year"][1]) or "تاریخچه کوتاه‌تر" in seen["year"][2]

    before = app.chart_area.content
    app.set_gold_range("unknown")  # unknown range is ignored
    assert app.chart_area.content is before
    assert app.gold_range_key == "year"


def test_bar_chart_has_bars_tooltips_right_axis_and_jalali_labels(tmp_path):
    bars = candles_from_closes(zigzag_closes(900, base=24_000_000.0))
    app, service, _paths = make_app(tmp_path, gold_client=FakeGoldClient(bars=bars))
    service.sync_gold18(force=True)
    app._load_gold18_view()
    app.set_gold_range("month")

    series = app._chart_series
    assert series.ok and len(series.bars) == 24 and series.note_fa == ""
    chart_row = app.chart_area.content   # Row(rtl=True): [axis_col, plot_col]
    assert isinstance(chart_row, ft.Row) and chart_row.rtl is True
    axis_col, plot_col = chart_row.controls  # first child of an RTL row = right side
    assert isinstance(axis_col, ft.Column)
    assert axis_col.width == app.layout.chart_axis_width
    plot_col_tower = plot_col.controls
    plot_stack, labels_row = plot_col_tower[0], plot_col_tower[1]
    assert isinstance(plot_stack, ft.Stack)

    # right axis: clean ticks with a fixed step in Toman, Persian digits
    toman = [b.close / 10.0 for b in series.bars]
    ticks, step = chart_data.axis_ticks(min(toman), max(toman))
    axis_texts = [c.value for c in walk_controls(axis_col) if isinstance(c, ft.Text)]
    assert axis_texts == [chart_data.axis_label_fa(t) for t in reversed(ticks)]
    assert len(ticks) >= 3
    assert chart_row.data["step_toman"] == step
    assert chart_row.data["ticks"] == ticks
    assert chart_row.data["plot_lo"] == min(ticks[0], min(toman))
    assert chart_row.data["plot_hi"] == max(ticks[-1], max(toman))
    for label in axis_texts:
        assert not (set(label) & ASCII_DIGITS)
    for tick, nxt in zip(ticks, ticks[1:]):
        assert nxt - tick == step  # exact, equal gap between every two ticks
    # axis items: label, flex spacer, label, ... (top tick first, bottom tick last)
    axis_items = axis_col.controls[0].content.controls
    assert len(axis_items) == len(ticks) * 2 - 1
    assert isinstance(axis_items[0].content, ft.Text)
    assert axis_items[0].content.value == chart_data.axis_label_fa(ticks[-1])
    assert axis_items[-1].content.value == chart_data.axis_label_fa(ticks[0])
    assert all(isinstance(item, ft.Container) for item in axis_items[1::2])
    assert all(item.expand == 1 for item in axis_items[1::2])

    # grid lines at every tick (flex layout follows the real plot height)
    grid = next(c for c in plot_stack.controls if isinstance(c, ft.Container))
    grid_lines = [
        c for c in grid.content.controls if isinstance(c, ft.Container) and c.height == 1
    ]
    assert len(grid_lines) == len(ticks)

    # one bar per interval; Tooltip has Jalali date + price + Toman unit
    bar_row = next(c for c in plot_stack.controls if isinstance(c, ft.Row))
    assert bar_row.rtl is False and len(bar_row.controls) == len(series.bars)
    weights = []
    for bar, bar_box in zip(series.bars, bar_row.controls):
        assert isinstance(bar_box.tooltip, ft.Tooltip)
        message = bar_box.tooltip.message
        assert "قیمت:" in message and message.endswith(" تومان")
        assert format_jalali_date(bar.end_date) in message
        assert " تا " in message  # a monthly bar is a real date interval
        assert not (set(message) & ASCII_DIGITS)
        assert callable(bar_box.on_hover) and callable(bar_box.on_click)
        # bar height = real price height: flex weights follow the actual close
        inner = bar_box.content.controls
        bar_seg = inner[-1]
        assert bar_seg.bgcolor == flet_app.GOLD
        share = bar_seg.expand / 1000.0
        expected = (bar.close / 10.0 - chart_row.data["plot_lo"]) / (
            chart_row.data["plot_hi"] - chart_row.data["plot_lo"]
        )
        assert abs(share - expected) <= 0.002
        weights.append(bar_seg.expand)
        if len(inner) == 2:
            assert inner[0].expand == 1000 - bar_seg.expand
    assert weights.index(max(weights)) == toman.index(max(toman))
    assert weights.index(min(weights)) == toman.index(min(toman))

    # Jalali date labels under the bars (Persian digits + month names)
    assert isinstance(labels_row, ft.Row) and labels_row.height > 0
    x_labels = [c.content.value for c in labels_row.controls if c.content.value]
    assert x_labels
    assert x_labels[-1] == format_jalali_date(series.bars[-1].end_date)
    for label in x_labels:
        assert any(month in label for month in JALALI_MONTHS)
        assert not (set(label) & ASCII_DIGITS)


def test_hovering_a_bar_shows_date_price_and_toman(tmp_path):
    app, service, _paths = make_app(tmp_path)
    service.sync_gold18(force=True)
    app._load_gold18_view()
    app.set_gold_range("daily")
    series = app._chart_series
    default_hint = app.lbl_chart_info.value
    assert default_hint == app._chart_default_hint()

    index = len(series.bars) - 2
    bar = series.bars[index]
    event = type("E", (), {"data": "true"})()
    app._on_bar_hover(event, index)
    text = _ltr_clean(app.lbl_chart_info.value)
    assert format_jalali_date(bar.end_date) in text
    assert fa_number(bar.close / 10.0) in text
    assert "تومان" in text and "—" in text
    assert app.lbl_chart_info.color == flet_app.GOLD
    assert app._hover_index == index

    # leaving the bar restores the hint
    app._on_bar_hover(type("E", (), {"data": "false"})(), index)
    assert app.lbl_chart_info.value == default_hint
    assert app._hover_index is None
    assert app.lbl_chart_info.color == flet_app.MUTED

    # clicking a bar also shows its price
    app._show_bar_info(0)
    first = series.bars[0]
    assert format_jalali_date(first.end_date) in _ltr_clean(app.lbl_chart_info.value)
    assert fa_number(first.close / 10.0) in _ltr_clean(app.lbl_chart_info.value)


def test_short_history_range_shows_honest_message_in_chart(tmp_path):
    short = candles_from_closes(zigzag_closes(40))
    app, service, _paths = make_app(tmp_path, gold_client=FakeGoldClient(bars=short))
    service.sync_gold18(force=True)
    app._load_gold18_view()
    app.set_gold_range("year")
    series = app._chart_series
    assert series.ok is False
    chart_text = plain(collect_values(app.chart_area))
    assert "داده کافی برای بازه «۱ سال» موجود نیست" in chart_text
    assert "روز داده واقعی TGJU" in chart_text
    assert "داده کافی" in app.lbl_chart_info.value
    assert chart_tooltips(app) == []
    # the daily range still works from the same real data (30 of 30 bars, no note)
    app.set_gold_range("daily")
    assert app._chart_series.ok is True
    assert len(app._chart_series.bars) == 30
    assert app._chart_series.note_fa == ""
    assert app.lbl_chart_info.value == app._chart_default_hint()


def test_page_resize_refits_fonts_chart_and_history_rows(tmp_path):
    app, service, _paths = make_app(tmp_path)
    service.sync_gold18(force=True)
    add_slots(
        app,
        service,
        tehran(2026, 12, 26, 9),
        tehran(2026, 12, 26, 14),
        tehran(2026, 12, 26, 19),
        tehran(2026, 12, 27, 9),
        tehran(2026, 12, 27, 14),
        tehran(2026, 12, 27, 19),
    )
    page = FakePage()
    app.build(page)

    tall = app.layout
    app._on_page_resize(type("E", (), {"width": 1920, "height": 1080})())
    big = app.layout
    assert (big.width, big.height) == (1920.0, 1080.0)
    assert big.history_rows > tall.history_rows
    assert big.font_price > tall.font_price
    assert app.lbl_price.size == float(big.font_price)
    assert app.layout.chart_plot_height > tall.chart_plot_height
    assert chart_tooltips(app)  # chart rebuilt for the new size
    assert big.signals_estimate <= 1080

    app._on_page_resize(type("E", (), {"width": 1000, "height": 680})())
    small = app.layout
    assert small.history_rows >= 1
    assert small.history_rows < big.history_rows
    assert small.font_price < big.font_price
    assert small.signals_estimate <= 680
    assert small.chart_estimate <= 680
    assert app.lbl_price.size == float(small.font_price)
    assert app.history_list.controls
    assert len(app.history_list.controls) == small.history_rows

    # a too-small event is ignored and does not corrupt the layout
    app._on_page_resize(type("E", (), {"width": 100, "height": 100})())
    assert app.layout == small


# --------------------------------------------------------------------- #
# Signal history: newest first and paged instead of scrolling
# --------------------------------------------------------------------- #
def _history_row_texts(app, index: int) -> str:
    return plain(collect_values(app.history_list.controls[index]))


def test_history_is_newest_first_and_pages_through_older_signals(tmp_path):
    app, service, _paths = make_app(tmp_path)
    service.sync_gold18(force=True)
    moments = [
        tehran(2026, 12, 26, 9),
        tehran(2026, 12, 26, 14),
        tehran(2026, 12, 26, 19),
        tehran(2026, 12, 27, 9),
        tehran(2026, 12, 27, 14),
        tehran(2026, 12, 27, 19),
    ]
    add_slots(app, service, *moments)
    page = FakePage()
    app.build(page)
    app._on_page_resize(type("E", (), {"width": 1440, "height": 900})())

    records = service.scheduled_signals()
    assert len(records) == 6
    assert [(r["day"], r["slot"]) for r in records[:3]] == [
        ("2026-12-27", "19:00"),
        ("2026-12-27", "14:00"),
        ("2026-12-27", "09:00"),
    ]
    per_page = app.layout.history_rows
    assert per_page >= 4  # at 900 px height

    # page 0: newest signals first, newest at the top
    assert len(app.history_list.controls) == min(per_page, len(records))
    first = _history_row_texts(app, 0)
    second = _history_row_texts(app, 1)
    third = _history_row_texts(app, 2)
    fourth = _history_row_texts(app, 3)
    assert "۶ دی ۱۴۰۵، ۱۹:۰۰" in first
    assert "۶ دی ۱۴۰۵، ۱۴:۰۰" in second
    assert "۶ دی ۱۴۰۵، ۰۹:۰۰" in third
    assert "۵ دی ۱۴۰۵، ۱۹:۰۰" in fourth
    for row_text in (first, second, third, fourth):
        assert "تومان" in row_text
        assert any(word in row_text for word in ("بالا", "پایین", "تقریباً ثابت", "بدون پیش‌بینی"))

    # at the minimum window each page shows fewer rows and the pager splits
    app._on_page_resize(type("E", (), {"width": 1000, "height": 680})())
    small_per_page = app.layout.history_rows
    assert 1 <= small_per_page < len(records)
    pages = (len(records) + small_per_page - 1) // small_per_page
    assert len(app.history_list.controls) == small_per_page
    assert app.lbl_history_page.value.translate(flet_app._BIDI_STRIP) == f"صفحه ۱ از {fa_digits(pages)}"
    assert app.btn_newer.opacity < 1.0 and app.btn_older.opacity == 1.0

    # older page: continues newest first from the next stored signal
    app.set_history_page(1)
    expected_rows = min(small_per_page, len(records) - small_per_page)
    assert len(app.history_list.controls) == expected_rows
    expected_date = format_jalali_date(str(records[small_per_page]["day"]))
    assert expected_date in _history_row_texts(app, 0)
    assert app.lbl_history_page.value.translate(flet_app._BIDI_STRIP) == f"صفحه ۲ از {fa_digits(pages)}"
    assert app.btn_newer.opacity == 1.0 and app.btn_older.opacity == (1.0 if pages > 2 else 0.35)
    app._on_page_resize(type("E", (), {"width": 1440, "height": 900})())
    app.set_history_page(0)
    assert app.lbl_history_page.value.translate(flet_app._BIDI_STRIP).startswith("صفحه ۱ از")

    # out-of-range pages are clamped, not errors
    last_page = app._history_pages() - 1
    app.set_history_page(99)
    assert app.history_page == last_page
    app.set_history_page(-5)
    assert app.history_page == 0
    assert "۶ دی ۱۴۰۵، ۱۹:۰۰" in _history_row_texts(app, 0)

    # history row uses the action badge and its colour
    newest = app.history_list.controls[0]
    assert f"۶ دی ۱۴۰۵، ۱۹:۰۰" in plain(collect_values(newest))


def test_history_shows_late_and_stale_markers(tmp_path):
    gold = FakeGoldClient()
    app, service, _paths = make_app(tmp_path, gold_client=gold)
    service.sync_gold18(force=True, now=tehran(2026, 12, 26, 10))
    gold.fail = Gold18Error("TGJU قطع است")
    # catch-up signal at 11:30 for the 09:00 slot, built from stored real price
    result = service.run_scheduled_signal(now=tehran(2026, 12, 27, 11, 30))
    assert result["created"] is True
    app._load_gold18_view()

    row = _history_row_texts(app, 0)
    assert "با تأخیر" in row
    assert "قیمت ذخیره‌شده" in row
    assert "TGJU قطع است" in app.lbl_signal_note.value
    assert "با تأخیر" in app.lbl_signal_time.value


# --------------------------------------------------------------------- #
# Refresh (TGJU only)
# --------------------------------------------------------------------- #
def test_refresh_worker_updates_price_and_shows_history(tmp_path):
    app, _service, _paths = make_app(tmp_path)
    assert app.lbl_price.value == "—"
    app._queue = queue.Queue()
    app._refresh_worker(force_gold=True)
    app._drain_refresh_queue()

    assert app.btn_refresh.disabled is False
    assert app.btn_refresh.content == "به‌روزرسانی"
    assert app.progress.visible is False
    assert not app._refreshing
    assert "به‌روز شد" in app.status.value or "ثبت شد" in app.status.value
    assert app.service.gold_client.calls == 1
    assert app.lbl_price.value != "—"
    assert app._price_is_live is True
    assert app.lbl_price_error.value == ""
    assert chart_tooltips(app)  # the chart is refreshed from the fetched candles
    assert app.history_list.controls
    assert app.service.scheduled_signals() == []  # refresh never creates a signal


def test_refresh_worker_records_the_slot_signal_through_the_ui(tmp_path):
    app, service, _paths = make_app(tmp_path)
    original = service.run_scheduled_signal
    with patch.object(
        service,
        "run_scheduled_signal",
        side_effect=lambda now=None: original(now=tehran(2026, 12, 27, 14, 5)),
    ):
        app._queue = queue.Queue()
        app._refresh_worker(force_gold=False, create_signal=True)
        app._drain_refresh_queue()

    assert [r["slot"] for r in service.scheduled_signals()] == ["14:00"]
    assert "سیگنال نوبت ۱۴:۰۰ ثبت شد" in app.status.value
    text = plain(collect_values(app.history_list))
    assert "۶ دی ۱۴۰۵، ۱۴:۰۰" in text
    assert app.lbl_signal_slot.value.translate(flet_app._BIDI_STRIP) == "نوبت ۱۴:۰۰ — ۶ دی ۱۴۰۵"
    # the signal is in the persistent history file too
    assert service.signal_history.path.exists()
    assert len(service.signal_history.load()) == 1


def test_tgju_error_hides_stale_price_and_shows_clear_error_and_last_update(tmp_path):
    app, service, _paths = make_app(tmp_path)
    app._queue = queue.Queue()
    app._refresh_worker(force_gold=True)
    app._drain_refresh_queue()
    old_price = app.lbl_price.value
    assert old_price != "—"
    live_meta = _ltr_clean(app.lbl_price_meta.value)
    live_updated = _ltr_clean(app.lbl_updated.value)
    price_day = format_jalali_date(service.gold18_quote().date)
    fetched_text = format_jalali_datetime(service.gold18_quote().fetched_at)
    assert "تاریخ قیمت" in live_meta and price_day in live_meta
    assert "آخرین به‌روزرسانی موفق TGJU" in live_updated and fetched_text in live_updated

    app.service.gold_client.fail = Gold18Error("TGJU قطع است")
    app._queue = queue.Queue()
    app._refresh_worker(force_gold=True)
    app._drain_refresh_queue()
    assert "TGJU قطع است" in app.status.value
    # the old stored price must never be shown as today's price
    assert app.lbl_price.value == "—"
    assert app.lbl_change.value == "—"
    assert app._price_is_live is False
    error = _ltr_clean(app.lbl_price_error.value)
    assert "TGJU قطع است" in error
    assert "قیمت امروز در دسترس نیست" in error
    assert "قیمت قدیمی نمایش داده نمی‌شود" in error
    assert "به‌روزرسانی" in error
    assert "تاریخ قیمت" not in app.lbl_price_meta.value
    # the time of the last successful update is still shown (in Jalali)
    assert "آخرین به‌روزرسانی موفق TGJU" in app.lbl_updated.value
    assert fetched_text in _ltr_clean(app.lbl_updated.value)

    # the chart keeps showing stored real history (with its real dates)
    assert app._chart_series is not None and chart_tooltips(app)
    assert app.service.scheduled_signals() == []  # failed refresh creates no signal

    # a later successful refresh shows the live price again
    app.service.gold_client.fail = None
    app._queue = queue.Queue()
    app._refresh_worker(force_gold=True)
    app._drain_refresh_queue()
    assert app.lbl_price.value != "—"
    assert app._price_is_live is True
    assert app.lbl_price_error.value == ""

    fresh_gold = FakeGoldClient(fail=Gold18Error("TGJU قطع است"))
    fresh_app, _s, _p = make_app(tmp_path / "fresh", gold_client=fresh_gold)
    fresh_app._queue = queue.Queue()
    fresh_app._refresh_worker(force_gold=True)
    fresh_app._drain_refresh_queue()
    assert fresh_app.lbl_price.value == "—"
    assert "در دسترس نیست" in fresh_app.lbl_price_error.value
    assert "TGJU قطع است" in fresh_app.lbl_price_error.value
    assert fresh_app.service.storage.count_scheduled_signals(GOLD18_KEY) == 0


def test_refresh_skips_recent_price_unless_forced(tmp_path):
    app, _service, _paths = make_app(tmp_path)
    app._queue = queue.Queue()
    app._refresh_worker(force_gold=True)
    app._drain_refresh_queue()
    assert app.service.gold_client.calls == 1
    assert "به‌روز شد" in app.status.value or "ثبت شد" in app.status.value

    app._queue = queue.Queue()
    app._refresh_worker(force_gold=False)
    app._drain_refresh_queue()
    assert app.service.gold_client.calls == 1  # throttle: no second network call
    assert "تازه" in app.status.value

    app._queue = queue.Queue()
    app._refresh_worker(force_gold=True)
    app._drain_refresh_queue()
    assert app.service.gold_client.calls == 2


def test_refresh_handles_unexpected_exception(tmp_path):
    app, _service, _paths = make_app(tmp_path)

    def boom(**kwargs):
        raise RuntimeError("kaboom")

    app.service.sync_gold18 = boom
    app._queue = queue.Queue()
    app._refresh_worker(force_gold=True)
    app._drain_refresh_queue()
    assert "kaboom" in app.status.value
    assert app.btn_refresh.disabled is False
    assert not app._refreshing


# --------------------------------------------------------------------- #
# New request checks: refresh button, last 10 signals after restart, Jalali UI
# --------------------------------------------------------------------- #
def test_refresh_button_fetches_live_price_but_never_creates_a_signal(tmp_path):
    app, service, _paths = make_app(tmp_path)
    # A daily slot is open (14:00 window) and has no signal yet, yet only the
    # slot logic may create it; the «به‌روزرسانی» button must not.
    with patch(
        "viro.data.service.tehran_now",
        return_value=tehran(2026, 12, 27, 14, 5),
    ):
        assert service.has_pending_slot() is True
        assert callable(app.btn_refresh.on_click)
        app._queue = queue.Queue()
        app._refresh_worker(force_gold=True)  # same path the button uses
        app._drain_refresh_queue()
        assert app.lbl_price.value != "—"
        assert app._price_is_live is True
        assert app.status.value == "قیمت طلای ۱۸ عیار از TGJU به‌روز شد."
        # no signal was created by the refresh, the open slot is still pending
        assert service.scheduled_signals() == []
        assert service.storage.count_scheduled_signals(GOLD18_KEY) == 0
        assert service.has_pending_slot() is True
        assert not service.signal_history.path.exists()
        assert app.scheduled == []
        assert app.history_list.controls  # the "no signal yet" message
        assert "هنوز سیگنالی ثبت نشده" in plain(collect_values(app.history_list))

        # pressing refresh repeatedly also creates nothing
        for _ in range(2):
            app._queue = queue.Queue()
            app.start_refresh(force_gold=True)
            # wait for the worker thread to finish and drain the queue
            for _wait in range(200):
                if not app._queue.empty():
                    break
                time.sleep(0.01)
            app._drain_refresh_queue()
        assert service.scheduled_signals() == []
        assert service.storage.count_scheduled_signals(GOLD18_KEY) == 0
        assert app.service.gold_client.calls == 3


def test_start_refresh_button_path_defaults_to_no_signal():
    import inspect

    sig = inspect.signature(flet_app.ViroFletApp.start_refresh)
    assert sig.parameters["force_gold"].default is True
    assert sig.parameters["create_signal"].default is False
    worker = inspect.signature(flet_app.ViroFletApp._refresh_worker)
    assert worker.parameters["create_signal"].default is False
    # the button handler never asks for a signal
    source = inspect.getsource(flet_app.ViroFletApp._build_ui)
    assert "start_refresh(force_gold=True)" in source
    assert "create_signal=True" not in source.split("btn_refresh")[1].split("\n")[0]


def test_last_ten_signals_stay_after_closing_and_reopening_the_app(tmp_path):
    app, service, _paths = make_app(tmp_path)
    for day in ((2026, 12, 24), (2026, 12, 25), (2026, 12, 26), (2026, 12, 27), (2026, 12, 28)):
        for hour in (9, 14, 19):
            res = service.run_scheduled_signal(now=tehran(*day, hour, 0))
            assert res["created"] is True
    app._load_gold18_view()
    assert len(app.scheduled) == 10
    assert (app.scheduled[0]["day"], app.scheduled[0]["slot"]) == ("2026-12-28", "19:00")
    assert (app.scheduled[-1]["day"], app.scheduled[-1]["slot"]) == ("2026-12-25", "19:00")

    # close and reopen the app on the same data directory
    reopened, reopened_service, _p = make_app(tmp_path)
    assert len(reopened.scheduled) == 10
    assert [(r["day"], r["slot"]) for r in reopened.scheduled] == [
        (r["day"], r["slot"]) for r in app.scheduled
    ]
    assert reopened_service.signal_history.path.exists()
    assert reopened.scheduled[0]["action"] == app.scheduled[0]["action"]
    text = plain(collect_values(reopened.history_list))
    # newest first, Jalali dates, no Gregorian date anywhere
    newest = _ltr_clean(format_jalali_date("2026-12-28"))
    assert f"{newest}، ۱۹:۰۰" in text
    assert "2026-12-28" not in text
    assert set(text) & ASCII_DIGITS == set()
    assert "۷ دی ۱۴۰۵" in text  # 2026-12-28 in Jalali
    assert "۶ دی ۱۴۰۵" in text  # 2026-12-27 in Jalali
    # an older signal (2026-12-24) is gone from the saved history
    assert "۴ دی ۱۴۰۵" not in plain(collect_values(reopened.signals_page))
    # the pager only knows the 10 saved signals
    reopened._on_page_resize(type("E", (), {"width": 1440, "height": 900})())
    per_page = reopened.layout.history_rows
    assert reopened._history_pages() == max(1, (10 + per_page - 1) // per_page)
    reopened.set_history_page(99)
    last_page_text = plain(collect_values(reopened.history_list))
    assert "2026" not in last_page_text


def test_all_ui_dates_are_jalali_and_persian(tmp_path):
    app, service, _paths = make_app(tmp_path)
    service.sync_gold18(force=True)
    add_slots(app, service, tehran(2026, 12, 27, 14))
    assert app.lbl_updated.value
    quote = service.gold18_quote()
    assert format_jalali_datetime(quote.fetched_at) in _ltr_clean(app.lbl_updated.value)
    assert "2026" not in app.lbl_updated.value
    assert format_jalali_date(quote.date) in _ltr_clean(app.lbl_price_meta.value)
    assert "دی ۱۴۰۵" in _ltr_clean(app.lbl_signal_slot.value)
    assert "۶ دی ۱۴۰۵" in _ltr_clean(app.lbl_signal_time.value)
    assert "تاریخ قیمت" in app.lbl_signal_time.value
    history_text = plain(collect_values(app.history_list))
    assert "۶ دی ۱۴۰۵، ۱۴:۰۰" in history_text
    assert "2026" not in history_text
    chart_text = plain(collect_values(app.chart_page))
    assert any(month in chart_text for month in JALALI_MONTHS)
    assert "2025" not in chart_text and "2026" not in chart_text
    for text in (
        app.lbl_updated.value,
        app.lbl_price_meta.value,
        app.lbl_signal_slot.value,
        app.lbl_signal_time.value,
        history_text,
    ):
        assert not (set(text) & ASCII_DIGITS), text


def test_startup_shows_no_old_price_before_first_successful_fetch(tmp_path):
    gold = FakeGoldClient()
    app, service, _paths = make_app(tmp_path, gold_client=gold)
    # stored real candles from an earlier successful run, then a failed fetch today
    service.sync_gold18(force=True, now=tehran(2026, 12, 26, 10))
    gold.fail = Gold18Error("TGJU قطع است")
    service.sync_gold18(force=True, now=tehran(2026, 12, 27, 9))
    app._load_gold18_view()
    # a stored old price exists, but it must not be shown as today's price
    assert service.gold18_quote().price > 0
    assert app.lbl_price.value == "—"
    assert app._price_is_live is False
    assert "قیمت امروز در دسترس نیست" in app.lbl_price_error.value
    assert "TGJU قطع است" in app.lbl_price_error.value
    assert "تاریخ قیمت" not in app.lbl_price_meta.value
    assert "۵ دی ۱۴۰۵" in _ltr_clean(app.lbl_updated.value)

    # first fetch fails -> still no price, clear Persian error
    app._queue = queue.Queue()
    app._refresh_worker(force_gold=True)
    app._drain_refresh_queue()
    assert app.lbl_price.value == "—"
    assert "TGJU قطع است" in app.lbl_price_error.value
    assert "قیمت امروز در دسترس نیست" in app.lbl_price_error.value

    # second fetch succeeds -> live price is shown
    gold.fail = None
    app._queue = queue.Queue()
    app._refresh_worker(force_gold=True)
    app._drain_refresh_queue()
    assert app.lbl_price.value != "—"
    assert app._price_is_live is True
    assert app.lbl_price_error.value == ""


# --------------------------------------------------------------------- #
# Background tasks / run()
# --------------------------------------------------------------------- #
def test_close_stops_background_loop(tmp_path):
    app, *_ = make_app(tmp_path)
    assert app._closed is False
    app.close()
    assert app._closed is True


def test_startup_refresh_calls_refresh_after_delay(tmp_path, monkeypatch):
    app, *_ = make_app(tmp_path)
    calls = []
    monkeypatch.setattr(
        app,
        "start_refresh",
        lambda force_gold=True, create_signal=False: calls.append((force_gold, create_signal)),
    )
    asyncio.run(app._startup_refresh())
    assert calls == [(False, True)]
    app.close()
    asyncio.run(app._startup_refresh())
    assert calls == [(False, True)]


def test_background_loop_starts_refresh_when_a_slot_is_pending(tmp_path, monkeypatch):
    app, service, _paths = make_app(tmp_path, start_timers=True)
    calls = []
    monkeypatch.setattr(
        app,
        "start_refresh",
        lambda force_gold=True, create_signal=False: calls.append((force_gold, create_signal)),
    )
    monkeypatch.setattr(service, "has_pending_slot", lambda now=None: True)
    app._last_slot_attempt = 0.0

    async def run_once_then_close():
        task = asyncio.create_task(app._background_loop())
        await asyncio.sleep(0.25)
        app.close()
        await task

    asyncio.run(run_once_then_close())
    assert calls == [(True, True)]  # one attempt, then the 60 s cooldown prevents hammering


def test_run_uses_desktop_view_and_resources_assets(tmp_path, monkeypatch):
    app, service, paths = make_app(tmp_path)
    captured = {}
    monkeypatch.delenv("VIRO_FLET_VIEW", raising=False)
    monkeypatch.delenv("VIRO_FLET_PORT", raising=False)
    monkeypatch.setattr(
        flet_app.ft,
        "run",
        lambda main, **kw: captured.update(kw) or captured.update({"main": main}),
    )
    assert flet_app.run(service, paths, app.settings, auto_refresh=False, start_timers=False) == 0
    assert captured["view"] == ft.AppView.FLET_APP
    assert captured["assets_dir"].endswith("viro/resources")
    assert captured["port"] == 0
    assert captured["name"] == "Viro"


def test_run_can_use_web_view_for_headless_checks(tmp_path, monkeypatch):
    app, service, paths = make_app(tmp_path)
    captured = {}
    monkeypatch.setenv("VIRO_FLET_VIEW", "web")
    monkeypatch.setenv("VIRO_FLET_PORT", "8765")
    monkeypatch.setattr(flet_app.ft, "run", lambda main, **kw: captured.update(kw))
    assert flet_app.run(service, paths, app.settings, auto_refresh=False, start_timers=False) == 0
    assert captured["view"] == ft.AppView.WEB_BROWSER
    assert captured["port"] == 8765
