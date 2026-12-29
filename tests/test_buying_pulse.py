"""Tests for the buying guide and the gold-fund market pulse."""

from __future__ import annotations

from viro.buying import BUY_CHANNELS, BUY_DISCLAIMER
from viro.market_pulse import PULSE_SOURCE, build_bourse_pulse, pulse_effect_fa
from viro.models import FundQuote


def quote(symbol, change=None, bubble=None, action=None, price=1000.0, error=None):
    return FundQuote(
        ins_code="1",
        symbol=symbol,
        name=f"صندوق {symbol}",
        price=price,
        close=price,
        change_pct=change,
        bubble_pct=bubble,
        action=action,
        error=error,
    )


# --------------------------------------------------------------------------- #
# Buying guide
# --------------------------------------------------------------------------- #
def test_buy_channels_cover_expected_options_without_prices():
    names = [c.name for c in BUY_CHANNELS]
    assert "طلاسی" in names
    assert "صندوق‌های طلای بورس" in names
    assert any("طلافروشی" in n for n in names)
    assert sum(1 for c in BUY_CHANNELS if c.kind == "آنلاین") >= 3
    assert len(names) == len(set(names))
    assert len(BUY_CHANNELS) <= 8  # short list

    for channel in BUY_CHANNELS:
        assert channel.name and channel.description and channel.kind
        assert len(channel.description) < 220
        if channel.url:
            assert channel.url.startswith("https://")
            assert channel.domain and channel.domain in channel.url
        # No unverified fees/prices are claimed for the channels.
        for word in ("تومان", "ریال", "٪", "درصد کارمزد"):
            assert word not in channel.description


def test_buy_disclaimer_mentions_verification_and_no_channel_price():
    assert "قیمت" in BUY_DISCLAIMER
    assert "کارمزد" in BUY_DISCLAIMER
    assert "ویرو" in BUY_DISCLAIMER
    assert "مجوز" in BUY_DISCLAIMER


# --------------------------------------------------------------------------- #
# Bourse pulse
# --------------------------------------------------------------------------- #
def test_pulse_unavailable_without_quotes_explains_source():
    for quotes in ([], [quote("عیار", error="داده‌ای ذخیره نشده", price=0.0)]):
        pulse = build_bourse_pulse(quotes)
        assert pulse.available is False
        assert pulse.funds_total == len(quotes)
        assert "فعال نیست" in pulse.message_fa
        assert "TSETMC (cdn.tsetmc.com)" in pulse.message_fa
        assert pulse.source == PULSE_SOURCE
        effect = pulse_effect_fa(pulse, "BUY")
        assert "فعال نیست" in effect
        assert "لحاظ نشد" in effect
        assert "TSETMC" in effect


def test_pulse_summarises_quotes():
    quotes = [
        quote("عیار", change=1.2, bubble=2.0, action="BUY"),
        quote("طلا", change=-0.5, bubble=-1.0, action="SELL"),
        quote("کهربا", change=0.0, bubble=3.0, action="HOLD"),
        quote("ناب", change=2.5, bubble=None, action="HOLD"),
        quote("بدون‌داده", change=None, bubble=None, action=None, price=0.0),
    ]
    pulse = build_bourse_pulse(quotes)
    assert pulse.available is True
    assert pulse.funds_total == 5
    assert pulse.funds_with_data == 4
    assert pulse.up_count == 2
    assert pulse.down_count == 1
    assert pulse.flat_count == 1
    assert pulse.avg_change_pct == (1.2 - 0.5 + 0.0 + 2.5) / 4
    assert pulse.avg_bubble_pct == (2.0 - 1.0 + 3.0) / 3  # None ignored
    assert (pulse.buy_count, pulse.hold_count, pulse.sell_count) == (1, 2, 1)
    assert pulse.best_symbol == "ناب"
    assert pulse.best_change_pct == 2.5
    assert pulse.worst_symbol == "طلا"
    assert pulse.worst_change_pct == -0.5
    assert "صندوق" in pulse.message_fa
    assert "میانگین تغییر روز" in pulse.message_fa


def test_pulse_missing_bubble_is_reported_as_unavailable():
    pulse = build_bourse_pulse([quote("عیار", change=1.0, bubble=None, action="BUY")])
    assert pulse.available is True
    assert pulse.avg_bubble_pct is None
    assert "حباب NAV در دسترس نیست" in pulse.message_fa
    assert "حباب NAV در دسترس نیست" in pulse_effect_fa(pulse, "BUY")


def test_pulse_effect_relation_depends_on_action_and_market_direction():
    up = build_bourse_pulse([quote("عیار", change=1.5, bubble=2.0, action="BUY")])
    down = build_bourse_pulse([quote("عیار", change=-1.5, bubble=2.0, action="SELL")])
    flat = build_bourse_pulse([quote("عیار", change=0.0, bubble=2.0, action="HOLD")])

    text = pulse_effect_fa(up, "BUY")
    assert "هم‌جهت با سیگنال خرید" in text
    assert "سیگنال ۱۸ عیار «خرید»" in text
    assert "علت قطعی نیست" in text
    assert "مخالف سیگنال خرید" in pulse_effect_fa(down, "BUY")

    text = pulse_effect_fa(down, "SELL")
    assert "هم‌جهت با سیگنال فروش" in text
    assert "مخالف سیگنال فروش" in pulse_effect_fa(up, "SELL")

    text = pulse_effect_fa(flat, "HOLD")
    assert "خنثی" in text
    assert "سیگنال نگه دار" in text
    assert "سیگنال ۱۸ عیار «نگه دار»" in text
