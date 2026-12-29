"""Shared fixtures: deterministic synthetic data for tests (not real market data)."""

from __future__ import annotations

import math
import sys
from datetime import date, timedelta
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from viro.models import Candle  # noqa: E402


def candles_from_closes(closes, start: date = date(2025, 1, 4), volume_base: float = 1_000_000.0) -> list[Candle]:
    """Build synthetic OHLCV candles around a close series."""
    out: list[Candle] = []
    prev = closes[0]
    for i, close in enumerate(closes):
        close = float(close)
        open_ = float(prev)
        high = max(open_, close) * 1.008
        low = min(open_, close) * 0.992
        volume = volume_base * (1.6 if i % 7 == 3 else 1.0)
        out.append(
            Candle(
                date=(start + timedelta(days=i)).isoformat(),
                open=open_,
                high=high,
                low=low,
                close=close,
                last=close,
                yesterday=float(prev),
                volume=volume,
                value=volume * close,
                trades=500.0,
            )
        )
        prev = close
    return out


def rising_closes(n: int = 120, base: float = 10_000.0) -> list[float]:
    return [base * (1.0 + 0.004 * i) + 40.0 * math.sin(i / 3.0) for i in range(n)]


def falling_closes(n: int = 120, base: float = 20_000.0) -> list[float]:
    return [base * (1.0 - 0.003 * i) + 40.0 * math.sin(i / 3.0) for i in range(n)]


def wave_closes(n: int = 240, base: float = 10_000.0) -> list[float]:
    return [base + 900.0 * math.sin(i / 9.0) + 250.0 * math.sin(i / 2.7) for i in range(n)]


def zigzag_closes(n: int = 320, base: float = 20_000_000.0, leg: int = 40) -> list[float]:
    """Alternating up/down legs that make the signal engine buy and sell."""
    out: list[float] = []
    price = base
    for i in range(n):
        price *= 1.012 if (i // leg) % 2 == 0 else 0.988
        out.append(price)
    return out


@pytest.fixture
def rising_candles() -> list[Candle]:
    return candles_from_closes(rising_closes(120))


@pytest.fixture
def falling_candles() -> list[Candle]:
    return candles_from_closes(falling_closes(120))


@pytest.fixture
def wave_candles() -> list[Candle]:
    return candles_from_closes(wave_closes(240))
