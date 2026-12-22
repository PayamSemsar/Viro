"""Unit tests for indicators on hand-checkable synthetic inputs."""

from __future__ import annotations

import math

import pytest

from conftest import rising_closes
from viro import indicators as ind


class TestSMAEMA:
    def test_sma_basic(self):
        assert ind.sma([1, 2, 3, 4, 5], 3) == [None, None, 2.0, 3.0, 4.0]

    def test_sma_period_longer_than_data(self):
        assert ind.sma([1, 2], 5) == [None, None]

    def test_sma_empty_and_invalid(self):
        assert ind.sma([], 3) == []
        out = ind.sma([1, "x", 3, 4, 5, 6], 3)
        assert out[:4] == [None, None, None, None]
        assert out[4] == pytest.approx(4.0)  # window 3,4,5
        assert out[5] == pytest.approx(5.0)  # window 4,5,6

    def test_ema_basic(self):
        # seed = SMA(3) of [1,2,3] = 2; k = 0.5
        out = ind.ema([1, 2, 3, 4, 5], 3)
        assert out[:2] == [None, None]
        assert out[2] == pytest.approx(2.0)
        assert out[3] == pytest.approx(3.0)
        assert out[4] == pytest.approx(4.0)

    def test_ema_constant_series(self):
        out = ind.ema([7.0] * 30, 10)
        assert out[9] == pytest.approx(7.0)
        assert out[-1] == pytest.approx(7.0)


class TestRSI:
    def test_constant_series_is_50(self):
        out = ind.rsi([100.0] * 40, 14)
        assert out[13] is None
        assert out[14] == pytest.approx(50.0)
        assert out[-1] == pytest.approx(50.0)

    def test_all_gains_is_100(self):
        out = ind.rsi([float(i) for i in range(1, 40)], 14)
        assert out[-1] == pytest.approx(100.0)

    def test_all_losses_is_zero(self):
        out = ind.rsi([float(i) for i in range(40, 1, -1)], 14)
        assert out[-1] == pytest.approx(0.0, abs=1e-9)

    def test_known_value(self):
        # Wilder RSI, period 14, alternating +1/-1 after 14 gains -> check bounds and monotonic sanity.
        closes = [100 + (1 if i % 2 == 0 else 0) for i in range(60)]
        out = ind.rsi(closes, 14)
        assert all(0.0 <= v <= 100.0 for v in out if v is not None)

    def test_insufficient_data(self):
        assert ind.rsi([1, 2, 3], 14) == [None, None, None]


class TestMACD:
    def test_shapes_and_relationships(self):
        closes = rising_closes(120)
        line, sig, hist = ind.macd(closes, 12, 26, 9)
        assert len(line) == len(sig) == len(hist) == 120
        assert line[24] is None and line[25] is not None  # slow EMA(26) starts at index 25
        assert sig[32] is None and sig[33] is not None  # 9 more bars for signal
        for i in range(120):
            if hist[i] is not None:
                assert hist[i] == pytest.approx(line[i] - sig[i])
        # Rising market: MACD line is positive at the end.
        assert line[-1] > 0

    def test_constant_series_is_zero(self):
        line, sig, hist = ind.macd([50.0] * 80)
        assert line[-1] == pytest.approx(0.0)
        assert sig[-1] == pytest.approx(0.0)
        assert hist[-1] == pytest.approx(0.0)

    def test_insufficient(self):
        line, sig, hist = ind.macd([1, 2, 3])
        assert all(v is None for v in line + sig + hist)


class TestBollinger:
    def test_known_std(self):
        # [2,4,4,4,5,5,7,9] -> mean 5, population std 2
        mid, upper, lower = ind.bollinger([2, 4, 4, 4, 5, 5, 7, 9], 8, 2.0)
        assert mid[-1] == pytest.approx(5.0)
        assert upper[-1] == pytest.approx(9.0)
        assert lower[-1] == pytest.approx(1.0)

    def test_constant_series_bands_collapse(self):
        mid, upper, lower = ind.bollinger([10.0] * 25, 20, 2.0)
        assert upper[-1] == pytest.approx(lower[-1]) == pytest.approx(10.0)
        assert mid[-1] == pytest.approx(10.0)

    def test_insufficient(self):
        mid, upper, lower = ind.bollinger([1, 2, 3], 20)
        assert all(v is None for v in mid + upper + lower)


