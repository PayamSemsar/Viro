"""Tests for the deterministic direction forecast (viro.forecast)."""

from __future__ import annotations

import json

from conftest import candles_from_closes, falling_closes, rising_closes, wave_closes
from viro.forecast import (
    FLAT_DAILY_PCT,
    HORIZON_DAYS,
    MIN_BARS,
    W_1D,
    W_5D,
    W_TREND,
    forecast_direction,
)


def _manual_expected(closes, horizon=HORIZON_DAYS):
    """Recompute the documented formula with plain arithmetic."""
    price = closes[-1]
    r1 = (closes[-1] / closes[-2] - 1.0) * 100.0
    mom5 = (closes[-1] / closes[-6] - 1.0) * 100.0 / 5.0
    seg = closes[-20:]
    n = len(seg)
    mean_x = (n - 1) / 2.0
    mean_y = sum(seg) / n
    sxx = sum((x - mean_x) ** 2 for x in range(n))
    sxy = sum((x - mean_x) * (y - mean_y) for x, y in enumerate(seg))
    slope = sxy / sxx
    trend = slope / mean_y * 100.0
    mu = W_1D * r1 + W_5D * mom5 + W_TREND * trend
    expected_pct = mu * horizon
    expected_amount = price * expected_pct / 100.0
    return r1, mom5, trend, mu, expected_pct, expected_amount


def test_formula_matches_numeric_example_by_hand():
    # 25 closes: a steady rise, then a faster rise.
    closes = [100.0 + i for i in range(20)] + [121.0, 123.0, 125.0, 127.0, 129.0]
    candles = candles_from_closes(closes)
    fc = forecast_direction(candles)

    r1, mom5, trend, mu, expected_pct, expected_amount = _manual_expected(closes)
    assert W_1D == 0.30 and W_5D == 0.30 and W_TREND == 0.40
    assert fc.bars == 25
    assert fc.horizon_days == HORIZON_DAYS == 3
    assert abs(fc.r1_pct - r1) < 1e-9
    assert abs(r1 - (129.0 / 127.0 - 1.0) * 100.0) < 1e-9
    assert abs(fc.mom5_daily_pct - mom5) < 1e-9
    assert abs(fc.trend_daily_pct - trend) < 1e-9
    assert mu > FLAT_DAILY_PCT
    assert fc.direction == "up"
    assert abs(fc.expected_pct - expected_pct) < 1e-9
    assert abs(fc.expected_amount - expected_amount) < 1e-9
    assert fc.expected_amount > 0
    assert 5.0 <= fc.confidence <= 90.0
    assert fc.level_fa in {"کم", "متوسط", "زیاد"}
    assert "پیش‌بینی" in fc.message_fa and "بالا می‌رود" in fc.message_fa
    assert "تضمین" in fc.confidence_fa  # the "not a guarantee" sentence is present
    assert "۰٫۳۰" in fc.basis_fa and "۰٫۴۰" in fc.basis_fa
    assert fc.data_date == candles[-1].date


def test_falling_series_gives_down_and_flat_series_gives_flat():
    down_closes = [200.0 - i for i in range(20)] + [179.0, 177.0, 175.0, 173.0, 171.0]
    down = forecast_direction(candles_from_closes(down_closes))
    _, _, _, mu_down, pct_down, amount_down = _manual_expected(down_closes)
    assert mu_down < -FLAT_DAILY_PCT
    assert down.direction == "down"
    assert abs(down.expected_pct - pct_down) < 1e-9
    assert abs(down.expected_amount - amount_down) < 1e-9
    assert amount_down < 0
    assert "پایین می‌آید" in down.message_fa

    flat = forecast_direction(candles_from_closes([100.0] * 30))
    assert flat.direction == "flat"
    assert flat.expected_pct == 0.0
    assert flat.expected_amount == 0.0
    assert "بی‌تغییر" in flat.message_fa
    # with no movement at all the inputs do not agree on a direction -> low confidence
    assert flat.confidence == 5.0
    assert flat.level_fa == "کم"


def test_rising_and_falling_series_with_real_like_prices():
    rising = forecast_direction(candles_from_closes(rising_closes(120)))
    falling = forecast_direction(candles_from_closes(falling_closes(120)))
    assert rising.direction == "up"
    assert falling.direction == "down"
    assert rising.expected_pct > 0 > falling.expected_pct
    assert rising.confidence > 5.0
    for fc in (rising, falling):
        payload = json.loads(json.dumps(fc.to_dict(), ensure_ascii=False))
        assert payload["horizon_days"] == 3
        assert payload["direction"] == fc.direction
        assert payload["basis_fa"]
        assert payload["message_fa"]


def test_insufficient_data_is_honest():
    short = candles_from_closes([100.0, 101.0, 102.0] * 6)  # 18 bars < 21
    assert len(short) < MIN_BARS
    fc = forecast_direction(short)
    assert fc.direction == "insufficient"
    assert fc.expected_pct is None
    assert fc.expected_amount == 0.0
    assert fc.confidence is None
    assert "داده کافی نیست" in fc.message_fa
    assert "۱۸" in fc.message_fa and "۲۱" in fc.message_fa
    assert fc.confidence_fa == "" and fc.basis_fa == ""
    empty = forecast_direction([])
    assert empty.direction == "insufficient"
    assert "داده کافی نیست" in empty.message_fa


def test_exactly_min_bars_is_enough():
    closes = [100.0 + (i % 5) for i in range(MIN_BARS - 1)] + [130.0]
    fc = forecast_direction(candles_from_closes(closes))
    assert fc.direction in {"up", "down", "flat"}
    assert fc.bars == MIN_BARS == 21
    assert fc.expected_pct is not None


def test_confidence_follows_formula_bounds_and_volatility():
    # Strong steady trend: components agree and r2 is high -> higher confidence.
    steady = [100.0 * (1.004 ** i) for i in range(60)]
    fc_steady = forecast_direction(candles_from_closes(steady))
    wave = forecast_direction(candles_from_closes(wave_closes(120, base=20_000_000.0)))
    assert fc_steady.direction == "up"
    assert fc_steady.confidence > wave.confidence
    assert 5.0 <= fc_steady.confidence <= 90.0
    assert fc_steady.level_fa in {"کم", "متوسط", "زیاد"}
    # The message is an estimate, never a promise.
    assert "تضمین" in fc_steady.confidence_fa
    assert "تضمین" not in fc_steady.message_fa
    assert "سود" not in fc_steady.message_fa
