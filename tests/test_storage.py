"""Tests for the SQLite storage layer."""

from __future__ import annotations

import pytest

from conftest import candles_from_closes, wave_closes
from viro.data.storage import Storage
from viro.models import SignalResult
from viro.signals import SignalEngine


@pytest.fixture
def store(tmp_path):
    return Storage(tmp_path / "test.db")


def test_candles_roundtrip_and_ordering(store):
    candles = candles_from_closes(wave_closes(30))
    assert store.upsert_candles("111", candles) == 30
    loaded = store.get_candles("111")
    assert len(loaded) == 30
    assert [c.date for c in loaded] == sorted(c.date for c in candles)
    assert loaded[-1].close == pytest.approx(candles[-1].close)
    assert store.candle_count("111") == 30
    # limit returns the LAST n bars, oldest first
    last5 = store.get_candles("111", limit=5)
    assert [c.date for c in last5] == [c.date for c in candles[-5:]]


def test_candles_upsert_updates_existing(store):
    c1 = candles_from_closes([100.0, 101.0, 102.0])
    store.upsert_candles("111", c1)
    c2 = candles_from_closes([100.0, 105.0, 110.0])
    store.upsert_candles("111", c2)
    loaded = store.get_candles("111")
    assert len(loaded) == 3
    assert loaded[-1].close == pytest.approx(110.0)


def test_candles_isolated_per_fund(store):
    store.upsert_candles("111", candles_from_closes([100.0, 101.0, 102.0]))
    store.upsert_candles("222", candles_from_closes([200.0, 201.0]))
    assert store.candle_count("111") == 3
    assert store.candle_count("222") == 2
    assert store.candle_count("999") == 0


def test_funds_upsert_and_order(store):
    store.upsert_fund("عیار", None, "صندوق عیار", "AYAR", resolved=False, catalog_order=1)
    store.upsert_fund("طلا", "123456", "صندوق طلا", "TALA", resolved=True, catalog_order=0)
    funds = store.list_funds()
    assert [f.symbol for f in funds] == ["طلا", "عیار"]
    # resolving later keeps existing data and sets resolved
    store.upsert_fund("عیار", "999999", "صندوق عیار", "AYAR", resolved=True, catalog_order=1)
    fund = store.get_fund("عیار")
    assert fund is not None and fund.resolved and fund.ins_code == "999999"
    assert store.get_fund("999999").symbol == "عیار"
    assert store.get_fund("ناموجود") is None


def test_nav_latest(store):
    store.save_nav("111", "2026-01-01", 1000.0, "instrument_info")
    store.save_nav("111", "2026-01-03", 1050.0, "instrument_info")
    store.save_nav("111", "2026-01-02", 1020.0, "etf:pRedTran")
    store.save_nav("111", "2026-01-04", 0.0, "bad")  # ignored
    assert store.latest_nav("111") == pytest.approx(1050.0)
    assert store.latest_nav("222") is None


def test_signal_roundtrip(store):
    candles = candles_from_closes(wave_closes(120))
    result = SignalEngine().analyze(candles, symbol="موج", ins_code="111", nav=9900.0)
    store.save_signal(result)
    loaded = store.get_last_signal("111")
    assert loaded is not None
    assert loaded["action"] == result.action
    assert loaded["score"] == pytest.approx(result.score)
    assert len(loaded["reasons"]) == 11
    assert store.get_signal("111", result.data_date)["symbol"] == "موج"
    assert store.get_last_signal("222") is None


def test_intraday(store):
    bars = [
        {"date": "2026-01-01", "time": "09:05", "price": 100.0, "volume": 10},
        {"date": "2026-01-01", "time": "09:00", "price": 99.0, "volume": 5},
    ]
    assert store.save_intraday("111", bars) == 2
    loaded = store.get_intraday("111", "2026-01-01")
    assert [b["time"] for b in loaded] == ["09:00", "09:05"]
    assert store.get_intraday("111", "2026-01-02") == []


def test_meta_and_stats(store):
    store.set_meta("last_refresh", "2026-01-01T10:00:00")
    assert store.get_meta("last_refresh") == "2026-01-01T10:00:00"
    assert store.get_meta("missing", "x") == "x"
    store.upsert_fund("عیار", "111", "صندوق عیار", "AYAR", resolved=True, catalog_order=0)
    store.upsert_candles("111", candles_from_closes([100.0, 101.0]))
    stats = store.stats()
    assert stats["funds"] == 1
    assert stats["candles"] == 2
    assert stats["first_date"] == "2025-01-04"
