"""Deterministic short-horizon direction forecast for 18-karat gold.

The forecast is a formula, not a guess. All inputs come from the real stored
TGJU daily closes (prices in rials):

    r1     = (C[-1] / C[-2] - 1) * 100            # 1-day change (%)
    mom5   = (C[-1] / C[-6] - 1) * 100 / 5        # average 5-day daily change (%)
    trend  = slope of a least-squares line over the last 20 closes,
             as % of the mean price per day
    mom20  = (C[-1] / C[-21] - 1) * 100 / 20      # average 20-day daily change (%)

    expected_daily_pct = 0.30 * r1 + 0.30 * mom5 + 0.40 * trend
    expected_pct       = expected_daily_pct * horizon_days   (default 3 trading days)
    expected_amount    = price * expected_pct / 100

Direction (Tehran trading days, the same spacing as TGJU daily rows):

    expected_daily_pct >= +0.05  -> "up"    (بالا می‌رود)
    expected_daily_pct <= -0.05  -> "down"  (پایین می‌آید)
    otherwise                    -> "flat"  (تقریباً بی‌تغییر)

Confidence (0..100) measures how consistent the inputs are; it is NOT a
probability of profit:

    agreement  = |0.30*sign(r1) + 0.30*sign(mom5) + 0.40*sign(trend)|  (0..1)
    r2_factor  = 0.5 + 0.5 * r2                 (r2 of the 20-day trend line)
    vol_factor = clamp(1 - max(0, atr_pct - 1) / 10, 0.4, 1)   (ATR14 % of price)
    move_factor = clamp(|expected_daily_pct| / (3 * FLAT_DAILY_PCT), 0.1, 1)
    confidence = clamp(100 * agreement * r2_factor * vol_factor * move_factor, 5, 90)

With fewer than 21 valid closes the result is "insufficient": no number is
shown and the message says honestly that there is not enough data.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional, Sequence

from .indicators import atr, detect_trend
from .models import Candle
from .textfmt import fa_digits, fa_number, fa_pct

LRI = "\u2066"
PDI = "\u2069"


def _ltr(text: object) -> str:
    """Keep a formula left-to-right inside the RTL Persian interface."""
    return f"{LRI}{text}{PDI}"

HORIZON_DAYS = 3
MIN_BARS = 21
FLAT_DAILY_PCT = 0.05  # % per day; smaller moves count as "flat"
W_1D = 0.30
W_5D = 0.30
W_TREND = 0.40
MIN_CONFIDENCE = 5.0
MAX_CONFIDENCE = 90.0


@dataclass(frozen=True)
class Forecast:
    """Result of :func:`forecast_direction`."""

    direction: str  # "up" | "down" | "flat" | "insufficient"
    horizon_days: int
    expected_pct: Optional[float] = None
    expected_amount: float = 0.0  # rials per gram
    confidence: Optional[float] = None  # 0..100
    level_fa: str = ""
    r1_pct: Optional[float] = None
    mom5_daily_pct: Optional[float] = None
    mom20_daily_pct: Optional[float] = None
    trend_daily_pct: Optional[float] = None
    trend_r2: Optional[float] = None
    atr_pct: Optional[float] = None
    data_date: str = ""
    bars: int = 0
    message_fa: str = ""
    confidence_fa: str = ""
    basis_fa: str = ""

    def to_dict(self) -> dict:
        return {
            "direction": self.direction,
            "horizon_days": self.horizon_days,
            "expected_pct": round(self.expected_pct, 4) if self.expected_pct is not None else None,
            "expected_amount": self.expected_amount,
            "confidence": self.confidence,
            "level_fa": self.level_fa,
            "r1_pct": round(self.r1_pct, 4) if self.r1_pct is not None else None,
            "mom5_daily_pct": round(self.mom5_daily_pct, 4) if self.mom5_daily_pct is not None else None,
            "mom20_daily_pct": round(self.mom20_daily_pct, 4) if self.mom20_daily_pct is not None else None,
            "trend_daily_pct": round(self.trend_daily_pct, 4) if self.trend_daily_pct is not None else None,
            "trend_r2": round(self.trend_r2, 4) if self.trend_r2 is not None else None,
            "atr_pct": round(self.atr_pct, 4) if self.atr_pct is not None else None,
            "data_date": self.data_date,
            "bars": self.bars,
            "message_fa": self.message_fa,
            "confidence_fa": self.confidence_fa,
            "basis_fa": self.basis_fa,
        }


def _clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


def _sign(value: float, eps: float = 0.0) -> int:
    if value > eps:
        return 1
    if value < -eps:
        return -1
    return 0


def _level_fa(confidence: float) -> str:
    if confidence < 35.0:
        return "کم"
    if confidence < 60.0:
        return "متوسط"
    return "زیاد"


def forecast_direction(
    candles: Sequence[Candle], horizon_days: int = HORIZON_DAYS
) -> Forecast:
    """Estimate the direction of the price over the next ``horizon_days``."""
    bars = [c for c in candles if c is not None and c.close > 0]
    horizon = max(1, int(horizon_days))
    n = len(bars)
    if n < MIN_BARS:
        return Forecast(
            direction="insufficient",
            horizon_days=horizon,
            data_date=bars[-1].date if bars else "",
            bars=n,
            message_fa=(
                "پیش‌بینی جهت ممکن نیست: داده کافی نیست "
                f"(حداقل {fa_digits(MIN_BARS)} روز قیمت لازم است و {fa_digits(n)} روز موجود است)."
            ),
        )

    closes = [c.close for c in bars]
    price = closes[-1]
    r1 = (closes[-1] / closes[-2] - 1.0) * 100.0
    mom5 = (closes[-1] / closes[-6] - 1.0) * 100.0 / 5.0
    mom20 = (closes[-1] / closes[-21] - 1.0) * 100.0 / 20.0
    trend = detect_trend(closes, 20)
    if trend is None:
        return Forecast(
            direction="insufficient",
            horizon_days=horizon,
            data_date=bars[-1].date,
            bars=n,
            message_fa="پیش‌بینی جهت ممکن نیست: داده کافی برای محاسبه روند ۲۰روزه نیست.",
        )

    trend_daily = trend.slope_pct_per_day
    r2 = _clamp(trend.r2, 0.0, 1.0)
    mu = W_1D * r1 + W_5D * mom5 + W_TREND * trend_daily
    expected_pct = mu * horizon
    expected_amount = price * expected_pct / 100.0

    if mu >= FLAT_DAILY_PCT:
        direction = "up"
    elif mu <= -FLAT_DAILY_PCT:
        direction = "down"
    else:
        direction = "flat"

    agreement = abs(W_1D * _sign(r1) + W_5D * _sign(mom5) + W_TREND * _sign(trend_daily))
    r2_factor = 0.5 + 0.5 * r2
    atr_series = atr([c.high for c in bars], [c.low for c in bars], closes, 14)
    atr_value = atr_series[-1] if atr_series else None
    atr_pct = (atr_value / price * 100.0) if atr_value else None
    if atr_pct is None:
        vol_factor = 0.8
    else:
        vol_factor = _clamp(1.0 - max(0.0, atr_pct - 1.0) / 10.0, 0.4, 1.0)
    move_factor = _clamp(abs(mu) / (3.0 * FLAT_DAILY_PCT), 0.1, 1.0)
    confidence = round(
        _clamp(
            100.0 * agreement * r2_factor * vol_factor * move_factor,
            MIN_CONFIDENCE,
            MAX_CONFIDENCE,
        ),
        1,
    )
    level = _level_fa(confidence)

    toman = abs(expected_amount) / 10.0
    abs_pct = fa_pct(abs(expected_pct), 2, signed=False)
    if direction == "up":
        message = (
            f"پیش‌بینی: قیمت در {fa_digits(horizon)} روز کاری آینده حدود {abs_pct} بالا می‌رود "
            f"(≈ {fa_number(toman)} تومان در هر گرم)."
        )
    elif direction == "down":
        message = (
            f"پیش‌بینی: قیمت در {fa_digits(horizon)} روز کاری آینده حدود {abs_pct} پایین می‌آید "
            f"(≈ {fa_number(toman)} تومان در هر گرم)."
        )
    else:
        message = (
            f"پیش‌بینی: قیمت در {fa_digits(horizon)} روز کاری آینده تقریباً بی‌تغییر می‌ماند "
            f"(نوسان تخمینی {abs_pct})."
        )

    confidence_fa = (
        f"سطح اطمینان: {level} ({fa_digits(f'{confidence:.0f}')}٪) — "
        "برآورد از روی داده گذشته است، نه تضمین."
    )
    formula = (
        f"{fa_number(W_1D, 2)}×({fa_pct(r1, 2)}) + "
        f"{fa_number(W_5D, 2)}×({fa_pct(mom5, 2)}) + "
        f"{fa_number(W_TREND, 2)}×({fa_pct(trend_daily, 2)}) = "
        f"{fa_pct(mu, 2)} در روز"
    )
    basis_fa = f"فرمول: {_ltr(formula)}"

    return Forecast(
        direction=direction,
        horizon_days=horizon,
        expected_pct=expected_pct,
        expected_amount=expected_amount,
        confidence=confidence,
        level_fa=level,
        r1_pct=r1,
        mom5_daily_pct=mom5,
        mom20_daily_pct=mom20,
        trend_daily_pct=trend_daily,
        trend_r2=r2,
        atr_pct=atr_pct,
        data_date=bars[-1].date,
        bars=n,
        message_fa=message,
        confidence_fa=confidence_fa,
        basis_fa=basis_fa,
    )
