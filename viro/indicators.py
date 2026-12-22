"""Technical indicators in pure Python (no third-party dependencies).

All functions take plain sequences (oldest value first) and return lists of
the same length, aligned with the input. Positions without enough data are
``None``. Invalid input values (None, NaN, inf, non-numeric) are treated as
missing data.
"""

from __future__ import annotations

import math
from collections import deque
from dataclasses import dataclass
from typing import Optional, Sequence

OptionalFloat = Optional[float]


# --------------------------------------------------------------------------- #
# Helpers
# --------------------------------------------------------------------------- #
def _prep(values: Sequence[object]) -> list[OptionalFloat]:
    out: list[OptionalFloat] = []
    for v in values:
        if v is None:
            out.append(None)
            continue
        try:
            f = float(v)  # type: ignore[arg-type]
        except (TypeError, ValueError):
            out.append(None)
            continue
        out.append(f if math.isfinite(f) else None)
    return out


def _clamp(value: float, low: float = -1.0, high: float = 1.0) -> float:
    return max(low, min(high, value))


def _wilder(values: Sequence[OptionalFloat], period: int) -> list[OptionalFloat]:
    """Wilder smoothing: seeded with a simple average of the first `period` valid values."""
    n = len(values)
    out: list[OptionalFloat] = [None] * n
    if period <= 0:
        return out
    prev: OptionalFloat = None
    run: list[float] = []
    for i, v in enumerate(values):
        if v is None:
            if prev is None:
                run = []
            continue
        if prev is None:
            run.append(v)
            if len(run) >= period:
                prev = sum(run[-period:]) / period
                out[i] = prev
        else:
            prev = (prev * (period - 1) + v) / period
            out[i] = prev
    return out


# --------------------------------------------------------------------------- #
# Moving averages
# --------------------------------------------------------------------------- #
def sma(values: Sequence[object], period: int) -> list[OptionalFloat]:
    """Simple moving average."""
    vals = _prep(values)
    n = len(vals)
    out: list[OptionalFloat] = [None] * n
    if period <= 0 or n < period:
        return out
    window: deque[OptionalFloat] = deque()
    total = 0.0
    missing = 0
    for i, v in enumerate(vals):
        if len(window) == period:
            old = window.popleft()
            if old is None:
                missing -= 1
            else:
                total -= old
        window.append(v)
        if v is None:
            missing += 1
        else:
            total += v
        if len(window) == period and missing == 0:
            out[i] = total / period
    return out


def ema(values: Sequence[object], period: int) -> list[OptionalFloat]:
    """Exponential moving average seeded with the first SMA(period)."""
    vals = _prep(values)
    n = len(vals)
    out: list[OptionalFloat] = [None] * n
    if period <= 0:
        return out
    k = 2.0 / (period + 1.0)
    prev: OptionalFloat = None
    run: list[float] = []
    for i, v in enumerate(vals):
        if v is None:
            if prev is None:
                run = []
            continue
        if prev is None:
            run.append(v)
            if len(run) >= period:
                prev = sum(run[-period:]) / period
                out[i] = prev
        else:
            prev = v * k + prev * (1.0 - k)
            out[i] = prev
    return out


# --------------------------------------------------------------------------- #
# Momentum oscillators
# --------------------------------------------------------------------------- #
def _rsi_from_averages(avg_gain: float, avg_loss: float) -> float:
    if avg_loss <= 0:
        return 100.0 if avg_gain > 0 else 50.0
    rs = avg_gain / avg_loss
    return 100.0 - 100.0 / (1.0 + rs)


def rsi(values: Sequence[object], period: int = 14) -> list[OptionalFloat]:
    """Relative Strength Index (Wilder)."""
    vals = _prep(values)
    n = len(vals)
    out: list[OptionalFloat] = [None] * n
    if period <= 0 or n <= period:
        return out
    gains: list[OptionalFloat] = [None] * n
    losses: list[OptionalFloat] = [None] * n
    for i in range(1, n):
        a, b = vals[i - 1], vals[i]
        if a is None or b is None:
            continue
        diff = b - a
        gains[i] = diff if diff > 0 else 0.0
        losses[i] = -diff if diff < 0 else 0.0
    avg_gain = _wilder(gains, period)
    avg_loss = _wilder(losses, period)
    for i in range(n):
        g, l = avg_gain[i], avg_loss[i]
        if g is not None and l is not None:
            out[i] = _rsi_from_averages(g, l)
    return out


def macd(
    values: Sequence[object], fast: int = 12, slow: int = 26, signal: int = 9
) -> tuple[list[OptionalFloat], list[OptionalFloat], list[OptionalFloat]]:
    """MACD line, signal line and histogram."""
    vals = _prep(values)
    n = len(vals)
    fast_ema = ema(vals, fast)
    slow_ema = ema(vals, slow)
    line: list[OptionalFloat] = [None] * n
    for i in range(n):
        f, s = fast_ema[i], slow_ema[i]
        if f is not None and s is not None:
            line[i] = f - s
    sig: list[OptionalFloat] = [None] * n
    hist: list[OptionalFloat] = [None] * n
    start = next((i for i, v in enumerate(line) if v is not None), None)
    if start is not None:
        signal_values = ema(line[start:], signal)
        for j, s_val in enumerate(signal_values):
            if s_val is not None:
                idx = start + j
                sig[idx] = s_val
                hist[idx] = line[idx] - s_val  # type: ignore[operator]
    return line, sig, hist


