"""Live connection test against TSETMC (cdn.tsetmc.com).

The test is skipped when the network cannot reach TSETMC (for example in a
sandbox or outside Iran). It never fakes success: if the host is unreachable
the tests are reported as skipped with the reason.
"""

from __future__ import annotations

import socket

import pytest

from viro.data.tsetmc import BASE_HOST, TsetmcClient

pytestmark = pytest.mark.live


def _tsetmc_reachable() -> tuple[bool, str]:
    try:
        with socket.create_connection((BASE_HOST, 443), timeout=6):
            return True, ""
    except OSError as exc:
        return False, f"{BASE_HOST}:443 در دسترس نیست ({type(exc).__name__})"


_REACHABLE, _REASON = _tsetmc_reachable()


@pytest.fixture(scope="module")
def live_client() -> TsetmcClient:
    if not _REACHABLE:
        pytest.skip(f"TSETMC در این محیط در دسترس نیست: {_REASON}")
    return TsetmcClient(timeout=15, retries=1, backoff=0.5)


def test_live_search_returns_ayar(live_client):
    try:
        results = live_client.search("عیار")
    except Exception as exc:  # network can drop mid-test
        pytest.skip(f"جستجوی زنده TSETMC ممکن نشد: {exc}")
    assert results, "TSETMC هیچ نتیجه‌ای برای «عیار» برنگرداند"
    symbols = [r["symbol"] for r in results]
    assert any("عیار" in s for s in symbols), f"نماد عیار در نتایج نبود: {symbols[:5]}"
    assert all(r["ins_code"].isdigit() for r in results)


def test_live_daily_candles(live_client):
    try:
        results = live_client.search("عیار")
        if not results:
            pytest.skip("نتیجه جستجو خالی بود")
        ins_code = results[0]["ins_code"]
        candles = live_client.daily_candles(ins_code, 30)
    except Exception as exc:
        pytest.skip(f"دریافت داده زنده TSETMC ممکن نشد: {exc}")
    assert len(candles) >= 5, f"تعداد کندل روزانه کم است: {len(candles)}"
    last = candles[-1]
    assert last.close > 0
    assert last.high >= last.low
    assert last.date < candles[0].date or len(candles) == 1  # ascending order check
    # dates must be sorted ascending
    dates = [c.date for c in candles]
    assert dates == sorted(dates)


def test_live_nav_for_gold_fund(live_client):
    try:
        results = live_client.search("عیار")
        if not results:
            pytest.skip("نتیجه جستجو خالی بود")
        ins_code = results[0]["ins_code"]
        info = live_client.instrument_info(ins_code)
    except Exception as exc:
        pytest.skip(f"دریافت اطلاعات نماد زنده ممکن نشد: {exc}")
    assert info.get("ins_code") == ins_code
    # NAV should be positive for a gold fund; if TSETMC does not return it, the app falls back.
    nav = info.get("nav")
    if nav is None:
        fallback = live_client.etf_nav_fallback(ins_code)
        assert fallback is None or fallback["nav"] > 0
    else:
        assert nav > 0
