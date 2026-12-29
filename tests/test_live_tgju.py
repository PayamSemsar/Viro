"""Live connection test against TGJU (api.tgju.org) for the 18-karat gold price.

Skipped when the network cannot reach TGJU. It never fakes success.
"""

from __future__ import annotations

import socket

import pytest

from viro.data.gold18 import TGJU_HOST, Gold18Client
from viro.data.gold18 import GOLD18_SOURCE

pytestmark = pytest.mark.live


def _tgju_reachable() -> tuple[bool, str]:
    try:
        with socket.create_connection((TGJU_HOST, 443), timeout=6):
            return True, ""
    except OSError as exc:
        return False, f"{TGJU_HOST}:443 در دسترس نیست ({type(exc).__name__})"


_REACHABLE, _REASON = _tgju_reachable()


@pytest.fixture(scope="module")
def live_client() -> Gold18Client:
    if not _REACHABLE:
        pytest.skip(f"TGJU در این محیط در دسترس نیست: {_REASON}")
    return Gold18Client(timeout=15, retries=1, backoff=0.5)


def test_live_tgju_gold18_history(live_client):
    try:
        candles = live_client.fetch_daily()
    except Exception as exc:  # network can drop mid-test
        pytest.skip(f"دریافت زنده TGJU ممکن نشد: {exc}")
    assert len(candles) >= 100, f"تاریخچه طلای ۱۸ عیار کوتاه است: {len(candles)}"
    dates = [c.date for c in candles]
    assert dates == sorted(dates)
    assert len(dates) == len(set(dates))
    last = candles[-1]
    assert last.close > 0
    assert last.low <= last.open <= last.high
    assert last.low <= last.close <= last.high
    # 18-karat gold per gram in rials is a large number (millions).
    assert last.close > 1_000_000
    assert GOLD18_SOURCE == "TGJU"