def stochastic(
    highs: Sequence[object],
    lows: Sequence[object],
    closes: Sequence[object],
    k_period: int = 14,
    k_smooth: int = 3,
    d_period: int = 3,
) -> tuple[list[OptionalFloat], list[OptionalFloat]]:
    """Stochastic oscillator (%K smoothed, %D)."""
    h, l, c = _prep(highs), _prep(lows), _prep(closes)
    n = min(len(h), len(l), len(c))
    raw: list[OptionalFloat] = [None] * n
    if k_period <= 0 or n < k_period:
        return [None] * n, [None] * n
    for i in range(k_period - 1, n):
        hw = h[i - k_period + 1 : i + 1]
        lw = l[i - k_period + 1 : i + 1]
        if c[i] is None or any(v is None for v in hw) or any(v is None for v in lw):
            continue
        hh = max(hw)  # type: ignore[type-var]
        ll = min(lw)  # type: ignore[type-var]
        raw[i] = 50.0 if hh == ll else (c[i] - ll) / (hh - ll) * 100.0
    k = sma(raw, k_smooth)
    d = sma(k, d_period)
    return k, d


# --------------------------------------------------------------------------- #
# Volatility
# --------------------------------------------------------------------------- #
def true_range(
    highs: Sequence[object], lows: Sequence[object], closes: Sequence[object]
) -> list[OptionalFloat]:
    """True Range series."""
    h, l, c = _prep(highs), _prep(lows), _prep(closes)
    n = min(len(h), len(l), len(c))
    out: list[OptionalFloat] = [None] * n
    for i in range(n):
        hi, lo, cl = h[i], l[i], c[i]
        if hi is None or lo is None or cl is None:
            continue
        if i == 0 or c[i - 1] is None:
            out[i] = max(0.0, hi - lo)
        else:
            prev_close = c[i - 1]
            out[i] = max(hi - lo, abs(hi - prev_close), abs(lo - prev_close))
    return out


def atr(
    highs: Sequence[object],
    lows: Sequence[object],
    closes: Sequence[object],
    period: int = 14,
) -> list[OptionalFloat]:
    """Average True Range (Wilder)."""
    return _wilder(true_range(highs, lows, closes), period)


def bollinger(
    values: Sequence[object], period: int = 20, mult: float = 2.0
) -> tuple[list[OptionalFloat], list[OptionalFloat], list[OptionalFloat]]:
    """Bollinger Bands: (middle, upper, lower). Uses population standard deviation."""
    vals = _prep(values)
    n = len(vals)
    mid: list[OptionalFloat] = [None] * n
    upper: list[OptionalFloat] = [None] * n
    lower: list[OptionalFloat] = [None] * n
    if period <= 0 or n < period:
        return mid, upper, lower
    for i in range(period - 1, n):
        window = vals[i - period + 1 : i + 1]
        if any(v is None for v in window):
            continue
        clean = [v for v in window if v is not None]
        mean = sum(clean) / period
        variance = sum((v - mean) ** 2 for v in clean) / period
        std = math.sqrt(variance)
        mid[i] = mean
        upper[i] = mean + mult * std
        lower[i] = mean - mult * std
    return mid, upper, lower


# --------------------------------------------------------------------------- #
# Trend, support/resistance, volume, NAV bubble
# --------------------------------------------------------------------------- #
@dataclass(frozen=True)
class TrendInfo:
    direction: str  # "up" | "down" | "side"
    slope_pct_per_day: float
    r2: float
    strength: float  # 0..1
    score: float  # -1..+1
    days: int


def linear_regression(values: Sequence[object]) -> Optional[tuple[float, float, float]]:
    """Least-squares fit. Returns (slope, intercept, r2) or None."""
    vals = _prep(values)
    n = len(vals)
    if n < 2 or any(v is None for v in vals):
        return None
    clean = [float(v) for v in vals]  # type: ignore[arg-type]
    mean_x = (n - 1) / 2.0
    mean_y = sum(clean) / n
    sxx = sum((x - mean_x) ** 2 for x in range(n))
    if sxx <= 0:
        return None
    sxy = sum((x - mean_x) * (y - mean_y) for x, y in enumerate(clean))
    slope = sxy / sxx
    intercept = mean_y - slope * mean_x
    ss_tot = sum((y - mean_y) ** 2 for y in clean)
    ss_res = sum((y - (slope * x + intercept)) ** 2 for x, y in enumerate(clean))
    if ss_tot <= 0:
        r2 = 1.0
    else:
        r2 = max(0.0, min(1.0, 1.0 - ss_res / ss_tot))
    return slope, intercept, r2