class TestATRStochastic:
    def test_atr_constant_range(self):
        highs = [10.0] * 30
        lows = [8.0] * 30
        closes = [9.0] * 30
        out = ind.atr(highs, lows, closes, 14)
        assert out[12] is None
        assert out[13] == pytest.approx(2.0)
        assert out[-1] == pytest.approx(2.0)

    def test_true_range_gap(self):
        # Bar 1: high-low = 2. Bar 2: high-low = 1, |15-9| = 6, |14-9| = 5 -> TR = 6
        tr = ind.true_range([10.0, 15.0], [8.0, 14.0], [9.0, 14.5])
        assert tr[0] == pytest.approx(2.0)
        assert tr[1] == pytest.approx(6.0)

    def test_stochastic_bounds_and_direction(self):
        up = rising_closes(60)
        highs = [c * 1.001 for c in up]
        lows = [c * 0.999 for c in up]
        k, d = ind.stochastic(highs, lows, up, 14, 3, 3)
        assert k[-1] is not None and d[-1] is not None
        assert 0.0 <= k[-1] <= 100.0 and 0.0 <= d[-1] <= 100.0
        assert k[-1] > 80

        down = list(reversed(up))
        highs_d = [c * 1.001 for c in down]
        lows_d = [c * 0.999 for c in down]
        k2, _d2 = ind.stochastic(highs_d, lows_d, down, 14, 3, 3)
        assert k2[-1] < 20

    def test_stochastic_insufficient(self):
        k, d = ind.stochastic([1, 2], [1, 2], [1, 2])
        assert all(v is None for v in k + d)


class TestTrendSRVolumeBubble:
    def test_detect_trend_up(self):
        info = ind.detect_trend(rising_closes(60), 20)
        assert info is not None
        assert info.direction == "up"
        assert info.slope_pct_per_day > 0
        assert 0 < info.score <= 1
        assert info.r2 > 0.9

    def test_detect_trend_down(self):
        closes = [10_000 - 30 * i for i in range(60)]
        info = ind.detect_trend(closes, 20)
        assert info is not None and info.direction == "down" and info.score < 0

    def test_detect_trend_flat(self):
        info = ind.detect_trend([5000.0] * 40, 20)
        assert info is not None
        assert info.direction == "side"
        assert info.score == pytest.approx(0.0)

    def test_detect_trend_insufficient(self):
        assert ind.detect_trend([1, 2, 3], 20) is None

    def test_linear_regression_perfect_line(self):
        slope, intercept, r2 = ind.linear_regression([2, 4, 6, 8, 10])
        assert slope == pytest.approx(2.0)
        assert intercept == pytest.approx(2.0)
        assert r2 == pytest.approx(1.0)

    def _zigzag(self):
        # 60 bars oscillating between 100 and 120, ending near support ~101.
        closes = []
        for i in range(60):
            phase = (i % 20)
            if phase < 10:
                closes.append(100.0 + phase * 2.0)
            else:
                closes.append(120.0 - (phase - 10) * 2.0)
        # last bar: currently at cycle phase 19 -> 102? make it explicit
        closes = [100 + 2 * p if p < 10 else 120 - 2 * (p - 10) for p in [i % 20 for i in range(60)]]
        return closes

    def test_support_resistance_levels(self):
        closes = self._zigzag()
        highs = [c + 1.0 for c in closes]
        lows = [c - 1.0 for c in closes]
        sr = ind.support_resistance(highs, lows, closes, lookback=60, pivot=2)
        assert sr.support is not None and sr.resistance is not None
        assert sr.support < closes[-1] < sr.resistance
        assert sr.support == pytest.approx(101.0, abs=2.0)
        assert sr.resistance == pytest.approx(121.0, abs=2.0)
        assert sr.broken_support is False and sr.broken_resistance is False

    def test_support_resistance_breakout(self):
        closes = self._zigzag()
        closes[-1] = 130.0
        highs = [c + 1.0 for c in closes]
        lows = [c - 1.0 for c in closes]
        sr = ind.support_resistance(highs, lows, closes, lookback=60, pivot=2)
        assert sr.broken_resistance is True

    def test_support_resistance_breakdown(self):
        closes = self._zigzag()
        closes[-1] = 90.0
        highs = [c + 1.0 for c in closes]
        lows = [c - 1.0 for c in closes]
        sr = ind.support_resistance(highs, lows, closes, lookback=60, pivot=2)
        assert sr.broken_support is True

    def test_support_resistance_short_input(self):
        sr = ind.support_resistance([1, 2], [1, 2], [1, 2])
        assert sr.support is None and sr.resistance is None

    def test_relative_volume(self):
        assert ind.relative_volume([100.0] * 20 + [300.0], 20) == pytest.approx(3.0)
        assert ind.relative_volume([100.0] * 20 + [50.0], 20) == pytest.approx(0.5)
        assert ind.relative_volume([100.0] * 5, 20) is None
        assert ind.relative_volume([0.0] * 21, 20) is None

    def test_nav_bubble(self):
        assert ind.nav_bubble(110.0, 100.0) == pytest.approx(10.0)
        assert ind.nav_bubble(90.0, 100.0) == pytest.approx(-10.0)
        assert ind.nav_bubble(100.0, 100.0) == pytest.approx(0.0)
        assert ind.nav_bubble(100.0, None) is None
        assert ind.nav_bubble(100.0, 0.0) is None
        assert ind.nav_bubble(None, 100.0) is None
        assert ind.nav_bubble(float("nan"), 100.0) is None

    def test_all_nan_inputs_do_not_crash(self):
        vals = [float("nan")] * 30
        assert all(v is None for v in ind.sma(vals, 5))
        assert all(v is None for v in ind.ema(vals, 5))
        assert all(v is None for v in ind.rsi(vals, 14))
        assert ind.detect_trend(vals, 20) is None