def detect_trend(closes: Sequence[object], period: int = 20) -> Optional[TrendInfo]:
    """Linear-regression trend over the last `period` closes."""
    vals = _prep(closes)
    if len(vals) < period or period < 2:
        return None
    seg = vals[-period:]
    reg = linear_regression(seg)
    if reg is None:
        return None
    slope, _intercept, r2 = reg
    clean = [float(v) for v in seg if v is not None]
    mean = sum(clean) / len(clean)
    if mean <= 0:
        return None
    slope_pct = slope / mean * 100.0
    score = _clamp(slope_pct / 0.4) * r2
    strength = abs(score)
    if abs(score) < 0.15:
        direction = "side"
    elif score > 0:
        direction = "up"
    else:
        direction = "down"
    return TrendInfo(
        direction=direction,
        slope_pct_per_day=slope_pct,
        r2=r2,
        strength=strength,
        score=score,
        days=period,
    )


@dataclass(frozen=True)
class SRInfo:
    support: Optional[float]
    resistance: Optional[float]
    broken_resistance: bool = False
    broken_support: bool = False
    dist_support_pct: Optional[float] = None
    dist_resistance_pct: Optional[float] = None


def _swing_levels(
    highs: list[OptionalFloat],
    lows: list[OptionalFloat],
    end_index: int,
    lookback: int,
    pivot: int,
) -> tuple[list[float], list[float]]:
    """Swing highs/lows between end_index-lookback+1 and end_index (inclusive)."""
    start = max(pivot, end_index - lookback + 1)
    last = end_index - pivot
    swing_highs: list[float] = []
    swing_lows: list[float] = []
    for i in range(start, last + 1):
        hw = highs[i - pivot : i + pivot + 1]
        lw = lows[i - pivot : i + pivot + 1]
        if any(v is None for v in hw) or any(v is None for v in lw):
            continue
        hi = highs[i]
        lo = lows[i]
        if hi is None or lo is None:
            continue
        if hi >= max(hw):  # type: ignore[type-var]
            swing_highs.append(hi)
        if lo <= min(lw):  # type: ignore[type-var]
            swing_lows.append(lo)
    return swing_highs, swing_lows


def support_resistance(
    highs: Sequence[object],
    lows: Sequence[object],
    closes: Sequence[object],
    lookback: int = 60,
    pivot: int = 2,
) -> SRInfo:
    """Nearest swing support/resistance around the last close plus breakout flags."""
    h, l, c = _prep(highs), _prep(lows), _prep(closes)
    n = min(len(h), len(l), len(c))
    if n < 2 * pivot + 3:
        return SRInfo(None, None)
    price = c[n - 1]
    if price is None or price <= 0:
        return SRInfo(None, None)

    def nearest(end_index: int, ref_price: float) -> tuple[Optional[float], Optional[float]]:
        sw_h, sw_l = _swing_levels(h, l, end_index, lookback, pivot)
        res_candidates = [v for v in sw_h if v > ref_price * 1.002]
        sup_candidates = [v for v in sw_l if v < ref_price * 0.998]
        resistance = min(res_candidates) if res_candidates else None
        support = max(sup_candidates) if sup_candidates else None
        lo_start = max(0, end_index - lookback + 1)
        if resistance is None:
            higher = [
                v
                for v in h[lo_start:end_index]
                if v is not None and v > ref_price
            ]
            resistance = max(higher) if higher else None
        if support is None:
            lower = [
                v
                for v in l[lo_start:end_index]
                if v is not None and v < ref_price
            ]
            support = min(lower) if lower else None
        return support, resistance

    support, resistance = nearest(n - 1, price)

    broken_up = False
    broken_down = False
    prev_price = c[n - 2]
    if prev_price is not None and prev_price > 0 and n >= 2 * pivot + 4:
        prev_sup, prev_res = nearest(n - 2, prev_price)
        if prev_res is not None and price > prev_res * 1.005:
            broken_up = True
        if prev_sup is not None and price < prev_sup * 0.995:
            broken_down = True

    return SRInfo(
        support=support,
        resistance=resistance,
        broken_resistance=broken_up,
        broken_support=broken_down,
        dist_support_pct=((price - support) / price * 100.0) if support else None,
        dist_resistance_pct=((resistance - price) / price * 100.0) if resistance else None,
    )


def relative_volume(volumes: Sequence[object], period: int = 20) -> Optional[float]:
    """Latest volume divided by the average volume of the previous `period` bars."""
    vals = _prep(volumes)
    if period <= 0 or len(vals) < period + 1:
        return None
    latest = vals[-1]
    base = vals[-(period + 1) : -1]
    if latest is None or any(v is None for v in base):
        return None
    clean = [float(v) for v in base if v is not None]
    avg = sum(clean) / period
    if avg <= 0:
        return None
    return latest / avg


def nav_bubble(price: Optional[float], nav: Optional[float]) -> Optional[float]:
    """Premium of price over NAV in percent. Positive = bubble, negative = discount."""
    if price is None or nav is None:
        return None
    try:
        p = float(price)
        n = float(nav)
    except (TypeError, ValueError):
        return None
    if not (math.isfinite(p) and math.isfinite(n)) or p <= 0 or n <= 0:
        return None
    return (p - n) / n * 100.0
